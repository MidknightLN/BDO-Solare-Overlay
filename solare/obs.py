"""OBS 直播用的瀏覽器來源：在本機開一個網頁，內容跟遊戲上的 overlay 一樣（懸浮面板＋血條旁資訊）。

overlay 視窗本身設成不出現在截圖／擷取裡，OBS 的「遊戲擷取」抓不到它；改由這個網頁提供：
  http://127.0.0.1:<port>/            透明的全畫面圖層（跟遊戲畫面同比例）
  http://127.0.0.1:<port>/state       目前狀態（JSON，網頁每 0.5 秒讀一次）
  http://127.0.0.1:<port>/canvas.png  血條旁資訊（跟遊戲畫面一樣大的透明圖）
  http://127.0.0.1:<port>/panel.png   懸浮面板
圖片由 overlay 在主執行緒畫好（QWidget.grab）後交給這裡，所以直播看到的跟玩家看到的完全一樣；
位置用相對比例，OBS 畫布多大都會對齊。只綁 127.0.0.1，不對外開放。
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Solare Overlay</title>
<style>
  html, body { margin: 0; padding: 0; background: transparent; overflow: hidden; }
  #wrap { position: fixed; inset: 0; }
  img { position: absolute; display: none; }
  #canvas { left: 0; top: 0; width: 100%; height: 100%; }
</style></head>
<body><div id="wrap"><img id="canvas"><img id="panel"></div>
<script>
let ver = {canvas: -1, panel: -1};
async function tick() {
  try {
    const s = await (await fetch('/state', {cache: 'no-store'})).json();
    for (const key of ['canvas', 'panel']) {
      const el = document.getElementById(key), st = s[key];
      if (!st || !st.visible) { el.style.display = 'none'; continue; }
      if (st.version !== ver[key]) { el.src = '/' + key + '.png?v=' + st.version; ver[key] = st.version; }
      if (key === 'panel') {
        el.style.left = (st.x * 100) + '%'; el.style.top = (st.y * 100) + '%';
        el.style.width = (st.w * 100) + '%';
      }
      el.style.display = 'block';
    }
  } catch (e) {}
  setTimeout(tick, 500);
}
tick();
</script></body></html>
"""


class ObsServer:
    def __init__(self, port=8765):
        self.port = port
        self.lock = threading.Lock()
        self.images = {"canvas": None, "panel": None}
        self.state = {"canvas": {"visible": False, "version": 0}, "panel": {"visible": False, "version": 0}}
        self.httpd = None

    def update(self, key, png=None, **meta):
        """key = "canvas" 或 "panel"；png = 圖片 bytes（None＝不更換圖片）；meta = visible、x、y、w。"""
        with self.lock:
            st = self.state[key]
            if png is not None:
                self.images[key] = png
                st["version"] += 1
            st.update(meta)

    def _handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):     # 不在 cmd 印每個請求
                pass

            def _send(self, body, ctype):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/", "/index.html"):
                    self._send(PAGE.encode("utf-8"), "text/html; charset=utf-8")
                elif path == "/state":
                    with srv.lock:
                        body = json.dumps(srv.state).encode("utf-8")
                    self._send(body, "application/json")
                elif path in ("/canvas.png", "/panel.png"):
                    with srv.lock:
                        img = srv.images[path[1:-4]]
                    if img is None:
                        self.send_error(404)
                    else:
                        self._send(img, "image/png")
                else:
                    self.send_error(404)
        return Handler

    def start(self):
        """在背景執行緒開網頁伺服器（只綁本機）。連接埠被占用時丟 OSError。"""
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler())
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.port}/"

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()      # 釋放連接埠（主視窗關掉再開、改連接埠時才不會被占用）
            self.httpd = None
