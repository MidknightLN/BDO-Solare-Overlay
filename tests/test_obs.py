"""OBS 瀏覽器來源：本機網頁提供狀態與圖片，只綁 127.0.0.1。"""
import json
import urllib.request

from solare.obs import ObsServer


def test_obs_server_serves_state_and_images():
    srv = ObsServer(0)                      # 0＝自動找空的連接埠
    srv.start()
    try:
        host, port = srv.httpd.server_address
        assert host == "127.0.0.1"
        base = f"http://127.0.0.1:{port}/"
        srv.update("panel", b"\x89PNGfake", visible=True, x=0.5, y=0.1, w=0.2)
        st = json.load(urllib.request.urlopen(base + "state"))
        assert st["panel"] == {"visible": True, "version": 1, "x": 0.5, "y": 0.1, "w": 0.2}
        assert st["canvas"]["visible"] is False
        assert urllib.request.urlopen(base + "panel.png").read() == b"\x89PNGfake"
        assert b"/state" in urllib.request.urlopen(base).read()
    finally:
        srv.stop()
