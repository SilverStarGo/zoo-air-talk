"""Vercel 서버 함수: GET /api/state → 동물 3마리와 단톡방 JSON.

Vercel은 api/ 폴더의 .py 파일마다 함수를 하나 만들고, BaseHTTPRequestHandler를 이어받은 `handler` 클래스를 부릅니다.
DB는 환경변수 SUPABASE_READ_URL(읽기 전용 계정)로 읽기만 합니다. 내용은 src/web_api.py가 만듭니다.
"""
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.web_api import open_reader, state_response  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, headers, body = state_response(open_reader)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
