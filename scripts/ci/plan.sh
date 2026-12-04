#!/usr/bin/env bash
# PR 검사 계획 — 바뀐 파일 이름을 표준 입력으로 받아 무거운 단계를 돌릴지 정한다(#108).
# 출력: `heavy=true` | `heavy=false`. 전부 「문서」면 false, 하나라도 문서가 아니거나 목록이 비면 true.
#
# 초안 PR(환경변수 DRAFT=true)은 `full=false` — 린트·타입·바뀐 앱 시험만(scripts/ci/light_select.sh), 전체는 ready_for_review에서(#112).
# DRAFT가 true가 아니면 full=heavy.
#
# 「문서」의 정의는 이 파일 한 곳이다:
#   - docs/** 아래 전부
#   - *.md 중 시험·빌드·앱이 읽는 것이 아닌 것
# 시험·빌드·앱이 읽는 md는 문서가 아니다: backend/mcpserver/*.md(MCP 지침, 앱이 import 때 읽는다 — 도구 설명·시험이 대조).
# 그 밖의 .md(README·CLAUDE.md 등)는 문서, .txt(글꼴 라이선스 등)는 문서가 아니다(안전한 쪽).
set -euo pipefail

is_doc() {
  case "$1" in
    backend/mcpserver/*.md) return 1 ;;
    docs/* | *.md) return 0 ;;
    *) return 1 ;;
  esac
}

seen=0
heavy=false
while IFS= read -r f; do
  [ -n "$f" ] || continue
  seen=1
  if ! is_doc "$f"; then
    heavy=true
    break
  fi
done
[ "$seen" -eq 1 ] || heavy=true
echo "heavy=$heavy"
if [ "$heavy" = true ] && [ "${DRAFT:-}" != true ]; then echo "full=true"; else echo "full=false"; fi
