#!/usr/bin/env bash
# scripts/ci/image_inputs.sh 시험 — bash scripts/ci/image_inputs_test.sh. 망 없음, 임시 저장소.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
fail=0

# 1) Dockerfile의 COPY 원본(빌드 단계끼리 복사하는 --from 제외)이 모두 입력 목록 안에 있다.
inputs=$(sed -n 's/^INPUTS=(\(.*\))$/\1/p' "$here/image_inputs.sh")
while read -r src; do
  top="${src%%/*}"
  case " $inputs " in *" $top "*) ;; *) echo "실패: Dockerfile COPY 원본 '$src'가 image_inputs.sh INPUTS에 없다"; fail=1 ;; esac
done < <(grep -E '^COPY ' "$root/Dockerfile" | grep -v -- '--from=' | awk '{for(i=2;i<NF;i++) print $i}')

# 2) 해시 동작: 입력 파일이 바뀌면 달라지고, 문서·CI 설정만 바뀌면 같다.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
git init -q .
git config user.email t@t && git config user.name t
mkdir -p backend frontend fixtures docs .github
for f in Dockerfile .dockerignore backend/a frontend/a fixtures/a docs/a .github/a; do echo 1 >"$f"; done
git add -A && git commit -qm base
h0=$(bash "$here/image_inputs.sh" X=1)
echo 2 >docs/a; echo 2 >.github/a; echo 2 >README.md; git add -A && git commit -qm docs
[ "$(bash "$here/image_inputs.sh" X=1)" = "$h0" ] || { echo "실패: 문서·CI만 바뀌었는데 해시가 달라졌다"; fail=1; }
for f in Dockerfile backend/a frontend/a fixtures/a; do
  echo 3 >"$f"; git add -A && git commit -qm "$f"
  [ "$(bash "$here/image_inputs.sh" X=1)" != "$h0" ] || { echo "실패: $f 가 바뀌었는데 해시가 같다"; fail=1; }
  h0=$(bash "$here/image_inputs.sh" X=1)
done
[ "$(bash "$here/image_inputs.sh" X=2)" != "$h0" ] || { echo "실패: 빌드 인자가 달라도 해시가 같다"; fail=1; }

[ "$fail" -eq 0 ] && echo "image_inputs_test 통과"
exit "$fail"
