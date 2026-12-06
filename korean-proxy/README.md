# 한국 경유 수집 프록시

11번가 · G마켓 · 옥션은 **해외/클라우드 IP에서 상품 페이지를 차단**합니다.
(2026-12 기준 확인: 11번가 520/타임아웃, G마켓 403, 옥션 403 — 무료 프록시도 522로 거부)

그래서 이 세 몰은 **한국에 있는 작은 서버**가 대신 페이지를 받아다 주고,
Vercel 함수가 그 서버를 거쳐 특가를 수집합니다. 컬리는 이 서버 없이도 수집됩니다.

## 1. 서버 준비 (한국 리즌, 무료에 가까운 방법)

가장 저렴하고 확실한 순서입니다.

| 방법 | 비용 | 비고 |
| --- | --- | --- |
| **Oracle Cloud Always Free** (ap-seoul-1) | 0원 | ARM Ampere 1~4 OCPU / 24GB 메모리 평생 무료. 계정·카드 인증 필요 |
| AWS Lightsail 서울 | 월 $3.5~ | 세팅이 가장 간단 |
| AWS EC2 ap-northeast-2 t4g.nano | 월 ~$4 | |

> 무료 체험판이 아니라 **Always Free** 를 선택해야 과금이 없습니다.

## 2. 서버에 프록시 올리기

서버에 SSH 로 접속한 뒤:

```bash
sudo apt update && sudo apt install -y python3
mkdir -p ~/krproxy && cd ~/krproxy
# proxy.py 를 이 폴더에 복사 (scp 또는 nano 로 붙여넣기)

PROXY_TOKEN='여기에-임의의-긴-비밀값' nohup python3 proxy.py > proxy.log 2>&1 &
```

- 포트 기본값은 8080 (`PORT=9000` 으로 변경 가능)
- 방화벽/보안 그룹에서 **해당 포트를 허용**해야 합니다.
  (Oracle Cloud: VCN → Security List → Ingress 0.0.0.0/0, TCP 8080)
- 재부팅 후에도 살아 있게 하려면 systemd 등록:

```bash
sudo tee /etc/systemd/system/krproxy.service >/dev/null <<'EOF'
[Unit]
Description=KR deal proxy
After=network.target

[Service]
WorkingDirectory=/home/ubuntu/krproxy
Environment=PROXY_TOKEN=여기에-임의의-긴-비밀값
ExecStart=/usr/bin/python3 /home/ubuntu/krproxy/proxy.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl enable --now krproxy
```

동작 확인:

```bash
curl 'http://127.0.0.1:8080/health'
# {"ok": true}
```

## 3. Vercel 환경변수 연결

Vercel 프로젝트 → Settings → Environment Variables 에 추가한 뒤 **Redeploy** 합니다.

| 이름 | 값 | 예시 |
| --- | --- | --- |
| `KR_PROXY_URL` | 프록시 주소 (끝에 `/fetch` 까지) | `http://123.45.67.89:8080/fetch` |
| `KR_PROXY_TOKEN` | 2단계에서 정한 비밀값 (선택이지만 권장) | `a1b2c3...` |

설정 후 확인:

```bash
curl -s 'https://hot-deals-ten.vercel.app/api/malls' | python3 -m json.tool
```

각 몰 `status` 가 `ok` 이고 `count` 가 0보다 크면 연결 완료입니다.
`no_proxy` 는 아직 설정 전, `blocked` 는 프록시가 한국 IP가 아니거나 차단된 상태입니다.

## 4. 프록시가 하는 일

```
GET /fetch?url=https%3A%2F%2Fwww.gmarket.co.kr%2Fn%2Fsuperdeal
→ https://www.gmarket.co.kr/n/superdeal 응답 본문 그대로
```

- 허용 도메인: `11st.co.kr`, `gmarket.co.kr`, `auction.co.kr`, `kurly.com`, `lotteon.com`
  (그 외 도메인은 403 — 오픈 프록시로 악용되지 않게 하기 위함)
- `X-Proxy-Token` 헤더가 `PROXY_TOKEN` 과 다르면 403
- 응답은 캐시하지 않습니다 (TTL 은 Vercel 쪽 3분 캐시가 담당)
