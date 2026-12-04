#!/usr/bin/env bash
# 정적 검사(gen-check·lint·typecheck)를 시험과 겹쳐 돌린다(정본 C3, 본보기 sandcorp-kit tools/ci-static.sh).
#   static.sh start   세 검사를 백그라운드로 띄운다. nice 19라 시험·DB가 코어를 먼저 쓴다. 저장소 루트에서 부른다.
#   static.sh wait    끝나길 기다려 결과를 찍는다. 하나라도 실패하면 실패.
# 시험 CPU 한도는 CPU 초라 겹침에 걸리지 않는다. 결과 폴더는 RUNNER_TEMP(로컬은 TMPDIR) 아래.
set -u
mode="${1:-}"
dir="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/portfolio-static"
names=(gen-check lint typecheck)
cmds=("make gen-check" "make lint" "make typecheck")

run_all() {
  local pids=() i
  for i in "${!cmds[@]}"; do
    (
      start=$(date +%s)
      nice -n 19 bash -c "${cmds[$i]}" >"$dir/${names[$i]}.log" 2>&1
      echo "$? $(($(date +%s) - start))" >"$dir/${names[$i]}.status"
    ) &
    pids+=($!)
  done
  wait "${pids[@]}"
  touch "$dir/done"
}

case "$mode" in
  start)
    rm -rf "$dir" && mkdir -p "$dir"
    (run_all) >/dev/null 2>&1 &
    ;;
  wait)
    [ -d "$dir" ] || { echo "::error::static.sh start가 먼저 돌지 않았다"; exit 1; }
    for _ in $(seq 1200); do
      [ -f "$dir/done" ] && break
      sleep 0.25
    done
    failed=0
    for i in "${!cmds[@]}"; do
      code=missing secs=0
      [ -f "$dir/${names[$i]}.status" ] && read -r code secs <"$dir/${names[$i]}.status"
      echo "::group::${names[$i]} — 종료 ${code}, ${secs}초: ${cmds[$i]}"
      cat "$dir/${names[$i]}.log" 2>/dev/null
      echo "::endgroup::"
      [ "$code" = 0 ] || { echo "::error::${names[$i]} 실패(종료 ${code})"; failed=1; }
    done
    exit "$failed"
    ;;
  *)
    echo "사용: static.sh start|wait" >&2
    exit 2
    ;;
esac
