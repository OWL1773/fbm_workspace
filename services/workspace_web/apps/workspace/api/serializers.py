from rest_framework import serializers

from apps.workspace.models import (
    Client,
    Comment,
    Decision,
    Discussion,
    Project,
    Specification,
    SpecificationVersion,
    Task,
    TaskChecklistItem,
)


class ClientSummarySerializer(serializers.ModelSerializer[Client]):
    class Meta:
        model = Client
        fields = ("id", "name", "slug")


class ProjectSerializer(serializers.ModelSerializer[Project]):
    client = ClientSummarySerializer(read_only=True)

    class Meta:
        model = Project
        fields = (
            "id",
            "client",
            "name",
            "code",
            "description",
            "status",
            "created_at",
            "updated_at",
        )


class TaskChecklistItemSerializer(serializers.ModelSerializer[TaskChecklistItem]):
    class Meta:
        model = TaskChecklistItem
        fields = ("id", "text", "position", "completed_at")


class TaskSerializer(serializers.ModelSerializer[Task]):
    checklist_items = TaskChecklistItemSerializer(many=True, read_only=True)

    class Meta:
        model = Task
        fields = (
            "id",
            "project_id",
            "title",
            "description",
            "status",
            "priority",
            "assignee_id",
            "due_at",
            "checklist_items",
            "created_at",
            "updated_at",
        )


class SpecificationVersionSerializer(serializers.ModelSerializer[SpecificationVersion]):
    class Meta:
        model = SpecificationVersion
        fields = ("id", "version_number", "body", "content_hash", "created_at")


class SpecificationSerializer(serializers.ModelSerializer[Specification]):
    class Meta:
        model = Specification
        fields = ("id", "project_id", "title", "status", "created_at", "updated_at")


class CommentSerializer(serializers.ModelSerializer[Comment]):
    class Meta:
        model = Comment
        fields = ("id", "task_id", "body", "author_id", "edited_at", "created_at")


class DiscussionSerializer(serializers.ModelSerializer[Discussion]):
    class Meta:
        model = Discussion
        fields = ("id", "project_id", "title", "is_closed", "created_at")


class DecisionSerializer(serializers.ModelSerializer[Decision]):
    class Meta:
        model = Decision
        fields = ("id", "project_id", "discussion_id", "title", "body", "pinned_at")
