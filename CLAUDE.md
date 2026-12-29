## Agent skills

### Issue tracker

Issues live in GitHub Issues for sandcorporation/portfolio (via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Git

이슈·명세·브랜치·커밋·PR 규칙은 project-bootstrap references/6-git-conventions.md 를 따른다.

예외(이 저장소에만 있는 것):
- staging 흐름: 리뷰 순환 모음 갈래는 `staging`이고 staging→main 은 merge commit(squash 아님)이다. base가 `staging`인 PR은 PR 검사가 안 돌아(`pr-check.yml`의 `branches-ignore: [staging]`) 같은 브랜치를 base `main`으로 열어 검사한다.
- staging 병합 PR의 `Closes`는 이슈를 닫지 않으니 staging→main PR 본문에 `Closes`를 모은다.
- `CLAUDE.md`들·`docs/`·코드의 `#N`·`issue N`은 2026-11-09 재생성 전 번호로 비공개 `portfolio-archive`의 이슈다(아래 작업 흐름).

## 작업 흐름

- 작업자는 Orca 워커로 띄우고, Orca가 이슈마다 만든 워크트리(브랜치도 Orca가 정함)에서 작업해 `origin/main`으로 PR을 연다. 끝나면 조율자가 그 워크트리를 Orca로 지운다.
- PR 검사 기준은 GitHub Actions `PR 검사`(`.github/workflows/pr-check.yml`, 2026-11-09 대표 결정): GitHub 호스팅 실행기에서 파괴적 migrate 검사(`scripts/ci/migrate-guard.sh`, jenkins-shared 복사본)와 `make check`와 같은 단계(MySQL service container)를 돌린다. `pull_request`만(`pull_request_target` 금지)·`contents: read`·secrets 없음·self-hosted 실행기 금지 — 공개 저장소에서 남의 PR 코드가 돈다. 결과는 `gh pr checks <PR> --watch`로 보고 초록이면 squash 병합한다. 출발 갈래가 `exp/`로 시작하는 PR은 `check` 첫 단계 「실험 갈래(exp/) 막기」가 실패시킨다(실험은 병합하지 않는다 — 운영에 들이려면 평소 갈래에서 PR을 다시 낸다, issue 23). 캐시(uv·pnpm 저장소·mypy)는 main push 실행만 저장하고 PR은 main 캐시를 복원만 한다(PR이 만든 캐시는 다른 PR이 못 씀); 키는 lock 파일 해시, 합계 10GB 안.
- CI(워크플로·`scripts/ci/`·시험 DB·캐시·이미지 빌드)를 만지기 전에 `docs/ops/ci.md`를 읽는다.
- `staging` 갈래: 개선·기능을 모으는 갈래다. base가 `staging`인 PR은 PR 검사가 돌지 않고(`pr-check.yml`의 `branches-ignore: [staging]`) 작업자가 로컬 가벼운 검사만 돌려 병합하며, main으로 내보낼 때(base `main` PR) 전체 검사가 돈다.
- 시험이 실패하면 그 시험만 좁혀(`-k`, 파일 지정, vitest 파일 지정) 다시 돌린다. 시험 묶음 전체(`make check`·`make test` 전체·`scripts/ci/check.sh`)는 로컬에서 돌리지 않는다. 로컬에서는 바꾼 부분과 관련된 시험·lint·typecheck만 돌리고, PR을 열어 Actions 결과를 기다린다(`gh pr checks <PR> --watch`). CI가 실패하면 실패한 시험만 로컬에서 좁혀 고친 뒤 다시 push한다(작업자가 시험 하나 실패에 전체 묶음을 다시 돌려 시간을 썼다, 2026-11-02 대표 지적). 작업자는 Actions `PR 검사`가 초록일 때만 squash 병합한다(main 직접 push 금지 — ruleset 「main: PR 검사 통과 필수」가 `check` 잡 초록을 요구하고 직접·강제 push를 막는다). 지우기·이름 바꾸기·null 불가 전환 migration은 expand/contract 두 배포로 나누고 contract 쪽 파일에 `# sandcorp: destructive-ok — <이유>`(jenkins-shared README 「파괴적 migrate 검사」).
- 배포(#5, 2026-11-09 대표 지시): main에 병합하면 Actions `release`(`.github/workflows/release.yml`)가 PR 검사(`pr-check.yml`, workflow_call)와 이미지(`image.yml`, `ubuntu-24.04-arm`에서 `ghcr.io/sandcorporation/portfolio:<sha>`, 빌드 인자 `AUTHKIT_VIA_HTTPS=1`)를 나란히 돌리고, 둘 다 초록이면 `production` 브랜치 fast-forward(`scripts/ci/promote.sh`, 시험 `promote_test.sh`)를 돈다. **production 머리 = 운영 버전**이고 앞으로만 간다(ruleset: 강제 push·삭제 금지, 사람이 직접 push하지 않는다). Jenkins `sandcorp-portfolio`는 production push만 보고 검사·이미지 빌드 없이 Actions가 GHCR에 게시한 sha 이미지를 받아 `oracle`에서 pull·migrate·교체·헬스 확인만 한다(공용 라이브러리 `sandcorp` `sandcorpDeploy` `deployFrom: 'production'`; 헬스 실패면 직전 성공 이미지로 자동 롤백). macOS·Jenkins home fallback은 없다. 되돌리기는 main에 revert PR(승격이 따라감), 급하면 Jenkins `ROLLBACK_SHA`로 Actions가 이미 게시한 이미지를 배포(production 그대로). `docs/ops/offhost-build.md`. `deploy/deploy.sh`는 로컬 운영 compose 확인용이다. 배포 잡과 서버 설정(env 파일, NPMplus, DNS, OCI)은 조율자가 다룬다. 작업자는 원격 호스트에 쓰지 않는다.
- 스펙은 #1, 티켓은 그 하위 이슈다. `CLAUDE.md`들·`docs/`·코드의 `#N`·`issue N`은 2026-11-09 저장소 재생성 전 번호로, 비공개 `sandcorporation/portfolio-archive`의 이슈다(`docs/agents/issue-tracker.md`).

## 명령

저장소 루트에서 `make <대상>`. 백엔드는 `backend/`(uv, Python 3.14), 프론트는 `frontend/`(pnpm).

- 시험: `make test` (= `make test-backend` + `make test-frontend`). 백엔드 시험은 MySQL을 쓴다 — `make db`가 `mysql:26.10.0`(utf8mb4_0900_as_cs, 운영 OCI HeatWave와 같은 판·콜레이션)을 `portfolio-dev` 프로젝트로 `127.0.0.1:15442`에 띄운다(`make test-backend`가 알아서 부른다). 시험 설정은 포트 15442를 본다(운영 기본 3306). 백엔드 시험 전체는 30초 안에 끝나야 한다. 시험 하나의 본문 CPU(이 프로세스+자식, 픽스처 제외)는 1.0초 한도(#137, 목표 0.5초): `backend/tests/conftest.py` 훅이 넘은 통과를 실패로 바꾸고 기본값과 `make test-backend`의 `PORTFOLIO_TEST_CPU_LIMIT`(초, 0이면 끔)가 같은 1.0이다. 한도를 올리거나 시험별 예외를 두지 말고 원인을 줄인다(올리는 건 사람의 결정, 환경별로만). 재기: `cd backend && uv run pytest --junitxml=/tmp/j.xml` 뒤 `python3 scripts/junit-slowest.py /tmp/j.xml 25 0.3`(junit `cpu_seconds`=본문, `time`=픽스처 포함 — 둘이 크게 다르면 픽스처가 느린 것). 시험 DB 첫 생성(마이그레이션)은 첫 시험 setup에 약 8초가 붙는다. MySQL에서만 보이는 성질(대소문자 구분, 첫 열람 유일, PDF 워커 둘의 SKIP LOCKED)은 `tests/test_mysql.py`.
- 새 시험은 test-speed-budget 스킬 「시험 짜는 법」을 따른다: 단위는 DB·네트워크·sleep 없이, DB 는 꼭 필요한 시험만, 공용 데이터는 한 번만 만든다, e2e 는 핵심 흐름만.
- 린트: `make lint` (ruff format --check, ruff check, eslint). 고치기: `cd backend && uv run ruff format . && uv run ruff check --fix .`
- 타입: `make typecheck` (mypy strict + django-stubs, `tsc --noEmit`).
- 생성: `make gen` — 백엔드 블록 스키마(Pydantic)에서 JSON Schema와 `frontend/src/blocks/types.gen.ts`를 다시 만든다. `make gen-check`는 차이가 없는지 본다(`make check`에 포함).
- 전부(로컬에서 돌리지 않는다 — PR 검사 잡이 돌리는 것): `make check` (마지막에 `make build-frontend`로 운영 빌드까지 — #107의 CSS 빈 선택자처럼 lightningcss 축소에서만 나는 오류를 잡는다).
- 새 블록 추가 절차: `frontend/src/blocks/README.md`.
- 워크트리 의존성(issue 104): 워크트리마다 `uv sync`·`pnpm install`을 해도 내려받기는 기계 공용 저장소를 쓴다 — uv는 기본 캐시(`UV_CACHE_DIR`로 바꿈), pnpm은 기본 content-addressable store(`PNPM_STORE_DIR`로 바꿈)에서 하드링크로 채운다. 저장소에 기계별 절대 경로를 넣거나 `--store-dir`을 워크트리 안으로 지정하지 않는다.
- 기능 설명은 명세와 이슈에 쓴다. 저장소 문서에는 코드만 봐서는 모르는 함정만 이슈 번호와 함께 한두 줄 남긴다(project-bootstrap references/6-git-conventions.md 「기능 설명」). 루트에는 모든 일에 필요한 것만 적는다. 작업자는 명령이 바뀌는 티켓에서 이 「명령」 절을 함께 고친다.
- 로컬 실행: `make dev-frontend`(Vite, :5173)와 `make dev-backend`(Django, :8000)를 따로 띄우고 http://localhost:8000 을 연다. Django가 HTML 셸을 내리고 Vite dev 서버의 스크립트를 붙인다.
- 운영 compose 로컬 확인: `.env.example`을 `.env`로 복사해 값을 채우고(`DJANGO_ALLOWED_HOSTS`에 `localhost`) `COMPOSE_PROJECT_NAME=portfolio-local COMPOSE_FILE=docker-compose.prod.yml:docker-compose.local.yml bash deploy/deploy.sh` → http://127.0.0.1:18091 (DB는 `docker-compose.local.yml`의 로컬 MySQL이 `.env`의 `DB_*`를 덮는다; `make prod-local`은 migrate 없이 띄우기만). 끝나면 `make prod-local-down`.
