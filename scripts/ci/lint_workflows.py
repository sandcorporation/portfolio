#!/usr/bin/env python3
"""워크플로 규칙 검사(정본 E4 잡 한도 lint, F6 split-lint, C1 고정 대기 lint) — 저장소 루트에서 돈다.

  - E4: 모든 잡(재사용 워크플로를 부르는 `uses:` 잡 제외)에 `timeout-minutes`가 있고 3 이하다.
        예외는 아래 EXCEPTIONS에만(대표 결정으로만 늘린다).
  - F6: pr-check.yml에 시험 쪼개기(strategy·matrix·shard·xdist)가 없다 — 시간은 쪼개서가 아니라 줄여서 맞춘다.
  - B10: Dockerfile·compose의 외부 이미지는 `태그@sha256:…`로 고정돼 있고, mysql digest는 scripts/ci/pinned-images.env와 같다.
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


PIN_FILES = [
    "Dockerfile",
    "scripts/ci/check.Dockerfile",
    "docker-compose.yml",
    "docker-compose.local.yml",
    "docker-compose.prod.yml",
]
# FROM <ref> [AS x], COPY --from=<ref>, image: <ref> (compose의 ${…} 변수와 빌드 단계 이름은 건너뜀)
IMAGE_REF = re.compile(r"^\s*(?:FROM(?:\s+--\S+)?\s+|image:\s*|COPY\s+--from=)(\S+)", re.M | re.I)


def pin_errors() -> list[str]:
    errors: list[str] = []
    pinned = dict(
        line.split("=", 1) for line in (ROOT / "scripts/ci/pinned-images.env").read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    for name in PIN_FILES:
        text = (ROOT / name).read_text()
        stages = set(re.findall(r"\bAS\s+(\S+)", text, re.I))
        for ref in IMAGE_REF.findall(text):
            if ref in stages or ref.startswith("$") or ref == "scratch" or "${" in ref:
                continue
            if "@sha256:" not in ref:
                errors.append(f"{name} — 이미지 {ref} 가 digest로 고정돼 있지 않다(tag@sha256:…)")
            elif ref.startswith("mysql:") and not ref.endswith(f"{pinned['MYSQL_TAG']}@{pinned['MYSQL_DIGEST']}"):
                errors.append(f"{name} — {ref} 가 scripts/ci/pinned-images.env 와 다르다")
    return errors


def check() -> list[str]:
    errors: list[str] = pin_errors()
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
    # F15: 바깥 액션은 40자 sha로 고정(./로 시작하는 저장소 안 것은 제외), checkout은 persist-credentials: false, 워크플로 맨 위에 permissions.
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = wf.read_text()
        if not re.search(r"^permissions:", text, re.M):
            errors.append(f"{wf.name} — 맨 위 permissions 없음(최소 권한)")
        for n, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*-?\s*uses:\s*(\S+)", line)
            if m and not m.group(1).startswith("./") and not re.search(r"@[0-9a-f]{40}$", m.group(1)):
                errors.append(f"{wf.name}:{n} — 액션 {m.group(1)} 이 sha로 고정돼 있지 않다")
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if re.match(r"^\s*-\s*uses:\s*actions/checkout@", line):
                indent = len(line) - len(line.lstrip())
                body = []
                for nxt in lines[i + 1 :]:
                    if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                        break  # 다음 단계
                    body.append(nxt)
                if not any(re.match(r"^\s*persist-credentials:\s*false\b", b) for b in body):
                    errors.append(f"{wf.name}:{i + 1} — actions/checkout 에 persist-credentials: false 가 없다")
    # #119: 캐시 키는 .github/actions/cache-keys 한 곳 — 워크플로에 키 문자열을 직접 쓰면 PR 복원과 release 저장이 어긋난다.
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for n, line in enumerate(wf.read_text().splitlines(), 1):
            if re.match(r"^\s*key:\s*(corepack|uv|pnpm|mypy|db-template)-", line):
                errors.append(f"{wf.name}:{n} — 캐시 키를 직접 썼다(.github/actions/cache-keys 의 출력을 쓴다)")
    for t in sorted((ROOT / "backend/tests").glob("*.py")):
        if t.name not in SLEEP_ALLOWED and re.search(r"\btime\.sleep\(|\bsleep\(", t.read_text()):
            errors.append(f"backend/tests/{t.name} — sleep 사용(사건을 기다린다: 폴링·가짜 시계로)")
    return errors


if __name__ == "__main__":
    errs = check()
    for e in errs:
        print(f"::error::{e}")
    sys.exit(1 if errs else 0)
