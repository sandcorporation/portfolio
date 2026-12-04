#!/usr/bin/env bash
# 이미지 입력 해시(정본 B8) — Dockerfile이 이미지에 넣는 것(COPY 원본)과 빌드 인자의 해시. 같으면 같은 이미지다.
#   bash scripts/ci/image_inputs.sh [빌드 인자…]   저장소 루트에서 부른다. 40자 16진수 한 줄.
# image.yml이 `portfolio:in-<해시>` 태그가 있으면 굽지 않고 `<sha>` 태그만 더 붙인다(문서·CI 설정만 바뀐 병합이 굽지 않는다).
# 입력 목록은 아래 INPUTS 한 곳 — Dockerfile에 COPY 원본이 늘면 image_inputs_test.sh가 실패한다(목록을 빠뜨리면 낡은 이미지가 배포된다).
set -euo pipefail
INPUTS=(Dockerfile .dockerignore backend frontend fixtures)
{
  for p in "${INPUTS[@]}"; do printf '%s %s\n' "$p" "$(git rev-parse "HEAD:$p")"; done
  printf 'arg %s\n' "$@"
} | git hash-object --stdin
