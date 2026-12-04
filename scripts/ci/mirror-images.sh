#!/usr/bin/env bash
# CI 가 쓰는 외부 이미지를 ghcr 미러에 올려 둔다(B10) — release.yml 의 image.yml mirror 잡이 main 에서만 부른다.
# 같은 digest 로 복사하므로 미러의 `@sha256:…` 는 원본과 똑같다. GITHUB_TOKEN(packages: write)으로 로그인한 뒤에 부른다.
# 이미 미러에 있으면 아무것도 하지 않는다. 원본은 Docker Hub 의 Google 거울에서 먼저, 안 되면 Hub 에서 받는다.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ci/pinned-images.env
. "$here/pinned-images.env"

target="$MYSQL_MIRROR@$MYSQL_DIGEST"
if docker buildx imagetools inspect "$target" >/dev/null 2>&1; then
  echo "미러에 이미 있음: $target"
  exit 0
fi
for source in "mirror.gcr.io/library/mysql@$MYSQL_DIGEST" "mysql@$MYSQL_DIGEST"; do
  if docker buildx imagetools create --tag "$MYSQL_MIRROR:$MYSQL_TAG" "$source"; then
    got="$(docker buildx imagetools inspect "$MYSQL_MIRROR:$MYSQL_TAG" --format '{{.Manifest.Digest}}')"
    if [ "$got" != "$MYSQL_DIGEST" ]; then
      echo "::error::미러 digest 가 다르다: $got (기대 $MYSQL_DIGEST)"
      exit 1
    fi
    echo "미러에 올림: $target"
    exit 0
  fi
  echo "::notice title=미러::$source 에서 복사하지 못했다 — 다음 원본을 시도한다"
done
echo "::error::미러에 올리지 못했다"
exit 1
