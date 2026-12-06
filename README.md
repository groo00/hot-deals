# 오늘의 특가 (hot-deals)

컬리 공식 특가 페이지와 컴퓨존 PC·IT 특가(파격할인)를 3분마다 다시 확인해서 **지금 살 수 있는 특가만** 모아 보여 주고,
쿠팡 추천 특가는 파트너스 다이나믹 배너와 골드박스 링크로 함께 두는 사이트입니다.
정적 페이지(`public/index.html`) + Python 서버리스 API(`api/index.py`) 구성으로 Vercel에 바로 배포됩니다.

커뮤니티 핫딜 피드(뽐뿌 RSS)는 카드가 상품이 아닌 커뮤니티 글로 새는 문제 때문에 수집기와 화면에서 모두 걷어냈습니다. 2026-12-06.
퀘이사존 핫딜(`quasarzone.com/bbs/qb_saleinfo`)도 시도했지만 Cloudflare가 해외·클라우드 IP를 보안 확인(403 challenge)으로 막아 Vercel에서는 수집되지 않습니다(2026-12-07 확인).
한국 IP 브라우저에서는 정상 열리므로, 한국 리전 프록시(`KR_PROXY_URL`)를 두면 살릴 수 있습니다.

## 지금 보여 주는 소스

| 소스 | 상태 | 비고 |
| --- | --- | --- |
| 컬리(마켓컬리) 특가·타임딜·마감세일 | ✅ 상시 수집 | 공식 페이지의 비공개 JSON API 사용, 상품 직렁크(`/goods/{no}`) |
| 컴퓨존 PC·IT 특가(파격할인) | ✅ 상시 수집 | PC·IT 카테고리 7곳(데스크탑·노트북·모니터·키보드/저장장치·프린터·네트워크·모바일) 상품 직렁크 |
| 쿠팡 파트너스 추천 특가 | ✅ 상단 배너 | 다이나믹 캐러샐 `1063114` + 골드박스 링크, 대가성 문구 포함 |
| 11번가 쇼킹딜 | ⚠️ 선택 | `KR_PROXY_URL` 설정 시에만 수집·노출 |
| G마켓 슈퍼딜 | ⚠️ 선택 | 〃 |
| 옥션 올킬 | ⚠️ 선택 | 〃 |
| 퀘이사존 핫딜 | ⛔ 막힘 | Cloudflare 해외 IP 차단(403). 한국 리전 프록시가 있어야 수집 가능 |

11번가·G마켓·옥션은 해외/클라우드 IP의 접속을 차단합니다(각각 520/403/403).
한국 리전 프록시를 두면 위 3개 몰이 자동으로 켜지고, 없으면 응답에서도 백집니다.
→ [`korean-proxy/README.md`](korean-proxy/README.md)

## PC·IT 특가

컴퓨존 파격할인 목록에서 PC·IT 카테고리 7곳만 골라 담습니다.
카테고리마다 할인율 높은 순으로 최대 8개만 넣어, 모니터받침대처럼 같은 계열 상품이 목록을 덮지 않게 했습니다.
카드는 상품 상세로 바로 걸리고, `끝나기까지 남은 시간`(예: `10일 22시간`)은 종료 시각으로 바꿔 다른 몰과 같은 자동 내림 규칙을 탑니다.

## 자동 내림 규칙

매 갱신(3분)마다 직전 스냅샷과 비교해 아래 항목을 목록에서 제거합니다.

- 목록에서 사라진 상품(행사 종료·품절·판매 중지)
- **가격이 올라간 상품**
- 종료 시각이 지난 딜(`endsAt`)

새로 올라온 상품에는 `NEW`, 가격이 내려간 상품에는 `가격 내림` 배지가 붙습니다.

## 구성

| 경로 | 설명 |
| --- | --- |
| `public/index.html` | 화면. 전체/컬리 특가/PC·IT 특가/찜한 특가 탭, 몰 필터(둘 이상일 때만), 검색, 찜(localStorage), 쿠팡 파트너스 배너, 3분 자동 갱신 |
| `api/index.py` | Flask API. 몰 레지스트리 + 수집기 + 스냅샷 비교. `/tmp` SQLite에 3분 캐시 |
| `korean-proxy/` | (선택) 한국 리전 경유 수집 프록시 + 배포 안내 |
| `test_parsers.py` | 몰별 파서 및 스냅샷 규칙 테스트 |
| `test_routes.py` | 라우트 응답 테스트 |

## API

- `GET /api/deals` — 특가 목록 (3분 캐시)
- `GET /api/deals?refresh=1` — 캐시를 무시하고 새로 수집
- `GET /api/malls` — 몰별 수집 상태(`ok`/`empty`/`blocked`/`error`), 마지막 확인 시각. KR 프록시 없는 배포에서는 `kurly`·`compuzone` 이 나옵니다.

응답 예시:

```json
{
  "deals": [
    {
      "id": "kurly_5061259", "mall": "kurly", "mallName": "컬리", "source": "mall",
      "title": "고랭지 햇사과 1.3kg (4~6입)", "price": 9900, "listPrice": 14900,
      "discount": 33, "image": "https://product-image.kurly.com/...",
      "link": "https://www.kurly.com/goods/5061259",
      "badges": ["타임딜", "샛별배송"], "endsAt": 1796608800, "soldOut": false
    }
  ],
  "malls": [{ "id": "kurly", "name": "컬리", "status": "ok", "count": 22, "checkedAt": 1796556553 }],
  "updatedAt": 1796556553, "ttlSec": 180, "krProxy": false
}
```

## 배포

저장소를 Vercel에 연결하면 `main` 푸시마다 자동 배포됩니다.
`vercel.json` 이 `/api/*` → `api/index.py` rewrite 와 `outputDirectory: public` 을 지정합니다.

선택 환경변수:

| 이름 | 설명 |
| --- | --- |
| `KR_PROXY_URL` | 한국 리전 프록시 주소(`.../fetch`). 설정하면 11번가·G마켓·옥션 수집 시작 |
| `KR_PROXY_TOKEN` | 프록시 공유 비밀값 |
| `DATA_DIR` | 캐시 DB 위치(기본 `/tmp`) |
