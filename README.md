# 오늘의 특가 (hot-deals)

뽐뿌 국내·해외 핫딜 RSS를 5분마다 모아 보여 주는 실시간 특가 모음 사이트입니다.
정적 페이지(`public/index.html`) + Python 서버리스 API(`api/index.py`) 구성으로,
Vercel에 그대로 올리면 바로 배포됩니다.

## 구성

| 경로 | 설명 |
| --- | --- |
| `public/index.html` | 화면. 검색·국내/해외 탭·쇼핑몰 필터·찜한 특가(localStorage) |
| `api/index.py` | Flask API. `/api/deals`, `/api/load` 제공. RSS 수집 결과를 `/tmp` SQLite에 5분 캐시 |
| `vercel.json` | `/api/*` 요청을 `api/index.py` 함수로 rewrite, 정적 출력 디렉터리 `public` |
| `requirements.txt` | `flask`, `requests` |

## API

- `GET /api/deals` — 특가 목록 (5분 캐시)
- `GET /api/deals?refresh=1` — 캐시를 무시하고 새로 수집
- `GET /api/load` — 초기 로드용 특가 목록

응답 형식:

```json
{ "deals": [ { "id": "...", "kind": "domestic", "store": "쿠팡", "title": "...", "price": "12,900원", "shipping": "무료배송", "link": "https://...", "ts": 1765000000, "time": "12.06 17:40" } ] }
```

## Vercel 배포

1. [vercel.com/new](https://vercel.com/new) 에서 이 저장소를 Import 합니다.
2. Framework Preset 은 **Other**, Build Command 는 비워 두고, Output Directory 는 `public` 로 지정합니다
   (저장소의 `vercel.json` 에 이미 `outputDirectory` 가 들어 있어 그대로 두어도 됩니다).
3. Settings → Functions 에서 리전을 `icn1`(서울) 등 가까운 곳으로 바꾸면 첫 응답이 빨라집니다.
4. Deploy 를 누르고 `https://<프로젝트>.vercel.app` 에 접속합니다.

CLI로 배포하려면:

```bash
npm i -g vercel
vercel --prod
```

## 로컬 실행

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
DATA_DIR=./data flask --app api/index.py run --port 5000
# 화면 + API 같이 보기: http://localhost:5000/ (public/index.html 을 함께 서빙하지는 않으므로
# 정적 화면은 `python -m http.server 8000 -d public` 로 따로 띄워 확인)
```

## 참고

- Vercel 함수 파일시스템은 읽기 전용이라 캐시 DB는 `DATA_DIR`(기본 `/tmp`)에 저장됩니다.
  서버리스 특성상 인스턴스가 바뀌면 캐시가 초기화되며, 그때는 RSS를 다시 수집합니다.
- 수집 대상은 뽐뿌 RSS(`ppomppu`, `ppomppu4`)입니다. 해당 사이트 정책이 바뀌면 파서를 손봐야 할 수 있습니다.
- 페이지 하단의 제휴 마케팅 안내 문구는 공정위 고지에 맞춰 유지해 주세요.
