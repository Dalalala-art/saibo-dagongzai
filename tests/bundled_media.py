"""Verify the actual install with no personal projects or accounts."""
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from urllib.request import build_opener, ProxyHandler, Request

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(ROOT / "templates/medical-tablet")]
from server import API, ThreadingHTTPServer
from script_video import reference_note


def verify(http):
    client = build_opener(ProxyHandler({}))
    base = "http://127.0.0.1:" + str(http.server_port)

    def get(url, **headers):
        return client.open(Request(base + url, headers=headers), timeout=15)

    with get("/api/config") as response:
        config = json.load(response)
    waits = {w["file"]: w["url"] for w in config["waits"]}
    assert len(waits) == 3
    styles = [s for s in config["styles"] if not s.get("doctorOnly")]
    assert len(styles) == 5 and set(waits) <= {s["reference"] for s in styles}
    for style in styles:
        with get(style["thumb"]) as r:
            assert r.read().startswith(b"\xff\xd8")
        ref = style["reference"]
        path = WORK / ref
        assert str(path) in reference_note(style)
        url = waits.get(ref) or ref[len("public"):]
        with get(url, Range="bytes=128-383") as r, path.open("rb") as f:
            f.seek(128)
            assert r.status == 206 and r.headers["Content-Type"] == "video/mp4"
            assert r.read() == f.read(256)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
                        "-map", "0:v:0", "-map", "0:a?", "-f", "null", "-"], check=True, timeout=120)
        print("Decoded", ref)
    with get("/") as r:
        home = r.read()
        assert r.headers["X-Frame-Options"] == "DENY" and b'play-cat' in home
        player = home.split(b'class="theatre"', 1)[1].split(b'</div>', 1)[0]
        assert b'id="loop"' in player and b'<section id="cat-game"' in player
        assert b'<dialog id="cat-game"' not in home
    with get("/cat-snake.html?embedded=1") as r:
        assert r.headers["X-Frame-Options"] == "SAMEORIGIN" and b'id="board"' in r.read()
    for resource in ("cat-snake.css", "cat-snake.js", "cat-snake-character.jpeg",
                     "cat-snake-head-chuyi-top-v2.png", "cat-snake-tail-top-watercolor.png",
                     "cat-snake-fur-chuyi.png", "chicken-freeze-dried.png",
                     "assets/brand/dalala-three-eye-cat-workbench-icon.png"):
        with get("/" + resource) as r:
            assert len(r.read()) > 100
    print("Verified 5 previews, 3 waiting films, game and frame policy")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), API) as http:
        http.store = SimpleNamespace(catalog=json.loads((WORK / "catalog.json").read_bytes()))
        http.token = "local-test"
        worker = threading.Thread(target=http.serve_forever, daemon=True)
        worker.start()
        try:
            verify(http)
        finally:
            http.shutdown()
            worker.join()
