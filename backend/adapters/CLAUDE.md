# adapters — 외부 연동

- 방문 메트릭(#81): sandcorp-metrics가 네 사이트 방문을 센다. 공개 셸 중 홈·`/work/…`·`/blog…`만 `METRICS_SNIPPET_URL`의 스니펫(`data-site=METRICS_SITE_KEY`, 기본 `sandcorp`)을 head에 넣고(`render_shell(count_visit=True)`), 인쇄(`/print/…`)·미리보기(`/preview/…`)·제안서(`/p/…`)·admin에는 넣지 않는다(PDF 렌더러 조회가 방문으로 잡힌다). 홈 머리띠(「● 누적 방문 N명」, 전체 누적 하나)와 포트폴리오 행(오른쪽 열 「누적 N」, 0이면 생략)의 숫자는 `adapters/metrics.py`가 `METRICS_API_URL`(기본 `https://metrics.sandcorp.co.kr/api/stats`, 빈 값이면 끔)을 3초 제한·60초 캐시로 읽고, 실패하면 마지막 성공 값(24시간)이나 숫자 없이 그린다. 행의 숫자는 `PortfolioItem.metrics_site_key`(admin·MCP `update_portfolio`; codemit·daypage·foresight·sandcorp)로 짝짓는다. 시험은 `FakeMetrics`(autouse).
- Foresight(#74): `adapters/foresight.py::fetch_recent(limit=5)`가 `.env`의 `FORESIGHT_API_URL`(기본 `https://news.sandcorp.co.kr/api/public/articles`, 빈 값이면 끔)에 `?limit=N&commentary=true`(공개 AI 분석이 달린 기사만, AI-Trend-News #82; 옛 뉴스 사이트는 무시)로 3초 제한 요청해 `django_cache`(키 `foresight:recent:commentary:N`·`foresight:last-good:commentary:N`)에 10분 둔다. 실패하면 마지막 성공 값(24시간)이나 빈 목록. 시험은 autouse `FakeForesight`만 쓴다 — 실제 뉴스 사이트를 부르지 않는다.

## 다른 곳에 적힌 설명

- 인터페이스·가짜 구현 표: `backend/adapters/README.md`.
- YouTube 채널 피드·oEmbed: `backend/services/CLAUDE.md` 「짧은 영상」.
- 웹훅·외부 연동 값을 읽거나 설정을 더하면: `backend/services/CLAUDE.md` 「운영 설정」.
- 사이트가 처리하는 것(폼·쿠키·외부 전송·위탁)을 바꾸면: `backend/services/CLAUDE.md` 「개인정보처리방침」.
