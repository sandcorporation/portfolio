# 0003. /mcp·admin API의 bearer 검증과 소유자 정체를 sandcorp-kit으로 옮긴다

- 상태: 채택 (2026-12-02, issue 81 — 사슬 1 #93, 사슬 2 #89)
- 키트: `sandcorp-kit` `django-v0.2.0` (공개 저장소, https git 소스)

## 맥락

`/mcp`(Streamable HTTP, 도구 76개)와 `/api/admin/*`는 `sandcorp-authkit`의 bearer 가드와 이 저장소의 MCP 프로토콜 구현(`mcpserver/views.py`·`protocol.py`·등록부)이 맡았다. 같은 일을 하는 공유 라이브러리 sandcorp-kit(토큰 검증·소유자 정체·도구 호출 감사·MCP 서버)이 생겨, 저장소마다 따로 든 구현을 하나로 모은다.

## 결정

- **단일 테넌트 + 리소스 서버 모드.** `TENANCY=single`, `AUTH.MODES=["session","resource_server"]`. 설치 앱은 키트 `core`·`audit`·`perm`·`auth`·`mcp` 다섯(`notify`·`jobs`·`sheets`·`ai` 없음). 기본 테넌트는 처음 쓸 때 키트가 만들고, 전역 역할(owner·admin·staff·viewer)은 `migrate` 끝(`post_migrate`)에 생긴다.
- **스코프는 `scope_map`으로 대응.** 토큰의 스코프는 `admin` 하나 그대로이고(sandcorp-auth 변경·클라이언트 재동의 없음) `scope_map {"admin": ["portfolio.*"]}`가 키트 실효 스코프로 바꾼다. 도구 스코프는 `portfolio.read`(읽기·가이드·`whoami`·`block_schema`)와 `portfolio.write`(쓰기). 원본 스코프는 `AccessToken.raw_scopes`에 남고 두 `whoami`가 그것(`['admin']`)과 `exp`를 낸다.
- **소유자 한 명.** `oauth/kit_owner.py`의 첫 연합 로그인 훅이 `sub == AUTH_OWNER_SUB`이고 발급자가 sandcorp-auth일 때만 기존 `User`(username=sub)를 돌려주고 owner 멤버십(ACTIVE)·`owner` 역할을 `get_or_create`로 만든다(키트 `assign_role`은 `MEMBER_MANAGE` 주체가 필요하고 자기 자신 배정을 막아 쓸 수 없다). 이주는 마이그레이션이 아니라 이 훅이 한다. `oauth/kit_checks.py`는 `acct` 클레임 있음·`amr`에 `fed`·`sub != AUTH_OWNER_SUB`(비면 전부)를 거절한다.
- **로그인은 그대로.** admin 로그인(authkit 코드 흐름, `oauth/admin_login.py`)과 `protected_resource_metadata`는 두고, `oauth/auth.py`에는 로그인 어댑터(`login_config`·`jwks_cache`·`clock`·`token_transport`)와 메타데이터 뷰만 남는다. authkit 의존성은 로그인과 admin API의 401/403 응답(`core/api.py`의 `install_bearer_errors`, `oauth/kit_bearer.py`의 거절)에 쓴다. 로그인 직후 `ensure_owner_membership`을 부른다.
- **1차는 동작 불변.** 도구 이름·입력 모델·설명·지침 파일은 그대로이고 핸들러 서명만 `(ctx: ToolContext, args)`로 바뀐다. 파괴 도구는 `destructive=True`로 표시만 하고 `confirm`·`approval`은 두지 않는다. 접근 코드 인자는 `SecretStr`(감사 `meta.args`에 평문이 남지 않게).
- **`/api/health`는 유지**하고 키트 `/healthz`는 부가로 건다.
- **옛 코드는 지웠다(issue 89).** `mcpserver/compat.py`·`views.py`·`protocol.py`, `oauth/auth.py`의 `bearer_config`·`require_admin`. 시험이 import 실패와 이름 없음으로 고정한다(`tests/test_resource_auth.py`).

### 키트 기본과 다르게 한 곳

sandcorp-auth의 실제 토큰·운영 사정에 맞춘 값이다. 모두 `config/settings.py`의 `SANDCORP_KIT`에 있다.

1. 신뢰 발급자 `typ: "jwt"` — sandcorp-auth는 액세스 토큰 헤더를 `typ: JWT`로 낸다. 키트 기본 `at+jwt`면 모든 토큰이 거절된다(키트가 소문자로 비교).
2. 신뢰 발급자 `algorithms: ["EdDSA"]` — sandcorp-auth는 EdDSA만 서명하고 옛 검증도 그것만 받았다. 키트 기본은 RS256도 받는다.
3. `AUTH.PROTECTED_PATHS = ["/mcp", "/api/admin"]` — 그 밖 경로의 `Authorization` 머리는 읽지 않는다(공개 페이지가 400/401을 내지 않게, 지금 동작 그대로).
4. `/healthz`만 건다 — `/readyz`는 키트 워커 박동을 보는데 이 앱 워커는 쓰지 않아 운영에서 늘 503이다.
5. `EMAIL_BACKEND = GuardedBackend` — 키트 검사 `kit_core.E141` 때문이다. 이 사이트는 메일을 보내지 않는다(실제 백엔드는 `SANDCORP_KIT["EMAIL_BACKEND"]`).
6. `AUTH.SCOPES = ["portfolio.*"]` — `manage.py kit_mcp_tools --check`가 도구 스코프와 대조한다. 인가 서버 모드가 아니다.

### 응답 차이(수용, 시험이 고정)

- S9: `/mcp`의 401 `WWW-Authenticate`가 가리키는 메타데이터 주소는 `/.well-known/oauth-protected-resource/mcp`(같은 문서를 앱이 두 주소로 낸다). admin API의 401·403 머리는 그대로.
- S12: `AUTH_OWNER_SUB` 빈 값이면 `/mcp`·admin API 모두 503 대신 401. 로그인 콜백은 그대로 503.
- S16: 잘못된 인자는 `isError` 결과 대신 JSON-RPC `-32602 invalid_args`(`data.fields`). 호환 변환 층은 두지 않는다.
- S19: 배치는 `MCP-Protocol-Version`이 없거나 2025-03-26일 때만 처리하고 2025-06-18·2025-11-25는 400.
- 스코프가 `login`뿐인 토큰: `initialize`·`ping`·`tools/list`는 통과(빈 목록), `tools/call`은 403 `insufficient_scope`. 브라우저 `Origin`은 claude.ai만. 소셜 로그인 세션 토큰(`amr`에 `fed`)은 거절된다.
- 요청 본문 상한 1 MiB(전 Django 기본 2.5 MiB), 응답마다 `X-Request-ID`.

## 결과

- 이 저장소의 인증 코드는 로그인 어댑터 한 파일과 키트 연결 세 파일(`oauth/kit_bearer.py`·`kit_owner.py`·`kit_checks.py`), MCP 도구 모듈이다.
- 키트 표(`kit_*`)는 새 표 추가뿐이다(`tests/test_kit_boot.py::test_migrations_only_add_tables`). `kit_auth.0006`은 MySQL에서 `ALTER TABLE … MODIFY`(ALGORITHM=COPY) 네 문장이라 처음 만들 때 그 표 쓰기가 잠깐 막힌다.
- 되돌림: 옛 bearer 코드가 없으므로 사슬 2(#89) 병합 이후에는 직전 SHA로 Jenkins `ROLLBACK_SHA`만 가능하다.
- 남은 일(범위 밖): 접근 코드 암호 상자의 키트 이전(옛 암호문을 여는 호환 상자를 먼저 둔다), 키트 storage 이전은 서명 URL·범위 읽기를 지원할 때만.
