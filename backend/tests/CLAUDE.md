# tests — 백엔드 시험

- 시험: `tests/site_auth.py`의 `KitSiteAuth`(키트 `FakeIssuer`)와 픽스처 `kit_auth`(키트 JWKS·시계), `auth_server`(authkit 가짜와 같은 키·시계; DB 사용). 키트 보안 기록은 별도 연결로 커밋돼 롤백되지 않으므로 conftest 자동 픽스처가 시험 앞에 지운다. 시험은 외부 네트워크에 닿지 않는다(`use_network`).

## 다른 곳에 적힌 설명

- 시험 명령·시간 한도: 루트 `CLAUDE.md` 「명령」.
- CI의 시험 DB·캐시·마감: `docs/ops/ci.md`.
