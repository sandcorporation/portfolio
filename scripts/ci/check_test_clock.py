#!/usr/bin/env python3
"""시험이 현재 시각을 새로 부르지 못하게 막는다(정본 C4, 본보기 laurio scripts/check_test_clock.py의 단순판).

`backend/tests/`에서 `timezone.now()`·`datetime.now(`·`datetime.utcnow(`·`date.today()`·`time.time()` 호출 수를
파일마다 센다. 지금 있는 것은 BASELINE(scripts/ci/test_clock_baseline.json)에 적혀 있고, 늘면 실패한다
(새 시험은 시각을 만들어 넣거나 고정한다). 줄면 알림만 — 줄인 만큼 BASELINE도 줄인다(`--write`).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).with_name("test_clock_baseline.json")
CALL = re.compile(r"\b(?:timezone\.now\(\)|datetime\.(?:now|utcnow)\(|date\.today\(\)|time\.time\()")


def counts() -> dict[str, int]:
    out: dict[str, int] = {}
    for f in sorted((ROOT / "backend/tests").rglob("*.py")):
        n = len(CALL.findall(f.read_text()))
        if n:
            out[str(f.relative_to(ROOT))] = n
    return out


def main() -> int:
    now = counts()
    if "--write" in sys.argv:
        BASELINE.write_text(json.dumps(now, indent=2, sort_keys=True) + "\n")
        return 0
    base = json.loads(BASELINE.read_text())
    bad = 0
    for path, n in now.items():
        if n > base.get(path, 0):
            print(f"::error::{path} — 시험이 현재 시각을 부르는 곳이 {base.get(path, 0)}→{n}로 늘었다(시각을 넣거나 고정한다)")
            bad = 1
    for path, n in base.items():
        if now.get(path, 0) < n:
            print(f"::notice::{path} — {n}→{now.get(path, 0)}: `python3 scripts/ci/check_test_clock.py --write`로 표를 줄인다")
    return bad


if __name__ == "__main__":
    sys.exit(main())
