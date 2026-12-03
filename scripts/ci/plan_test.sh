#!/usr/bin/env bash
# scripts/ci/plan.sh 시험 — bash scripts/ci/plan_test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fail=0
expect() { # 기대값, 파일들…
  local want="$1"; shift
  local got
  got="$(printf '%s\n' "$@" | bash "$here/plan.sh")"
  if [ "$got" != "heavy=$want" ]; then
    echo "실패: $* → $got (기대 heavy=$want)"; fail=1
  fi
}
expect false docs/ops/offhost-build.md
expect false docs/adr/0001.md README.md CLAUDE.md backend/services/README.md
expect false docs/images/diagram.png
expect true  docs/ops/a.md backend/core/views.py
expect true  backend/mcpserver/blog_guide.md
expect true  docs/ops/a.md backend/mcpserver/tip_guide.md
expect true  .github/workflows/pr-check.yml
expect true  backend/core/og/fonts/Pretendard-OFL.txt
expect true  frontend/src/blocks/Embed.tsx
[ "$(printf '' | bash "$here/plan.sh")" = "heavy=true" ] || { echo "실패: 빈 목록은 전체"; fail=1; }
[ "$fail" -eq 0 ] && echo "plan_test 통과"
exit "$fail"
