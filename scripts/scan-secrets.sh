#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ORBIT secrets scan (dependency-free).
#
# Scans every file git would consider — tracked files plus untracked files that
# are NOT ignored — for high-signal credential patterns, and rejects files that
# must never be committed (.env, private keys, keystores).
#
# Findings are reported as `file:line` and a rule name only. Matched values are
# never printed, so the output is safe for terminals and CI logs.
#
# This is a best-effort pattern scan, not a replacement for a dedicated scanner:
# it cannot detect secrets that do not match a known pattern. CI adds gitleaks
# in Phase 11 (see IMPLEMENTATION_PLAN.md).
#
# Usage:  scripts/scan-secrets.sh      exit 0 = clean, 1 = findings
# Compatible with macOS bash 3.2 and GNU/Linux.
# -----------------------------------------------------------------------------
set -euo pipefail

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

self="scripts/scan-secrets.sh" # contains the patterns themselves
findings=0

list_files() {
  git ls-files -z --cached --others --exclude-standard -- . ":(exclude)$self"
}

report() { # rule location
  printf '  [%s] %s\n' "$1" "$2"
  findings=$((findings + 1))
}

# A token must not be glued to a preceding identifier character, which avoids
# false positives inside kebab-case words such as "task-...".
b='(^|[^A-Za-z0-9_-])'

scan_rule() { # name ERE [allow-ERE]
  local name="$1" pattern="$2" allow="${3:-}" hits line
  hits="$(list_files | xargs -0 -r grep -nIHsE -e "$pattern" -- 2>/dev/null || true)"
  if [[ -n "$allow" && -n "$hits" ]]; then
    hits="$(printf '%s\n' "$hits" | grep -vE -e "$allow" || true)"
  fi
  [[ -z "$hits" ]] && return 0
  while IFS= read -r line; do
    report "$name" "$(printf '%s' "$line" | cut -d: -f1,2)"
  done <<< "$hits"
}

echo "Scanning tracked and untracked (non-ignored) files for secrets..."

# 1. Files that must never be committed, whatever they contain.
forbidden='(^|/)\.env$|(^|/)\.env\.[^/]+$|\.(pem|key|p12|pfx|jks|keystore)$|(^|/)id_(rsa|dsa|ecdsa|ed25519)$'
allowed='(^|/)\.env\.example$'
while IFS= read -r -d '' f; do
  if [[ "$f" =~ $forbidden ]] && ! [[ "$f" =~ $allowed ]]; then
    report "forbidden-file" "$f"
  fi
done < <(list_files)

# 2. Credential patterns in file contents.
scan_rule "private-key"       '-----BEGIN ([A-Z0-9]+ )*PRIVATE KEY( BLOCK)?-----'
scan_rule "aws-access-key-id" "${b}(AKIA|ASIA)[0-9A-Z]{16}"
scan_rule "github-token"      "${b}(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})"
scan_rule "anthropic-api-key" "${b}sk-ant-[A-Za-z0-9_-]{20,}"
scan_rule "openai-style-key"  "${b}sk-(proj-|svcacct-|admin-)?[A-Za-z0-9_-]{32,}"
scan_rule "clerk-secret-key"  "${b}sk_(live|test)_[A-Za-z0-9]{20,}"
scan_rule "slack-token"       "${b}xox[abposr]-[A-Za-z0-9-]{10,}"
scan_rule "google-api-key"    "${b}AIza[0-9A-Za-z_-]{35}"
scan_rule "nvidia-api-key"    "${b}nvapi-[A-Za-z0-9_-]{20,}"
scan_rule "jwt"               "${b}eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
# scheme://user:password@host — documented placeholders are allowed:
# CHANGE_ME, ${VAR}, <password>, the literal word "password", and redaction
# markers ([REDACTED] / {REDACTED}) used in redaction tests.
# The user part may be empty (e.g. redis://:password@host).
scan_rule "credential-in-url" '[a-z][a-z0-9+.-]*://[^/:@[:space:]]*:[^/@[:space:]]+@' \
  'CHANGE_ME|\$\{|<password>|:password@|\[REDACTED\]@|\{REDACTED\}@'

scanned="$(list_files | tr -cd '\0' | wc -c | tr -d ' ')"
if (( findings > 0 )); then
  echo "secrets scan: FAILED - $findings finding(s) in $scanned files. Values are not printed; inspect the locations above." >&2
  exit 1
fi
echo "secrets scan: clean ($scanned files scanned)"
