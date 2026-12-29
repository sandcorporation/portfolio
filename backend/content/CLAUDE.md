# content — 모델·admin

- `SiteProfile.ceo_intro`는 홈에 그리지 않는다(#92, 필드·admin·MCP만 유지; 셸 데이터에도 싣지 않음).
- 하단 사업자 정보(#104): `SiteProfile.business_name`(상호)·`representative`(대표)·`business_number`(사업자등록번호; 기본 `샌드코프(Sandcorp)`·`김한얼`·`752-26-01740`)와 기존 `address`를 홈·`/work/…`·`/blog…`의 셸 데이터 `business: {name, representative, number, address} | null`로 내려 `SiteFooter`가 「상호 · 대표 · 사업자등록번호 · 주소」 한 줄(모노·muted)로 그린다. 빈 항목은 빠지고 전부 비면 줄째 빠진다. admin·MCP `update_profile`/`get_profile`에서 바꾼다. 통신판매업 번호 자리는 없다(신고 뒤 별도 티켓). 홈 「연락처」 섹션(`#home-contact`)은 문의 섹션과 겹쳐 없앴다.
- 가용 상태(#88): `SiteProfile.availability`(60자, 비면 숨김)·`availability_updated_on`(DateField null; 가용 상태를 저장할 때 비어 있으면 오늘로 채움)를 admin·MCP `update_profile`/`get_profile`로 바꾼다. 모든 공개 페이지(홈·`/work/<slug>`·`/blog`·`/blog/<slug>`)의 셸 데이터 `availability: {text, updated: "YYYY.MM"} | null`이 머리띠에서 방문 지표 바로 뒤에 「● 문구 · 갱신 YYYY.MM」으로 보인다(768px 미만은 갱신 월을 생략하고, 가용 상태가 있으면 방문 지표를 숨긴다 — 390px에서 둘이 한 줄에 안 들어가 워드마크와 겹침을 측정으로 확인, #96). 홈 히어로 소개 문장(`HERO_LEAD`)과 GitHub 주소는 코드 상수.

## 다른 곳에 적힌 설명

- 모델의 도메인 규칙(블로그·팁·쇼츠·서비스 페이지·접근 코드·운영 설정): `backend/services/CLAUDE.md`.
