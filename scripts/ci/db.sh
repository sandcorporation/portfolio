#!/usr/bin/env bash
# CI 의 시험 DB(pr-check.yml). 로컬은 `make db`.
#   bash scripts/ci/db.sh start   백그라운드로 띄운다(설치와 겹친다)
#   bash scripts/ci/db.sh wait    준비를 기다리고 시험 사용자에게 시험 DB 권한을 준다
# 이미지는 digest 로 고정한다(scripts/ci/pinned-images.env). ghcr 미러(release 의 mirror 잡이 올린다)에서 먼저 받고,
# 미러에 없거나 못 받으면(미러를 처음 올리기 전·포크 PR) 같은 digest 를 Docker Hub 에서 받는다.
# 자료 폴더는 tmpfs, 이진 로그·performance_schema·디스크 동기화 끔(#112). 호스트 네트워크로 127.0.0.1:3306.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ci/pinned-images.env
. "$here/pinned-images.env"
name=ci-db
tmp="${RUNNER_TEMP:-/tmp}"
root_pw=portfolio-root

start() {
  # GH_TOKEN 이 있으면 ghcr 에 로그인한다(미러 패키지가 비공개일 수 있다). 없거나 실패해도 계속한다.
  if [ -n "${GH_TOKEN:-}" ]; then
    printf '%s' "$GH_TOKEN" | docker login ghcr.io -u "${GH_ACTOR:-github-actions}" --password-stdin >/dev/null 2>&1 || true
  fi
  if docker pull -q "$MYSQL_MIRROR@$MYSQL_DIGEST"; then
    image="$MYSQL_MIRROR@$MYSQL_DIGEST"
    echo "시험 DB 이미지: ghcr 미러 $MYSQL_DIGEST"
  else
    echo "::notice title=시험 DB 이미지::ghcr 미러에서 못 받아 Docker Hub 의 같은 digest 를 받는다"
    docker pull -q "mysql:$MYSQL_TAG@$MYSQL_DIGEST"
    image="mysql:$MYSQL_TAG@$MYSQL_DIGEST"
  fi
  docker run -d --name "$name" --network host --tmpfs /var/lib/mysql \
    -e MYSQL_DATABASE=portfolio -e MYSQL_USER=portfolio -e MYSQL_PASSWORD=portfolio \
    -e MYSQL_ROOT_PASSWORD="$root_pw" "$image" \
    --skip-log-bin --performance-schema=OFF --innodb-flush-log-at-trx-commit=0 \
    --innodb-doublewrite=OFF --skip-name-resolve
}

# 준비는 TCP 로 본다: 이미지 entrypoint 는 초기화 동안 소켓만 여는 임시 서버(--skip-networking)를 띄웠다
# 끄고 진짜 서버를 다시 띄운다. 소켓으로 보면 임시 서버에 통과해 GRANT 가 꺼진 틈에 ERROR 2002 를 받는다.
mysql_tcp() {
  docker exec "$name" mysql -h127.0.0.1 -P3306 --protocol=tcp -uroot -p"$root_pw" "$@"
}

wait_ready() {
  local i
  for i in $(seq 1 120); do
    mysql_tcp -e "SELECT 1" >/dev/null 2>&1 && break
    [ "$i" = 120 ] && { echo "::error::시험 DB 가 뜨지 않았다"; docker logs --tail 20 "$name" || true; return 1; }
    sleep 0.5
  done
  # pytest-django 가 test_portfolio 를 만들고 지운다.
  mysql_tcp -e "GRANT ALL PRIVILEGES ON \`test\_portfolio\`.* TO 'portfolio'@'%';"
}

case "${1:-}" in
  start) (start >"$tmp/ci-db.log" 2>&1 &) ;;
  wait) wait_ready || { cat "$tmp/ci-db.log" 2>/dev/null || true; exit 1; } ;;
  *) echo "쓰는 법: db.sh start|wait" >&2; exit 2 ;;
esac
