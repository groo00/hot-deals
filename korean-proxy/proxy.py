#!/usr/bin/env python3
"""한국 리전 경유 수집 프록시 (표준 라이브러리만 사용).

용도
    11번가·G마켓·옥션은 해외/클라우드 IP 의 접속을 막습니다.
    한국에 있는 이 작은 서버가 대신 페이지를 받아다 주고,
    Vercel 함수는 이 서버를 거쳐 특가를 수집합니다.

동작
    GET /fetch?url=<URL 인코딩된 원본 주소>   → 원본 응답 본문 그대로 반환
    GET /health                              → {"ok": true}

보안
    PROXY_TOKEN 환경변수를 지정하면 X-Proxy-Token 헤더가 일치할 때만 응답합니다.
    (Vercel 쪽에도 같은 값을 KR_PROXY_TOKEN 으로 넣으세요.)

실행
    PROXY_TOKEN=원하는비밀값 python3 proxy.py          # 기본 8080 포트, 전체 인터페이스
    PORT=9000 PROXY_TOKEN=... python3 proxy.py

허용 대상
    기본값은 아래 ALLOW_HOSTS 의 쇼핑몰 도메인만 통과시킵니다(오픈 프록시 방지).
"""

import json
import os
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
TOKEN = os.environ.get("PROXY_TOKEN", "").strip()

ALLOW_HOSTS = (
    "11st.co.kr",
    "gmarket.co.kr",
    "auction.co.kr",
    "kurly.com",
    "lotteon.com",
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 13; SM-S918N) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)


def _allowed(host):
    host = (host or "").lower()
    return any(host == h or host.endswith("." + h) for h in ALLOW_HOSTS)


class Handler(BaseHTTPRequestHandler):
    server_version = "KRProxy/1.0"

    def log_message(self, fmt, *args):  # 조용히
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/health":
            return self._send(200, json.dumps({"ok": True}).encode(), "application/json")

        if parsed.path.rstrip("/") not in ("/fetch", ""):
            return self._send(404, b"not found")

        if TOKEN and self.headers.get("X-Proxy-Token") != TOKEN:
            return self._send(403, b"forbidden")

        query = urllib.parse.parse_qs(parsed.query)
        target = (query.get("url") or [""])[0]
        if not target:
            return self._send(400, b"missing url")

        if not target.startswith(("http://", "https://")):
            return self._send(400, b"bad url")

        host = urllib.parse.urlparse(target).hostname or ""
        if not _allowed(host):
            return self._send(403, b"host not allowed")

        mobile = "Mobile" in (self.headers.get("X-Client-Kind") or "")
        req = urllib.request.Request(
            target,
            headers={
                "User-Agent": MOBILE_UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8",
                "Referer": "https://" + host + "/",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read()
                ctype = resp.headers.get("Content-Type", "text/html; charset=utf-8")
                return self._send(200, body, ctype)
        except urllib.error.HTTPError as exc:
            body = exc.read() or b""
            return self._send(exc.code, body, exc.headers.get("Content-Type", "text/plain"))
        except Exception as exc:  # noqa: BLE001
            return self._send(502, ("upstream error: %s" % type(exc).__name__).encode())


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"KR proxy listening on 0.0.0.0:{PORT} (token {'on' if TOKEN else 'off'})")
    server.serve_forever()
