#!/usr/bin/env bash
# 초안 PR의 「바뀐 앱 시험」 고르기(#112) — 바뀐 파일 이름을 표준 입력으로 받는다. 저장소 루트에서 돈다.
# 출력: `tests=<backend/tests 아래 파일들, 공백 구분>`  `front=<바뀐 frontend/src 파일들, 공백 구분>`
#   - backend/tests/test_*.py가 바뀌면 그 파일.
#   - backend/<앱>/… 이 바뀌면 그 앱을 import하는 시험 파일(`from <앱>`·`import <앱>`).
#   - backend/tests/conftest.py·fixtures·config 같은 공용이 바뀌면 시험 전체(tests=ALL).
#   - 고를 것이 없으면 빈 값 — 그 단계는 건너뛴다. 전체 시험은 ready_for_review(초안 해제)에서 돈다.
set -euo pipefail
declare -A pick=()
all=false
front=()
while IFS= read -r f; do
  case "$f" in
    backend/tests/test_*.py) pick["${f#backend/}"]=1 ;;
    backend/tests/* | backend/config/* | backend/pyproject.toml | backend/uv.lock) all=true ;;
    backend/*/*)
      app="${f#backend/}"; app="${app%%/*}"
      while IFS= read -r t; do pick["$t"]=1; done < <(
        grep -rlE "^\s*(from|import) $app(\.| |$)" backend/tests --include='test_*.py' 2>/dev/null | sed 's#^backend/##' || true)
      ;;
    frontend/src/*.ts | frontend/src/*.tsx | frontend/src/*/*.ts | frontend/src/*/*.tsx | frontend/src/*/*/*.ts | frontend/src/*/*/*.tsx)
      [ -f "$f" ] && front+=("$f") ;;
  esac
done
if $all; then echo "tests=ALL"; else echo "tests=$(printf '%s\n' "${!pick[@]}" | sort | tr '\n' ' ' | sed 's/ $//')"; fi
echo "front=${front[*]:-}"
