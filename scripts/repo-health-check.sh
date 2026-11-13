#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# ORBIT repository health check.
#
# Verifies that this checkout is a real, persistent, correctly wired copy of the
# ORBIT repository and that it is backed up on GitHub:
#
#   1. the work tree is on a local disk and not in a temporary directory
#   2. `origin` points at the ORBIT GitHub repository
#   3. the active branch is `main`
#   4. foundation files exist on disk and are tracked by git
#   5. the secrets scan is clean
#   6. the working tree has no uncommitted changes          (warning only)
#   7. local HEAD equals the remote branch after a fetch     (skipped offline)
#
# Usage:  scripts/repo-health-check.sh [--offline]
#   --offline   skip the network fetch and the remote comparison
# Exit:   0 = healthy (warnings allowed), 1 = at least one check failed
#
# Override the expected remote with ORBIT_EXPECTED_REMOTE=owner/name.
# Compatible with macOS bash 3.2 and GNU/Linux.
# -----------------------------------------------------------------------------
set -euo pipefail

expected_remote="${ORBIT_EXPECTED_REMOTE:-samarth1574/orbit-autonomous-research-intelligence}"
offline=false
case "${1:-}" in
  "") ;;
  --offline) offline=true ;;
  *) echo "usage: $0 [--offline]" >&2; exit 2 ;;
esac

failures=0
pass() { printf '  PASS  %s\n' "$1"; }
warn() { printf '  WARN  %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1"; failures=$((failures + 1)); }

if ! repo_root="$(git rev-parse --show-toplevel 2>/dev/null)"; then
  echo "  FAIL  not inside a git work tree" >&2
  exit 1
fi
cd "$repo_root"
echo "ORBIT repository health check"
echo "  repo: $repo_root"

# 1. Persistent local storage -------------------------------------------------
device="$(df -P . | awk 'NR == 2 { print $1 }')"
mount_point="$(df -P . | awk 'NR == 2 { print $NF }')"
case "$device" in
  /dev/*) pass "work tree is on a local block device ($device, mounted at $mount_point)" ;;
  *) warn "work tree filesystem is '$device'; confirm it is persistent local storage" ;;
esac
case "$repo_root" in
  /tmp/* | /private/tmp/* | /var/folders/* | /private/var/folders/*)
    fail "work tree is inside a temporary directory" ;;
  *) pass "work tree is outside temporary directories" ;;
esac

# 2. Remote --------------------------------------------------------------------
origin_url="$(git remote get-url origin 2>/dev/null || true)"
case "$origin_url" in
  "") fail "no 'origin' remote is configured" ;;
  *"$expected_remote" | *"$expected_remote.git") pass "origin is $origin_url" ;;
  *) fail "origin is '$origin_url', expected a URL ending in $expected_remote" ;;
esac

# 3. Branch --------------------------------------------------------------------
branch="$(git branch --show-current)"
if [[ "$branch" == "main" ]]; then
  pass "active branch is main"
else
  warn "active branch is '${branch:-detached HEAD}'; checkpoints are pushed from main"
fi

# 4. Foundation files ------------------------------------------------------------
missing=0
for f in README.md LICENSE .gitignore .gitattributes .env.example \
         PROJECT_STATUS.md IMPLEMENTATION_PLAN.md CONTRIBUTING.md \
         docs/project-brief.md scripts/scan-secrets.sh scripts/repo-health-check.sh; do
  if [[ ! -f "$f" ]]; then
    fail "missing on disk: $f"; missing=$((missing + 1))
  elif ! git ls-files --error-unmatch -- "$f" > /dev/null 2>&1; then
    fail "on disk but not committed: $f"; missing=$((missing + 1))
  fi
done
(( missing == 0 )) && pass "foundation files exist on disk and are tracked by git"

# 5. Secrets -------------------------------------------------------------------
if scan_output="$(scripts/scan-secrets.sh 2>&1)"; then
  pass "secrets scan is clean"
else
  fail "secrets scan reported findings:"
  printf '%s\n' "$scan_output" | sed 's/^/          /'
fi

# 6. Working tree ----------------------------------------------------------------
changes="$(git status --porcelain | wc -l | tr -d ' ')"
if [[ "$changes" == "0" ]]; then
  pass "working tree is clean"
else
  warn "$changes uncommitted change(s); commit and push before ending a session"
fi

# 7. Remote backup ---------------------------------------------------------------
if ! git rev-parse --verify --quiet HEAD > /dev/null; then
  fail "no commits yet"
elif $offline; then
  warn "offline mode: remote backup not verified"
elif ! git fetch --quiet origin 2> /dev/null; then
  fail "could not fetch origin (network or credentials)"
elif ! git rev-parse --verify --quiet "refs/remotes/origin/$branch" > /dev/null; then
  fail "origin/$branch does not exist: this branch has never been pushed"
else
  counts="$(git rev-list --left-right --count "origin/$branch...HEAD")"
  behind="${counts%%[[:space:]]*}"
  ahead="${counts##*[[:space:]]}"
  if [[ "$ahead" == "0" && "$behind" == "0" ]]; then
    pass "HEAD $(git rev-parse --short HEAD) matches origin/$branch: backed up on GitHub"
  else
    fail "HEAD differs from origin/$branch (ahead $ahead, behind $behind): not fully backed up"
  fi
fi

echo
if (( failures > 0 )); then
  echo "health check: FAILED ($failures check(s))"
  exit 1
fi
echo "health check: OK"
