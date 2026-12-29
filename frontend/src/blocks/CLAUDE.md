# blocks — 블록 렌더러

- Flow 체험 임베드(#121): 블록 `embed`(`src`는 `https://flow.sandcorp.co.kr…`만, `title`·`intro`·`open_label`)가 문서 어디서나 쓸 수 있는 iframe을 그린다(React `blocks/Embed.tsx` + 서버 HTML 두 벌, 인쇄는 링크만). hello→height postMessage는 origin·source 둘 다 검사하고, 다크면 `theme=dark`. portfolio에는 CSP가 없어 지금은 막히지 않지만 **CSP를 걸 때는 `frame-src https://flow.sandcorp.co.kr`가 필요하다**.

## 다른 곳에 적힌 설명

- 구조·새 블록 추가·스타일: `frontend/src/blocks/README.md`.
- 공개 화면 스타일 전반: `frontend/src/CLAUDE.md`.
