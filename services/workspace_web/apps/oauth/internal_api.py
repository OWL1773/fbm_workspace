from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any, Literal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connections, transaction
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from fbm_common.redaction import contains_personal_compensation
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apps.accounts.models import User
from apps.audit.writer import ActorChannel, AuditEventInput, EventStatus, append_audit_event
from apps.catalog.adapters.base import AdapterResultInvalid, AdapterUnavailable
from apps.catalog.models import Dataset
from apps.catalog.permissions import can_use_dataset, field_is_allowed
from apps.catalog.policy import QueryDenied, plan_query
from apps.catalog.query_schema import SemanticQuery
from apps.catalog.services import execute_plan
from apps.contracts.services import ContractSearchQuery, ContractSearchResult, search_contracts
from apps.estimates.finance_client import FinanceRateLimited, FinanceUnavailable
from apps.estimates.services import request_team_estimate
from apps.exports.models import ExportRequest
from apps.exports.policy import ExportCommand
from apps.exports.services import create_export_request
from apps.knowledge.services import (
    KnowledgeSearchQuery,
    KnowledgeSearchResult,
    search_knowledge,
)
from apps.security_center.rules import activate_emergency_lock, release_emergency_lock
from apps.workspace.models import Project
from apps.workspace.services.comments import AddCommentCommand, add_comment
from apps.workspace.services.projects import project_for_action, projects_for
from apps.workspace.services.tasks import CreateTaskCommand, create_task

from .models import McpIdempotencyRecord
from .views import _internal_request_allowed

MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 512 * 1024
SAFE_TOOL_NAMES = frozenset(
    {
        "fbm_list_projects",
        "fbm_get_project",
        "fbm_list_datasets",
        "fbm_query_dataset",
        "fbm_get_product_cost_summary",
        "fbm_get_export_status",
        "fbm_search_contracts",
        "fbm_search_knowledge",
        "fbm_create_task",
        "fbm_add_task_comment",
        "fbm_request_export",
        "fbm_set_emergency_lock",
    }
)
WRITE_TOOLS = frozenset(
    {
        "fbm_create_task",
        "fbm_add_task_comment",
        "fbm_request_export",
        "fbm_set_emergency_lock",
    }
)
FORBIDDEN_KEYS = frozenset(
    {
        "salary",
        "compensation",
        "hourly_rate",
        "rate",
        "labor_cost",
        "resource_cost",
        "resource_total",
        "exact",
        "exact_cost",
        "download_token",
        "object_key",
        "presigned_url",
        "sql",
        "query_sql",
    }
)


class InternalEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any]
    idempotency_key: str = Field(default="", max_length=128)


class ProjectListInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ACTIVE", "PAUSED", "ARCHIVED"] | None = None


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: UUID


class CostInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: UUID
    period: date


class ExportStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    export_id: UUID


class ContractSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    year: int | None = Field(default=None, ge=1900, le=2200)
    document_kind: Literal[
        "CONTRACT",
        "ADDENDUM",
        "SPECIFICATION",
        "APPENDIX",
        "ESTIMATE",
        "PROPOSAL",
        "ACT",
        "OTHER",
    ] | None = None
    contract_id: UUID | None = None
    limit: int = Field(default=5, ge=1, le=5)


class KnowledgeSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    project_id: UUID | None = None
    limit: int = Field(default=5, ge=1, le=5)


class CreateTaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: UUID
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=4000)
    priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL"
    assignee_id: UUID | None = None


class AddCommentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: UUID
    body: str = Field(min_length=1, max_length=4000)


class RequestExportInput(SemanticQuery):
    model_config = ConfigDict(extra="forbid")

    output_format: Literal["CSV", "XLSX", "JSONL"] = "CSV"
    reason: str = Field(min_length=3, max_length=500)


class EmergencyLockInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool
    reason: str = Field(min_length=3, max_length=500)


def _no_store(response: JsonResponse) -> JsonResponse:
    response["Cache-Control"] = "no-store, max-age=0"
    response["Pragma"] = "no-cache"
    return response


def _error(message: str, status: int) -> JsonResponse:
    return _no_store(JsonResponse({"error": message}, status=status))


def _record(event: AuditEventInput) -> object | None:
    if "audit_writer" in connections.databases:
        return append_audit_event(event)
    return None


def _audit(
    actor: User,
    *,
    tool: str,
    correlation_id: UUID,
    client_id: str,
    status: EventStatus,
    decision: str,
) -> None:
    _record(
        AuditEventInput(
            actor_user_id=actor.id,
            actor_channel=ActorChannel.MCP,
            action=f"mcp.tool.{tool.removeprefix('fbm_')}",
            resource_type="mcp_tool",
            status=status,
            correlation_id=correlation_id,
            metadata={"client_id": client_id, "decision": decision},
        )
    )


def _headers(request: HttpRequest) -> tuple[UUID, str, UUID]:
    actor_id = UUID(request.headers.get("X-FBM-Actor-ID", ""))
    correlation_id = UUID(request.headers.get("X-Correlation-ID", ""))
    client_id = request.headers.get("X-FBM-Client-ID", "")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", client_id):
        raise ValueError("invalid client")
    return actor_id, client_id, correlation_id


def _project_summary(project: Project) -> dict[str, object]:
    return {
        "id": str(project.id),
        "client": project.client.name,
        "name": project.name,
        "code": project.code,
        "description": project.description,
        "status": project.status,
    }


def _dataset_summaries(actor: User) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    datasets = Dataset.objects.select_related("source").filter(
        is_enabled=True, source__is_enabled=True
    )
    for dataset in datasets:
        if not can_use_dataset(actor, dataset, "dataset.metadata"):
            continue
        fields = [
            field
            for field in dataset.fields.filter(is_exposed=True)
            if field_is_allowed(actor, dataset, field)
        ]
        results.append(
            {
                "id": str(dataset.id),
                "name": dataset.name,
                "description": dataset.description,
                "classification": dataset.classification,
                "metrics": [field.name for field in fields if field.kind == "METRIC"],
                "dimensions": [field.name for field in fields if field.kind == "DIMENSION"],
            }
        )
    return results


def _export_summary(export: ExportRequest) -> dict[str, object]:
    return {
        "id": str(export.id),
        "dataset_id": str(export.dataset_id),
        "format": export.format,
        "status": export.status,
        "version": export.version,
        "created_at": export.created_at.isoformat(),
        "ready": export.status == ExportRequest.Status.READY,
    }


def _contract_summary(result: ContractSearchResult) -> dict[str, object]:
    return {
        "document_id": str(result.document_id),
        "contract_id": str(result.contract_id),
        "title": result.title,
        "document_kind": result.document_kind,
        "document_date": result.document_date.isoformat() if result.document_date else None,
        "contract_number": result.contract_number,
        "counterparty": result.counterparty,
        "subject": result.subject,
        "status": result.status,
        "total_amount": result.total_amount,
        "currency": result.currency,
        "valid_from": result.valid_from.isoformat() if result.valid_from else None,
        "valid_until": result.valid_until.isoformat() if result.valid_until else None,
        "key_terms": result.key_terms,
        "risks": list(result.risks),
        "metadata": result.metadata,
        "snippets": [
            {
                "source_name": snippet.source_name,
                "locator_type": snippet.locator_type,
                "locator": snippet.locator,
                "text": snippet.text,
            }
            for snippet in result.snippets
        ],
    }


def _knowledge_summary(result: KnowledgeSearchResult) -> dict[str, object]:
    return {
        "document_id": str(result.document_id),
        "title": result.title,
        "version": result.version,
        "effective_date": result.effective_date.isoformat(),
        "source_name": result.source_name,
        "heading_path": result.heading_path,
        "start_line": result.start_line,
        "end_line": result.end_line,
        "text": result.text,
    }


def _dispatch(
    actor: User, tool: str, arguments: dict[str, Any], *, correlation_id: UUID
) -> dict[str, Any]:
    if tool == "fbm_list_projects":
        list_input = ProjectListInput.model_validate(arguments)
        projects = projects_for(actor)
        if list_input.status is not None:
            projects = projects.filter(status=list_input.status)
        return {"results": [_project_summary(project) for project in projects[:100]]}
    if tool == "fbm_get_project":
        project_input = ProjectInput.model_validate(arguments)
        project = project_for_action(actor, project_input.project_id, "project.view")
        return _project_summary(project)
    if tool == "fbm_list_datasets":
        if arguments:
            raise ValidationError.from_exception_data("arguments", [])
        return {"results": _dataset_summaries(actor)}
    if tool == "fbm_query_dataset":
        query = SemanticQuery.model_validate(arguments)
        plan = plan_query(actor, query)
        result = execute_plan(
            actor,
            plan,
            force_sync=True,
            actor_channel=ActorChannel.MCP,
            correlation_id=correlation_id,
        )
        return result.model_dump(mode="json")
    if tool == "fbm_get_product_cost_summary":
        cost_input = CostInput.model_validate(arguments)
        estimate = request_team_estimate(
            actor=actor,
            product_id=cost_input.product_id,
            period=cost_input.period,
            actor_channel=ActorChannel.MCP,
            correlation_id=correlation_id,
        )
        return {
            "id": str(estimate.id),
            "product_id": str(estimate.product_id),
            "period": estimate.period.isoformat(),
            "cost_min": str(estimate.cost_min),
            "cost_max": str(estimate.cost_max),
            "currency": estimate.currency,
            "policy_version": str(estimate.policy_version),
        }
    if tool == "fbm_get_export_status":
        status_input = ExportStatusInput.model_validate(arguments)
        try:
            export = ExportRequest.objects.select_related("dataset", "dataset__source").get(
                pk=status_input.export_id, requested_by=actor
            )
        except ExportRequest.DoesNotExist as exc:
            raise PermissionDenied("export unavailable") from exc
        if not can_use_dataset(actor, export.dataset, "dataset.export"):
            raise PermissionDenied("export unavailable")
        return _export_summary(export)
    if tool == "fbm_search_contracts":
        search_input = ContractSearchInput.model_validate(arguments)
        if contains_personal_compensation(search_input.query):
            raise PermissionDenied("contract search unavailable")
        results = search_contracts(
            actor,
            ContractSearchQuery(
                query=search_input.query,
                year=search_input.year,
                document_kind=search_input.document_kind,
                contract_id=search_input.contract_id,
                limit=search_input.limit,
            ),
        )
        return {"results": [_contract_summary(result) for result in results]}
    if tool == "fbm_search_knowledge":
        knowledge_input = KnowledgeSearchInput.model_validate(arguments)
        knowledge_results = search_knowledge(
            actor,
            KnowledgeSearchQuery(
                query=knowledge_input.query,
                project_id=knowledge_input.project_id,
                limit=knowledge_input.limit,
            ),
        )
        return {"results": [_knowledge_summary(result) for result in knowledge_results]}
    if tool == "fbm_create_task":
        task_input = CreateTaskInput.model_validate(arguments)
        task = create_task(
            actor,
            CreateTaskCommand(
                project_id=task_input.project_id,
                title=task_input.title,
                description=task_input.description,
                priority=task_input.priority,
                assignee_id=task_input.assignee_id,
            ),
        )
        return {"task": {"id": str(task.id), "title": task.title, "status": task.status}}
    if tool == "fbm_add_task_comment":
        comment_input = AddCommentInput.model_validate(arguments)
        comment = add_comment(
            actor,
            AddCommentCommand(task_id=comment_input.task_id, body=comment_input.body),
        )
        return {
            "comment": {
                "id": str(comment.id),
                "task_id": str(comment.task_id),
                "created_at": comment.created_at.isoformat(),
            }
        }
    if tool == "fbm_request_export":
        export_input = RequestExportInput.model_validate(arguments)
        query_data = export_input.model_dump(exclude={"output_format", "reason"})
        export = create_export_request(
            actor,
            ExportCommand(
                dataset_id=export_input.dataset_id,
                query=SemanticQuery.model_validate(query_data),
                format=export_input.output_format,
                reason=export_input.reason,
            ),
            actor_channel=ActorChannel.MCP,
            correlation_id=correlation_id,
        )
        return _export_summary(export)
    if tool == "fbm_set_emergency_lock":
        lock_input = EmergencyLockInput.model_validate(arguments)
        if lock_input.active:
            lock = activate_emergency_lock(
                actor,
                reason=lock_input.reason,
                actor_channel=ActorChannel.MCP,
                correlation_id=correlation_id,
            )
        else:
            lock = release_emergency_lock(
                actor,
                actor_channel=ActorChannel.MCP,
                correlation_id=correlation_id,
            )
        return {"active": lock.is_active, "changed": True}
    raise PermissionDenied("tool unavailable")


def _request_hash(tool: str, arguments: dict[str, Any]) -> str:
    payload = json.dumps(
        {"tool": tool, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@transaction.atomic
def _execute_write(
    actor: User,
    *,
    client_id: str,
    tool: str,
    arguments: dict[str, Any],
    idempotency_key: str,
    correlation_id: UUID,
) -> tuple[dict[str, Any], bool]:
    if not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", idempotency_key):
        raise ValidationError.from_exception_data("idempotency_key", [])
    locked_actor = User.objects.select_for_update().select_related("role").get(pk=actor.pk)
    digest = _request_hash(tool, arguments)
    existing = McpIdempotencyRecord.objects.filter(
        user=locked_actor,
        client_id=client_id,
        tool_name=tool,
        idempotency_key=idempotency_key,
    ).first()
    if existing is not None:
        if existing.request_hash != digest:
            raise DjangoValidationError("idempotency conflict", code="idempotency_conflict")
        return existing.response, True
    result = _dispatch(locked_actor, tool, arguments, correlation_id=correlation_id)
    McpIdempotencyRecord.objects.create(
        user=locked_actor,
        client_id=client_id,
        tool_name=tool,
        idempotency_key=idempotency_key,
        request_hash=digest,
        response=result,
    )
    return result, False


def _safe_response(value: object) -> bool:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_RESPONSE_BYTES:
        return False

    def visit(item: object) -> bool:
        if isinstance(item, dict):
            for key, child in item.items():
                normalized = str(key).casefold()
                if normalized in FORBIDDEN_KEYS or any(
                    normalized.endswith(f"_{marker}") for marker in FORBIDDEN_KEYS
                ):
                    return False
                if not visit(child):
                    return False
        elif isinstance(item, list):
            return all(visit(child) for child in item)
        elif isinstance(item, str):
            lowered = item.casefold()
            if any(
                marker in lowered for marker in ("salary-canary", "rate-canary", "зарплат")
            ) or contains_personal_compensation(lowered):
                return False
        return True

    return visit(value)


@csrf_exempt
@require_POST
def execute_mcp_tool(request: HttpRequest) -> JsonResponse:
    if not _internal_request_allowed(request):
        return _error("Не найдено", 401)
    if len(request.body) > MAX_REQUEST_BYTES:
        return _error("Некорректный запрос", 400)
    try:
        actor_id, client_id, correlation_id = _headers(request)
        envelope = InternalEnvelope.model_validate_json(request.body)
    except (ValueError, ValidationError):
        return _error("Некорректный запрос", 400)
    if envelope.tool not in SAFE_TOOL_NAMES:
        return _error("Не найдено", 404)
    try:
        actor = User.objects.select_related("role").get(
            pk=actor_id, is_active=True, access_revoked_at__isnull=True
        )
    except User.DoesNotExist:
        return _error("Не найдено", 404)

    arguments = dict(envelope.arguments)
    nested_key = arguments.pop("idempotency_key", "")
    if nested_key and nested_key != envelope.idempotency_key:
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.DENIED,
            decision="IDEMPOTENCY_MISMATCH",
        )
        return _error("Конфликт повторного запроса", 409)
    try:
        if envelope.tool in WRITE_TOOLS:
            result, replayed = _execute_write(
                actor,
                client_id=client_id,
                tool=envelope.tool,
                arguments=arguments,
                idempotency_key=envelope.idempotency_key,
                correlation_id=correlation_id,
            )
        else:
            if envelope.idempotency_key:
                raise ValidationError.from_exception_data("idempotency_key", [])
            result = _dispatch(actor, envelope.tool, arguments, correlation_id=correlation_id)
            replayed = False
        if not _safe_response(result):
            raise AdapterResultInvalid("unsafe MCP response")
    except DjangoValidationError as exc:
        decision = (
            "IDEMPOTENCY_CONFLICT" if getattr(exc, "code", "") == "idempotency_conflict" else "DENY"
        )
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.DENIED,
            decision=decision,
        )
        return _error(
            "Конфликт повторного запроса"
            if decision == "IDEMPOTENCY_CONFLICT"
            else "Некорректный запрос",
            409 if decision == "IDEMPOTENCY_CONFLICT" else 400,
        )
    except ValidationError:
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.DENIED,
            decision="INVALID",
        )
        return _error("Некорректный запрос", 400)
    except (PermissionDenied, QueryDenied):
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.DENIED,
            decision="DENY",
        )
        return _error("Не найдено", 404)
    except FinanceRateLimited:
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.DENIED,
            decision="RATE_LIMITED",
        )
        return _error("Временно недоступно", 429)
    except (FinanceUnavailable, AdapterUnavailable):
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.FAILED,
            decision="UPSTREAM_UNAVAILABLE",
        )
        return _error("Временно недоступно", 503)
    except AdapterResultInvalid:
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.FAILED,
            decision="RESPONSE_BLOCKED",
        )
        return _error("Временно недоступно", 502)
    except Exception:
        _audit(
            actor,
            tool=envelope.tool,
            correlation_id=correlation_id,
            client_id=client_id,
            status=EventStatus.FAILED,
            decision="INTERNAL_ERROR",
        )
        return _error("Временно недоступно", 500)

    _audit(
        actor,
        tool=envelope.tool,
        correlation_id=correlation_id,
        client_id=client_id,
        status=EventStatus.SUCCESS,
        decision="REPLAY" if replayed else "ALLOW",
    )
    return _no_store(JsonResponse(result))
