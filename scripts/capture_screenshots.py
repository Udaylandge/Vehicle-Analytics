"""Capture responsive dashboard screenshots at 1920x1080, 1366x768, and 390x844."""

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "docs" / "screenshots"
TARGET_URL = os.getenv("DASHBOARD_URL", "http://localhost:5173")

VIEWPORTS = [
    ("overview-1920x1080.png", 1920, 1080),
    ("overview-1366x768.png", 1366, 768),
    ("mobile-390x844.png", 390, 844),
]


def _capture_with_playwright() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for filename, width, height in VIEWPORTS:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(3500)
            out_path = OUT_DIR / filename
            page.screenshot(path=str(out_path), full_page=(width < 1200))
            print(f"[playwright] saved {out_path}")
            page.close()
        browser.close()
    return True


def _find_chromium() -> str | None:
    candidates = [
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


class _MinimalCDP:
    """Minimal stdlib WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url: str):
        without_scheme = ws_url.replace("ws://", "", 1)
        host_port, path = without_scheme.split("/", 1)
        host, port_str = host_port.split(":", 1)
        self.sock = socket.create_connection((host, int(port_str)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self._msg_id = 0

    def _send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError("WebSocket closed")
            out.extend(chunk)
        return bytes(out)

    def _recv_msg(self) -> str:
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            if b2 & 0x80:
                self._recv_exact(4)
            data = self._recv_exact(length)
            if opcode == 0x8:
                raise EOFError("WebSocket close frame")
            if opcode == 0x9:
                continue
            if opcode in (0x1, 0x0):
                return data.decode("utf-8", errors="replace")

    def call(self, method: str, params: dict | None = None) -> dict:
        self._msg_id += 1
        cid = self._msg_id
        self._send_text(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self._recv_msg())
            if msg.get("id") == cid:
                return msg.get("result", {})

    def close(self) -> None:
        self.sock.close()


def _capture_with_cdp() -> bool:
    exe = _find_chromium()
    if not exe:
        return False

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    port = 19222
    with tempfile.TemporaryDirectory(prefix="va_cdp_", ignore_cleanup_errors=True) as tmp_dir:
        proc = subprocess.Popen(
            [
                exe,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--autoplay-policy=no-user-gesture-required",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={tmp_dir}",
                TARGET_URL,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(30):
                try:
                    targets = json.loads(
                        urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1).read()
                    )
                    page_targets = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                    if page_targets:
                        ws_url = page_targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    time.sleep(0.3)

            if not ws_url:
                raise RuntimeError("Chromium CDP endpoint did not start")

            cdp = _MinimalCDP(ws_url)
            try:
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")
                # Wait up to 10s for telemetry data + live video frame to decode
                for _ in range(20):
                    res = cdp.call(
                        "Runtime.evaluate",
                        {
                            "expression": (
                                "JSON.stringify({"
                                "loaded: !document.querySelector('.skeleton-hero'),"
                                "vw: document.querySelector('video')?.videoWidth || 0"
                                "})"
                            ),
                            "returnByValue": True,
                        },
                    )
                    val = json.loads(res.get("result", {}).get("value") or "{}")
                    if val.get("loaded") and val.get("vw", 0) > 0:
                        break
                    time.sleep(0.5)
                time.sleep(1.0)

                for filename, width, height in VIEWPORTS:
                    cdp.call(
                        "Emulation.setDeviceMetricsOverride",
                        {
                            "width": width,
                            "height": height,
                            "deviceScaleFactor": 1,
                            "mobile": width < 768,
                        },
                    )
                    time.sleep(1.5)
                    diag = cdp.call(
                        "Runtime.evaluate",
                        {
                            "expression": (
                                "JSON.stringify({"
                                "innerH: window.innerHeight, scrollH: document.documentElement.scrollHeight,"
                                "innerW: window.innerWidth, scrollW: document.documentElement.scrollWidth,"
                                "pill: document.querySelector('.status-pill')?.textContent?.trim(),"
                                "rec: document.querySelector('.rec-tag')?.textContent?.trim(),"
                                "vw: document.querySelector('video')?.videoWidth || 0,"
                                "vh: document.querySelector('video')?.videoHeight || 0"
                                "})"
                            ),
                            "returnByValue": True,
                        },
                    )
                    print(f"[cdp] {width}x{height} metrics: {diag.get('result', {}).get('value')}", flush=True)
                    shot = cdp.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": width < 1200})
                    out_path = OUT_DIR / filename
                    out_path.write_bytes(base64.b64decode(shot["data"]))
                    print(f"[cdp] saved {out_path}", flush=True)
            finally:
                cdp.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    return True


def main() -> int:
    if _capture_with_playwright():
        return 0
    if _capture_with_cdp():
        return 0
    print("Neither Playwright nor Chromium/Edge executable was found.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
