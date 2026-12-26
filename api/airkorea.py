"""Vercel 서버 함수: GET /api/airkorea → 에어코리아에 대신 물어보고 답을 그대로 돌려줍니다 (서울 icn1).

해외에 있는 GitHub 실행기에서 에어코리아 접속이 자주 끊겨, 수집(src/collector.py의 api_get)이 이 함수를 거칩니다.
- 인증키는 부르는 쪽이 헤더 X-Service-Key로 보냅니다. 여기에는 저장하지 않고 기록에도 남기지 않습니다.
- 정해 둔 기능 3개만 부르고, 인증키가 없으면 부르지 않습니다.
- 에어코리아에 접속하지 못하면 504와 헤더 X-Relay-Error(오류 종류)를 돌려줍니다.
"""
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl, urlsplit

import requests

BASE_URL = "https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/"
OPERATIONS = ("getMsrstnAcctoRltmMesureDnsty", "getCtprvnRltmMesureDnsty", "getMinuDustFrcstDspth")
TIMEOUT_SEC = 8  # 수집 쪽 제한(10초)보다 짧게


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = dict(parse_qsl(urlsplit(self.path).query))
        operation, key = params.pop("operation", ""), self.headers.get("X-Service-Key")
        if operation not in OPERATIONS:
            return self._send(404)
        if not key:
            return self._send(401)
        started = time.perf_counter()
        try:
            resp = requests.get(BASE_URL + operation, params={**params, "serviceKey": key}, timeout=TIMEOUT_SEC,
                                allow_redirects=False)
        except requests.RequestException as exc:  # 오류 글에는 인증키가 든 주소가 있어 종류만 보냄
            timed_out = isinstance(exc, requests.exceptions.Timeout)
            return self._send(504, {"X-Relay-Error": "timeout" if timed_out else "connection"})
        self._send(resp.status_code, {"X-Upstream-Ms": str(round((time.perf_counter() - started) * 1000))}, resp.content)

    def _send(self, status, headers=None, body=b"{}"):
        self.send_response(status)
        for k, v in {"Content-Type": "application/json; charset=utf-8", "X-Content-Type-Options": "nosniff",
                     "Cache-Control": "no-store", **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
