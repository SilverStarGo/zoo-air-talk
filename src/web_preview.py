"""Vercel에 올리기 전에 내 PC에서 화면을 미리 봅니다.

    python -m src.web_preview            # http://127.0.0.1:8000
    python -m src.web_preview --port 8080

public/의 파일과 /api/state를 함께 돌려줍니다. /api/state는 Vercel과 같은 코드(src/web_api.py)를 쓰고,
DB는 open_store(cfg)로 고릅니다(DATABASE_URL이 있으면 PostgreSQL, 없으면 data/zoo.db). 127.0.0.1에서만 열립니다.
"""
from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from src.app import _config_path
from src.config import load_config
from src.store import open_store
from src.web_api import state_response

PUBLIC = Path(__file__).resolve().parent.parent / "public"


class PreviewHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?", 1)[0] == "/api/state":
            status, headers, body = state_response(lambda: open_store(load_config(_config_path())))
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Vercel 화면 미리 보기 (내 PC)")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(PreviewHandler, directory=str(PUBLIC)))
    print(f"미리 보기: http://127.0.0.1:{args.port}  (끝내려면 Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
