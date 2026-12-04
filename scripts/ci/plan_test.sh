#!/usr/bin/env bash
# scripts/ci/plan.sh 시험 — bash scripts/ci/plan_test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fail=0
expect() { # 기대값, 파일들…
  local want="$1"; shift
  local got
  got="$(printf '%s\n' "$@" | bash "$here/plan.sh" | sed -n 1p)"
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
# 초안(DRAFT=true): 전체(full)는 꺼지고 heavy는 그대로
[ "$(printf 'backend/core/views.py\n' | DRAFT=true bash "$here/plan.sh" | tr '\n' ' ')" = "heavy=true full=false " ] || { echo "실패: 초안은 heavy=true full=false"; fail=1; }
[ "$(printf 'backend/core/views.py\n' | bash "$here/plan.sh" | tr '\n' ' ')" = "heavy=true full=true " ] || { echo "실패: 일반은 full=true"; fail=1; }
[ "$(printf 'docs/a.md\n' | DRAFT=true bash "$here/plan.sh" | tr '\n' ' ')" = "heavy=false full=false " ] || { echo "실패: 초안 문서만"; fail=1; }
# light_select.sh (저장소 루트 기준)
root="$(cd "$here/../.." && pwd)"
sel() { (cd "$root" && printf '%s\n' "$@" | bash scripts/ci/light_select.sh); }
case "$(sel backend/tests/test_blog.py | sed -n 1p)" in "tests=tests/test_blog.py") ;; *) echo "실패: 시험 파일 직접"; fail=1 ;; esac
case "$(sel backend/tests/conftest.py | sed -n 1p)" in "tests=ALL") ;; *) echo "실패: conftest는 ALL"; fail=1 ;; esac
case "$(sel backend/services/blog.py | sed -n 1p)" in "tests=tests/"*test_blog*) ;; *) echo "실패: 앱 import 시험 고르기"; fail=1 ;; esac
case "$(sel docs/a.md | tr '\n' ' ')" in "tests= front= ") ;; *) echo "실패: 고를 것 없음"; fail=1 ;; esac
[ "$(printf '' | bash "$here/plan.sh" | sed -n 1p)" = "heavy=true" ] || { echo "실패: 빈 목록은 전체"; fail=1; }
[ "$fail" -eq 0 ] && echo "plan_test 통과"
exit "$fail"
