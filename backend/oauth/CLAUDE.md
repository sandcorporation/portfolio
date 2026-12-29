# oauth — 인증

- 소유자: `oauth/kit_owner.py`의 훅이 `sub == AUTH_OWNER_SUB`이고 발급자가 sandcorp-auth일 때만 기존 `User`(username=sub)를 돌려주고 owner 멤버십(ACTIVE)·`owner` 역할 배정을 멱등으로 만든다(`FederatedSubject` 행은 훅이 아니라 키트가 만든다). `oauth/kit_checks.py`가 토큰 검사 셋을 더한다: `acct` 클레임 있음·`amr`에 `fed`(또는 `amr`이 문자열 목록이 아님)·`sub != AUTH_OWNER_SUB`(비면 전부) 거절. admin 로그인(`oauth/admin_login.py`, authkit 코드 흐름 그대로)은 로그인 직후 `ensure_owner_membership`을 부른다. `AUTH_OWNER_SUB`가 비면 `/mcp`는 전: 503, 이제: 401(키트 검사가 거절).
- admin API: `oauth/kit_bearer.py::KitAdminAuth`(ninja)가 키트가 검증해 둔 `AccessToken`(`request.kit_access_token`)을 `request.auth`로 준다(스코프 `portfolio.admin`). `AccessToken.scopes`는 `scope_map` 뒤 실효 스코프(`portfolio.*`), 토큰이 가진 원본은 `raw_scopes` — 두 `whoami`(MCP·`/api/admin/whoami`)는 `raw_scopes`(`['admin']`)와 `exp`를 낸다.
- sandcorp-authkit은 로그인(admin 코드 흐름)과 admin API의 401/403 응답(`core/api.py`의 `install_bearer_errors`, `oauth/kit_bearer.py`의 거절)에 쓴다. 이 저장소에는 어댑터 한 파일(`backend/oauth/auth.py`: `login_config`·`jwks_cache`·`clock`·`token_transport`·`protected_resource_metadata`)만 — `/mcp`·`/api/admin/*` bearer 검증은 sandcorp-kit(`backend/config/CLAUDE.md`)이 맡는다(결정 기록 `docs/adr/0003-sandcorp-kit-adoption.md`). 의존성은 ssh git 소스(태그 고정)다. Actions 이미지는 `AUTHKIT_VIA_HTTPS=1`로 https로 받고(공개 저장소), 로컬 빌드(`scripts/ci/check.sh` 포함)는 `--ssh default`가 필요하다(로컬: `docker build --ssh default=$HOME/.ssh/github .`). 운영자 로그인 뷰는 `backend/oauth/admin_login.py`.

## 다른 곳에 적힌 설명

- sandcorp-kit 설정(발급자·audience·스코프·미들웨어): `backend/config/CLAUDE.md`.
