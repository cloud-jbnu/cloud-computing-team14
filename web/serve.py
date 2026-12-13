"""웹을 로컬에서 띄우는 개발용 서버.

  python web/serve.py      → http://localhost:8765

`python -m http.server`와 같지만, 응답마다 "Cache-Control: no-store"를 붙여 브라우저가 예전 파일을
캐시에서 꺼내 쓰지 않게 합니다. 그냥 띄우면 index.html이 캐시돼 새로 고친 화면 대신 예전 화면이 보일 수 있습니다.
디스코드 로그인 후 돌아오는 주소가 http://localhost:8765/로 등록돼 있어 포트는 8765를 씁니다.
"""
import functools
import http.server
import os

PORT = 8765
ROOT = os.path.dirname(os.path.abspath(__file__))


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    handler = functools.partial(NoCacheHandler, directory=ROOT)
    with http.server.ThreadingHTTPServer(("", PORT), handler) as server:
        print(f"http://localhost:{PORT} 에서 웹을 띄웠어요. 끄려면 Ctrl+C")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
