#!/usr/bin/env python3
"""워크플로 규칙 검사(정본 E4 잡 한도 lint, F6 split-lint, C1 고정 대기 lint) — 저장소 루트에서 돈다.

  - E4: 모든 잡(재사용 워크플로를 부르는 `uses:` 잡 제외)에 `timeout-minutes`가 있고 3 이하다.
        예외는 아래 EXCEPTIONS에만(대표 결정으로만 늘린다).
  - F6: pr-check.yml에 시험 쪼개기(strategy·matrix·shard·xdist)가 없다 — 시간은 쪼개서가 아니라 줄여서 맞춘다.
  - C1: backend/tests의 `time.sleep(`은 가짜 어댑터의 지연 흉내로 허용 목록에 있는 파일에만 있다.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 3
# (파일, 잡) -> 허용 분. arm 이미지 굽기·승격 잡은 #5부터의 기존 한도.
EXCEPTIONS = {("image.yml", "build"): 25, ("release.yml", "promote"): 5}
# 시험 속 time.sleep이 있어도 되는 파일(지연을 흉내 내는 가짜 — 사건을 기다리는 sleep이 아니다).
SLEEP_ALLOWED = {"test_health.py", "test_home_parallel.py"}
SPLIT = re.compile(r"^\s*(strategy:|matrix:)|pytest[^\n]*(\s-n\s|\s-n\d|--dist|--numprocesses|--shard)", re.M)


def jobs_of(text: str) -> dict[str, str]:
    """`jobs:` 아래 2칸 들여쓴 잡 이름 -> 그 잡의 본문 줄."""
    out: dict[str, list[str]] = {}
    cur = None
    in_jobs = False
    for line in text.splitlines():
        if re.match(r"^jobs:\s*$", line):
            in_jobs = True
            continue
        if in_jobs and re.match(r"^\S", line):
            in_jobs = False
        if in_jobs:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if m:
                cur = m.group(1)
                out[cur] = []
            elif cur is not None:
                out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def check() -> list[str]:
    errors: list[str] = []
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = wf.read_text()
        for job, body in jobs_of(text).items():
            if re.search(r"^    uses:", body, re.M):
                continue
            m = re.search(r"^    timeout-minutes:\s*(\d+)\s*(#.*)?$", body, re.M)
            if not m:
                errors.append(f"{wf.name}:{job} — timeout-minutes 없음")
                continue
            limit = EXCEPTIONS.get((wf.name, job), LIMIT)
            if int(m.group(1)) > limit:
                errors.append(f"{wf.name}:{job} — timeout-minutes {m.group(1)} > {limit}")
    pr = (ROOT / ".github/workflows/pr-check.yml").read_text()
    for m in SPLIT.finditer(pr):
        if not m.group(0).lstrip().startswith("#"):
            errors.append(f"pr-check.yml — 시험 쪼개기 금지: {m.group(0).strip()!r}")
    for t in sorted((ROOT / "backend/tests").glob("*.py")):
        if t.name not in SLEEP_ALLOWED and re.search(r"\btime\.sleep\(|\bsleep\(", t.read_text()):
            errors.append(f"backend/tests/{t.name} — sleep 사용(사건을 기다린다: 폴링·가짜 시계로)")
    return errors


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print(f"::error::{e}")
    sys.exit(1 if errs else 0)
