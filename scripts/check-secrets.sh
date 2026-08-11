#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd -- "$PROJECT_ROOT"

failed=0
scan_tmp="$(mktemp "${TMPDIR:-/tmp}/fbm-secret-scan.XXXXXXXX")"
trap 'rm -f -- "$scan_tmp"' EXIT
while IFS= read -r tracked; do
  case "$tracked" in
    .env|.env.*|*.env|secrets/*|*/secrets/*)
      if [[ "$tracked" != ".env.example" ]]; then
        printf '%s\n' "forbidden tracked secret path: $tracked" >&2
        failed=1
      fi
      ;;
  esac
done < <(git ls-files)

patterns=(
  '-----BEGIN (OPENSSH|RSA|EC|DSA|PGP) PRIVATE KEY-----'
  'AKIA[0-9A-Z]{16}'
  'gh[pousr]_[A-Za-z0-9]{30,}'
  'sk-(proj-)?[A-Za-z0-9_-]{20,}'
  "(?i)(password|secret|token|api[_-]?key)[[:space:]]*=[[:space:]]*['\"][A-Za-z0-9_./+=:-]{20,}['\"]"
)
for pattern in "${patterns[@]}"; do
  if rg --hidden -n -I -e "$pattern" \
    --glob '!.git/**' \
    --glob '!tests/**' --glob '!**/tests/**' --glob '!docs/**' \
    --glob '!examples/**' --glob '!scripts/check-secrets.sh' . >"$scan_tmp"; then
    sed 's/^/suspected embedded secret: /' "$scan_tmp" >&2
    failed=1
  fi
done

if ((failed)); then
  printf '%s\n' 'secret scan failed' >&2
  exit 1
fi
printf '%s\n' 'secret scan passed'
