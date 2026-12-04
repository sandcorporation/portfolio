#!/usr/bin/env bash
# scripts/ci/db.sh 시험 — 가짜 docker 가 부른 명령을 기록한다. 네트워크·도커 없음.
#   bash scripts/ci/db_test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ci/pinned-images.env
. "$here/pinned-images.env"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat >"$tmp/docker" <<'SH'
#!/usr/bin/env bash
echo "$*" >>"$CALLS"
case "$1 $2" in
  "pull -q") [ -z "${PULL_FAIL:-}" ] || [[ "$3" != "$PULL_FAIL"* ]] ;;
  "login ghcr.io") cat >/dev/null ;;
  *) ;;
esac
SH
chmod +x "$tmp/docker"
export PATH="$tmp:$PATH" RUNNER_TEMP="$tmp" CALLS="$tmp/calls"
fail=0

run_start() { # 이름, 기대하는 run 이미지
  : >"$CALLS"
  bash "$here/db.sh" start
  for _ in $(seq 1 100); do grep -q '^run ' "$CALLS" && break; sleep 0.1; done
  if ! grep -q "^run .* $2 --skip-log-bin" "$CALLS"; then
    echo "실패: $1 — run 이 $2 로 안 돌았다"; cat "$CALLS"; fail=1
  fi
}

run_start "미러에서 받는다" "$MYSQL_MIRROR@$MYSQL_DIGEST"
grep -q '^login' "$CALLS" && { echo "실패: 토큰이 없는데 로그인했다"; fail=1; }

PULL_FAIL="$MYSQL_MIRROR" run_start "미러에 없으면 Hub 의 같은 digest" "mysql:$MYSQL_TAG@$MYSQL_DIGEST"

GH_TOKEN=t GH_ACTOR=a run_start "토큰이 있으면 ghcr 에 로그인한다" "$MYSQL_MIRROR@$MYSQL_DIGEST"
grep -q '^login ghcr.io' "$CALLS" || { echo "실패: 토큰이 있는데 로그인하지 않았다"; fail=1; }

# tmpfs 자료 폴더와 내구성 끔이 빠지지 않았는지
grep -q -- '--tmpfs /var/lib/mysql' "$CALLS" || { echo "실패: tmpfs 없음"; fail=1; }
grep -q -- '--innodb-flush-log-at-trx-commit=0' "$CALLS" || { echo "실패: 내구성 끄기 없음"; fail=1; }

[ "$fail" -eq 0 ] && echo "db_test 통과"
exit "$fail"
