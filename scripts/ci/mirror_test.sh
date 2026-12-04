#!/usr/bin/env bash
# scripts/ci/mirror-images.sh 시험 — 가짜 docker. 네트워크 없음.  bash scripts/ci/mirror_test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ci/pinned-images.env
. "$here/pinned-images.env"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat >"$tmp/docker" <<'SH'
#!/usr/bin/env bash
# docker buildx imagetools inspect|create …
echo "$*" >>"$CALLS"
case "$3" in
  inspect)
    case "$*" in
      *--format*) echo "${INSPECT_DIGEST}" ;;
      *) [ -n "${PRESENT:-}" ] ;;
    esac ;;
  create) [[ "$*" != *"${CREATE_FAIL_FROM:-@@}"* ]] ;;
esac
SH
chmod +x "$tmp/docker"
export PATH="$tmp:$PATH" CALLS="$tmp/calls"
fail=0
run() { : >"$CALLS"; bash "$here/mirror-images.sh" >"$tmp/out" 2>&1; }

PRESENT=1 INSPECT_DIGEST="$MYSQL_DIGEST" run || { echo "실패: 있으면 성공해야 한다"; fail=1; }
grep -q ' create ' "$CALLS" && { echo "실패: 이미 있는데 복사했다"; fail=1; }

INSPECT_DIGEST="$MYSQL_DIGEST" run || { echo "실패: 없으면 복사해 성공"; fail=1; }
grep -q "create --tag $MYSQL_MIRROR:$MYSQL_TAG mirror.gcr.io/library/mysql@$MYSQL_DIGEST" "$CALLS" || { echo "실패: 거울에서 복사하지 않았다"; fail=1; }

CREATE_FAIL_FROM=mirror.gcr.io INSPECT_DIGEST="$MYSQL_DIGEST" run || { echo "실패: 거울이 안 되면 Hub 로"; fail=1; }
grep -q "create --tag $MYSQL_MIRROR:$MYSQL_TAG mysql@$MYSQL_DIGEST" "$CALLS" || { echo "실패: Hub 로 복사하지 않았다"; fail=1; }

if INSPECT_DIGEST=sha256:other run; then echo "실패: digest 가 다르면 실패해야 한다"; fail=1; fi

[ "$fail" -eq 0 ] && echo "mirror_test 통과"
exit "$fail"
