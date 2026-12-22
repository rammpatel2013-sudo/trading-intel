"""serve_cvx_test.py (2026-12-22): the test cockpit's server answers like production (serve_cvx.py) - gzip, ETag, 304 -
and still serves the test page, the data files and the /note post. Runs a copy on a free port over a temp folder."""
import gzip
import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "scripts" / "cvxmap" / "test_cockpit" / "serve_cvx_test.py"
GZ = {"Accept-Encoding": "gzip"}


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _get(url, headers=None, method="GET", data=None):
    req = urllib.request.Request(url, headers=headers or {}, method=method, data=data)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b""


def test_same_speed_rules_as_production(tmp_path):
    tc = tmp_path / "scripts" / "cvxmap" / "test_cockpit"
    data = tmp_path / "scripts" / "cvxmap" / "data"
    tc.mkdir(parents=True)
    data.mkdir()
    shutil.copy(SRC, tc / "serve_cvx_test.py")
    page = b"<html>" + b"test page " * 5000
    live = json.dumps({"rows": list(range(5000))}).encode()
    (tc / "cvx_cockpit_test.html").write_bytes(page)
    (data / "live.json").write_bytes(live)
    port = _port()
    p = subprocess.Popen([sys.executable, str(tc / "serve_cvx_test.py"), str(port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                _get(base + "/live.json")
                break
            except OSError:
                time.sleep(0.1)
        for url, want in (("/", page), ("/test", page), ("/cvx_cockpit_test.html?x=1", page), ("/live.json", live)):
            st, h, b = _get(base + url)
            assert st == 200 and b == want and h["Cache-Control"] == "no-cache" and "Content-Encoding" not in h
            st, hz, bz = _get(base + url, GZ)
            assert st == 200 and hz["Content-Encoding"] == "gzip" and gzip.decompress(bz) == want and len(bz) < len(want)
            st, _, b = _get(base + url, {**GZ, "If-None-Match": hz["ETag"]})
            assert st == 304 and b == b""
            st, hh, b = _get(base + url, GZ, "HEAD")
            assert st == 200 and b == b"" and hh["Content-Length"] == str(len(bz))
        assert _get(base + "/")[1]["Content-Type"] == "text/html; charset=utf-8"
        old = _get(base + "/live.json", GZ)[1]["ETag"]
        time.sleep(0.02)
        (data / "live.json").write_bytes(live + b" ")                 # the writer replaced the file: never stale
        st, _, b = _get(base + "/live.json", {**GZ, "If-None-Match": old})
        assert st == 200 and gzip.decompress(b) == live + b" "
        assert _get(base + "/nope.json")[0] == 404
        assert _get(base + "/note", {"Content-Type": "application/json"}, "POST", b'{"a":1}')[0] == 204
        assert list((data / "test").glob("notes_*.jsonl"))
    finally:
        p.terminate()
        p.wait(timeout=5)
