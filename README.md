# 오늘의 특가 (hot-deals)

컬리 특가·11번가 쇼킹딜·컴퓨존 PC·IT 특가를 3분마다 다시 확인해서 **지금 살 수 있는 특가만** 모아 보여 주고,
쿠팡 추천 특가는 파트너스에서 직접 고른 상품 카드(제휴 단축 링크)로 함께 두는 사이트입니다.
정적 페이지(`public/index.html`) + Python 서버리스 API(`api/index.py`) 구성으로 Vercel에 바로 배포됩니다.

커뮤니티 핫딜 피드(뽐뿌 RSS)는 카드가 상품이 아닌 커뮤니티 글로 새는 문제 때문에 수집기와 화면에서 모두 걷어냈습니다. 2026-12-06.
퀘이사존 핫딜(`quasarzone.com/bbs/qb_saleinfo`)도 시도했지만 Cloudflare가 해외·클라우드 IP를 보안 확인(403 challenge)으로 막아 Vercel에서는 수집되지 않습니다(2026-12-07 확인).
한국 IP 브라우저에서는 정상 열리므로, 한국 리전 프록시(`KR_PROXY_URL`)를 두면 살릴 수 있습니다.

## 지금 보여 주는 소스

| 소스 | 상태 | 비고 |
| --- | --- | --- |
| 컬리(마켓컬리) 특가 | ✅ 상시 수집 | 홈 `__NEXT_DATA__` 의 특가 섹션(MD특가·인기 컬렉션)에서 상품 직링크(`/goods/{no}`) |
| 11번가 쇼킹딜 | ✅ 상시 수집 | 2026-12-09 확인: 해외 IP 에서도 200 응답, 프록시 없이 수집 |
| 컴퓨존 PC·IT 특가(파격할인) | ✅ 상시 수집 | PC·IT 카테고리 7곳, 카테고리별 8개를 6시간 단위로 돌려 뽑음 |
| 쿠팡 파트너스 추천 특가 | ✅ 수동 큐레이션 15개 | 골드박스·상품검색에서 고른 상품의 제휴 단축 링크 + 상단 다이나믹 배너 |
| G마켓 슈퍼딜 | ⛔ 막힘 | 2026-12-10 서울 리전(`icn1`)에서도 Cloudflare 봇 확인(403 challenge) |
| 옥션 올킬 | ⛔ 막힘 | 〃 |
| 퀘이사존 핫딜 | ⛔ 막힘 | Cloudflare 해외 IP 차단(403) |
| 알구몬·다나와·SSG·롯데온·올리브영 | ⛔ 막힘 | 2026-12-09 해외 IP 에서 403/challenge (서버리스 수집 불가) |

G마켓·옥션은 Cloudflare 봇 확인(`Cf-Mitigated: challenge`, 403)을 걸어 둡니다.
서버리스 리전을 서울(`icn1`)로 고정해도 같았습니다 — 진단으로 함수의 송신 IP 가
인천 AWS(16.184.44.137, KR)임을 확인했는데도 두 몰 모두 403 challenge 였습니다
(2026-12-10 확인. 11번가는 같은 설정으로 복구).
즉 국가가 아니라 클라우드 IP 자체를 막는 것이라, 한국 클라우드 서버를 프록시로 두어도
Cloudflare 의 브라우저 확인을 통과해야 수집됩니다. 두 몰은 `KR_PROXY_URL` 설정 시에만 응답에 포함됩니다.

수집기는 현재 마크업에 맞춰 둠: G마켓 슈퍼딜(`a[data-montelena-goodscode]`)은 2026-12-10 확인 결과 그대로 동작하고,
옥션 올킬은 상품 링크가 `itempage3.auction.co.kr/DetailView.aspx?itemno=F697747839`(영문+숫자) 로 바뀌어
파서를 그에 맞게 고쳤습니다(`p.text__title`, `text__discount-rate`). 접근이 열리면 바로 수집됩니다.
→ [`korean-proxy/README.md`](korean-proxy/README.md)

## 컬리 수집 방식 (2026-12-09 변경)

예전에는 홈에서 특가 섹션 URL만 뽑아 `api.kurly.com/main/v3/sites/market/sections/{id}/special-deal` 을 호출했는데,
2026-12-09 확인 결과 이 엔드포인트가 모든 섹션에 빈 응답(204)만 주어 **컬리가 0건**으로 보였습니다.
지금은 홈 HTML 의 `__NEXT_DATA__` → `props.pageProps.dehydratedState.queries` 에 미리 실려 오는
`md_special_price`·`random_collection` 섹션 상품을 그대로 읽습니다(네트워크 호출 없음, 할인율 높은 순 30개).
구조가 바뀌어 아무것도 못 건지면 예전 섹션 API 방식으로 자동 폴백합니다.

## PC·IT 특가 (컴퓨존)

컴퓨존 파격할인 목록에서 PC·IT 카테고리 7곳만 골라 담습니다.
카테고리마다 **할인율 상위 3개는 고정**하고, 나머지 5개는 전체 풀에서 6시간 단위로 바뀌는 시드로 뽑습니다.
그래서 같은 카테고리라도 하루 네 번은 조합이 달라지고, 목록이 늘 같은 상품으로 고정되지 않습니다.
카드는 상품 상세로 바로 걸리고, `끝나기까지 남은 시간`(예: `10일 22시간`)은 종료 시각으로 바꿔 다른 몰과 같은 자동 내림 규칙을 탑니다.

## 자동 내림 규칙

매 갱신(3분)마다 직전 스냅샷과 비교해 아래 항목을 목록에서 제거합니다.

- 목록에서 사라진 상품(행사 종료·품절·판매 중지)
- **가격이 올라간 상품**
- 종료 시각이 지난 딜(`endsAt`)

새로 올라온 상품에는 `NEW`, 가격이 내려간 상품에는 `가격 내림` 배지가 붙습니다.
쿠팡 수동 카드(`COUPANG_CURATED`)는 파트너스에서 확인한 고정 목록이라 이 비교에서 제외됩니다.

## 쿠팡 특가 카드 갱신 절차 (매일)

쿠팡 Open API는 누적 판매 15만 원을 채워야 나오므로, 그 전까지는 파트너스 사이트에서 손으로 고릅니다.
`api/index.py` 의 `COUPANG_CURATED` 목록과 `COUPANG_CURATED_TS` 만 갈아 끼우면 됩니다.

1. 브라우저로 `https://partners.coupang.com/#affiliate/ws/link` 접속(로그인 세션이 남아 있으면 그대로).
2. **골드박스**(`#affiliate/ws/best/goldbox` 또는 상품 링크 화면의 골드박스 줄)와 상품 검색에서 오늘 특가 12~15건을 고른다.
   카테고리는 PC·IT / 생활·가전 / 식품·생필품을 섞는다.
3. 상품 카드를 눌러 **링크 생성** → 뜨는 `단축 URL`(`https://link.coupang.com/a/...`)을 복사한다.
4. 링크 생성 페이지 주소에 상품 정보가 다 들어 있으므로, 그 값으로 `COUPANG_CURATED` 항목을 채운다.

   ```
   #affiliate/ws/linkgeneration/PRODUCT/{productId}/{itemId}?product[type]=PRODUCT&product[itemId]=...
   &product[productId]=...&product[vendorItemId]=...&product[image]=...&product[title]=...
   &product[discountRate]=29&product[originPrice]=439000&product[salesPrice]=309000
   ```

   → `id`=productId, `title`, `price`=salesPrice, `list_price`=originPrice, `discount`=discountRate,
   `image`(212x212 → 492x492 로 바꿔 큰 이미지 사용), `link`=단축 URL.
5. 위 값을 JSON 배열로 저장하고 스크립트로 목록을 갈아 끼운다.

   ```bash
   python3 scripts/update_coupang.py items.json --ts 2026-12-10T07:00:00+09:00
   python3 test_parsers.py && git commit -am "chore: 쿠팡 특가 카드 갱신" && git push origin main
   ```

   형식은 `scripts/update_coupang.py` 첫머리 주석에 있다. 확인 시각(`COUPANG_CURATED_TS`)도 같이 바뀌고,
   링크가 `https://link.coupang.com/a/` 로 시작하지 않으면 저장 전에 멈춘다.

카드 가격은 파트너스가 표시하는 판매가 기준입니다. 쿠팡 상품페이지의 쿠폰 적용가와 다를 수 있어
화면에도 "쿠팡 파트너스 링크 · 가격은 쿠팡에서 확인" 문구를 함께 노출합니다.

## 구성

| 경로 | 설명 |
| --- | --- |
| `public/index.html` | 화면. 스토어형 레이아웃(2026-12-13 개편) — 상단 스토어 헤더·검색·몰/카테고리 칩·오늘의 추천·지금 인기 특가 가로줄·상품 2열(PC 4열) 그리드, 찜(localStorage), 상품 링크 복사, 3분 자동 갱신 |
| `api/index.py` | Flask API. 몰 레지스트리 + 수집기 + 스냅샷 비교. `/tmp` SQLite에 3분 캐시. 매거진 HTML 라우트 포함 |
| `magazine/` | 매거진(특가 가이드) 데이터 로더(`posts.py`)와 서버사이드 HTML 렌더러(`render.py`) |
| `content/posts/*.json` | 매거진 글. 한 파일에 한 편 |
| `scripts/make_post.py` | 매거진 글 초안 자동 생성기(실시간 특가 → JSON + 메인 페이지 최신 글 갱신) |
| `korean-proxy/` | (선택) 한국 리전 경유 수집 프록시 + 배포 안내 |
| `test_parsers.py` | 몰별 파서·스냅샷 규칙·매거진 글 데이터 테스트 |
| `test_routes.py` | 라우트 응답 테스트(특가 API + 매거진/사이트맵/robots) |

## 매거진(특가 가이드) — 검색 유입용 블로그

네이버 블로그 로그인이 막혀 수동 복붙 대신, 이 사이트 안에서 매일 특가 정리 글을 발행합니다.
글은 Flask가 **서버에서 완성된 HTML** 로 렌더링하므로 구글·네이버 웹문서가 제목·요약·본문·상품 링크를 그대로 읽습니다.

| 주소 | 내용 |
| --- | --- |
| `/blog` | 글 목록 + 카테고리 필터(전체·식품·장보기 / 생활·가전 / PC·IT). `?cat=food\|life\|pc` |
| `/blog/<slug>` | 개별 글 — `<title>`·`meta description`·OG·JSON-LD(Article·ItemList·Breadcrumb), 상품 카드(사진·정상가→특가·할인율·링크), 실용 팁, 스토어 이동 버튼, 하단 대가성 문구 |
| `/sitemap.xml` | 메인 + 목록 + 모든 글 URL(`lastmod`) |
| `/robots.txt` | 전체 허용, `/api/` 제외, 사이트맵 지정 |

`vercel.json` 이 `/blog`, `/blog/(.*)`, `/sitemap.xml`, `/robots.txt` 를 `api/index.py` 로 rewrite 합니다(URL은 그대로 노출).
메인 스토어 상단 `특가 가이드` 버튼과 `📰 특가 가이드` 섹션(`<!-- MAGAZINE:START -->` 블록)이 매거진으로 연결됩니다.

### 글 추가·발행

1. `content/posts/<slug>.json` 을 하나 더 쓴다(형식은 `magazine/posts.py` 상단 docstring).
   초안이 필요하면 `python scripts/make_post.py --category pc --limit 8` — 실시간 특가에서 골라 JSON 을 쓰고 메인 페이지 최신 글 목록도 갱신합니다.
2. `python test_routes.py` · `python test_parsers.py` 로 확인.
3. `git add -A && git commit -m "magazine: …" && git push` → Vercel 자동 배포로 바로 노출.

카테고리별 팁·문구를 다듬고 상품 `note` 를 채우면 검색 유입에 유리합니다. 가격은 글을 쓴 시점 기준임을 본문과 하단에 함께 적습니다.

## API

- `GET /api/deals` — 특가 목록 (3분 캐시)
- `GET /api/deals?refresh=1` — 캐시를 무시하고 새로 수집
- `GET /api/malls` — 몰별 수집 상태(`ok`/`empty`/`blocked`/`error`), 마지막 확인 시각

응답 예시:

```json
{
  "deals": [
    {
      "id": "kurly_5061259", "mall": "kurly", "mallName": "컬리", "source": "mall",
      "title": "고랭지 햇사과 1.3kg (4~6입)", "price": 9900, "listPrice": 14900,
      "discount": 33, "image": "https://product-image.kurly.com/...",
      "link": "https://www.kurly.com/goods/5061259",
      "badges": ["특가", "샛별배송"], "endsAt": 1796608800, "soldOut": false
    }
  ],
  "malls": [{ "id": "kurly", "name": "컬리", "status": "ok", "count": 30, "checkedAt": 1796556553 }],
  "updatedAt": 1796556553, "ttlSec": 180, "krProxy": false
}
```

## 화면 구성 (2026-12-13 스토어형 개편)

카톡 프로필·방 링크로 바로 열어 쓰는 모바일 중심 스토어 형태입니다.
API 스키마(`deals`/`malls`/`updatedAt`)는 그대로 쓰므로 서버·수집기 변경 없이 화면만 바뀝니다.

1. 맨 위 **쿠팡 파트너스 대가성 고지** → 스토어 헤더(로고·이름·소개·`스토어 링크 복사`·`새로고침`)
2. **검색**: 상품명·몰명·카테고리·배지 문구를 한 번에 찾습니다.
3. **필터**: 몰 칩(전체·쿠팡·컬리·11번가·컴퓨존… 응답의 `malls` 로 자동 생성) + 카테고리 칩(제목 키워드로 화면에서 추정, 3건 이상인 것만) + `찜`. 스크롤하면 상단에 고정됩니다.
4. **오늘의 추천 특가**: 쿠팡 파트너스 카드 중 할인율이 가장 높은 1건(없으면 전체 1위). `AD` 표기 + `nofollow sponsored`.
5. **지금 인기 특가**: 몰이 쏠리지 않게 라운드로빈으로 8건을 가로 스크롤로.
6. **쿠팡 파트너스 배너**(`1063114`, 680x140)와 골드박스 링크(`/a/jgbjIbrd9M`) — 승인 심사 요소라 그대로 유지. 좁은 화면에서는 가로 스크롤.
7. **상품 그리드**: 모바일 2열 / 640px 3열 / 940px 4열. 할인율 배지, 몰·배지, 가격·정가, 확인 시각, 찜, 상품 링크 복사, 보러가기. 30개씩 `더 보기`.
8. 맨 아래 **공정위 대가성 문구**.

`discount` 가 `null` 인 항목(11번가 일부)은 정가·판매가로 할인율을 계산하고, 그것도 없으면 배지를 `특가` 로 표시해 카드가 깨지지 않습니다.
검색·필터·찜을 쓰는 동안에는 추천/인기 섹션을 접고 결과 목록을 바로 보여 줍니다.

## 배포

저장소를 Vercel에 연결하면 `main` 푸시마다 자동 배포됩니다.
`vercel.json` 이 `/api/*` → `api/index.py` rewrite, 매거진 경로(`/blog`, `/sitemap.xml`, `/robots.txt`) rewrite, `outputDirectory: public` 을 지정합니다.

선택 환경변수:

| 이름 | 설명 |
| --- | --- |
| `KR_PROXY_URL` | 한국 리전 프록시 주소(`.../fetch`). 리전 차단으로 막힐 때 G마켓·옥션·11번가 경유용 |
| `KR_PROXY_TOKEN` | 프록시 공유 비밀값 |
| `DATA_DIR` | 캐시 DB 위치(기본 `/tmp`) |
