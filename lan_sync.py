# -*- coding: utf-8 -*-
"""
RollEase Desktop — 无账号局域网 Wi-Fi 无线互通服务（零云端、零登录、6 位动态 PIN 防爆破）。
安全与并发特性：
1. 绑定至本机探测到的局域网网卡 IP（仅建议在可信任 Wi-Fi 下开启）；
2. 密码学随机 6 位 PIN + `secrets.compare_digest` 常量时间比较 + 连续 5 次错误自动重置 PIN + 按 IP 指数退避；
3. `/download` 改为 POST 表单传 PIN，绝不把 PIN 留在 URL query 或浏览器历史；
4. SQLite 合并异常被捕获并返回标准 JSON/HTML 500 错误，绝不意外断开连接。
"""
from __future__ import annotations

import html
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs

from sync_store import DesktopStore


def detect_lan_ip() -> str:
    """探测本机局域网 IPv4（不发外网包，仅借 UDP 路由表解析）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def _render_mobile_page(pin_hint: str, status_msg: str = "") -> bytes:
    banner = (
        f'<div class="msg">{html.escape(status_msg)}</div>' if status_msg else ""
    )
    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>RollEase · 局域网无账号同步</title>
<style>
  body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:#14161a;color:#e6e9ef;margin:0;padding:20px;}}
  .card{{max-width:460px;margin:0 auto;background:rgba(32,36,43,0.92);border:1px solid #3a404c;border-radius:14px;padding:20px;box-shadow:0 12px 32px rgba(0,0,0,0.45);}}
  h1{{margin:0 0 6px;font-size:20px;}}
  p{{color:#9aa2af;font-size:13px;line-height:1.6;}}
  label{{display:block;font-size:12px;color:#b8c0cc;margin:12px 0 6px;}}
  input[type=text],input[type=file]{{width:100%;box-sizing:border-box;padding:10px;border-radius:8px;border:1px solid #444b59;background:#181b20;color:#fff;font-size:14px;}}
  button{{width:100%;margin-top:12px;padding:12px;border:none;border-radius:8px;background:#c9a25b;color:#14161a;font-weight:700;font-size:14px;cursor:pointer;}}
  button.sec{{background:#2d333e;color:#e6e9ef;border:1px solid #485060;}}
  .msg{{margin:12px 0;padding:10px 12px;border-radius:8px;background:#1d3528;border:1px solid #3c7a57;color:#a8e6c1;font-size:13px;}}
</style>
</head>
<body>
<div class="card">
  <h1>RollEase · 局域网无账号同步</h1>
  <p>纯本地 Wi-Fi 直连（仅在可信任家庭/工作室 Wi-Fi 下开启）。请输入电脑端显示的 6 位配对 PIN（{html.escape(pin_hint)}）。</p>
  {banner}
  <form method="POST" action="/upload" enctype="multipart/form-data">
    <label>6 位配对 PIN</label>
    <input type="text" name="pin" placeholder="输入电脑端 6 位数字 PIN" required />
    <label>选择手机导出的不胶虑 JSON 备份文件</label>
    <input type="file" name="backup" accept=".json,application/json" required />
    <button type="submit">上传并双向合并到电脑</button>
  </form>
  <form method="POST" action="/download">
    <label>或下载电脑最新合并备份导入手机（POST 提交，不留历史记录）</label>
    <input type="text" name="pin" placeholder="输入电脑端 6 位数字 PIN" required />
    <button class="sec" type="submit">下载合并后的 Sync v4 JSON</button>
  </form>
</div>
</body>
</html>"""
    return page.encode("utf-8")


def list_lan_ipv4_candidates() -> list[tuple[str, str]]:
    """
    枚举本机全部非环回 IPv4 地址并按局域网优先级排序：
    返回 [(ip, label), ...]，将 192.168.* / 10.* 排在最前，Clash/TUN (198.18.*) 与链路本地 (169.254.*) 标记为虚拟并排后。
    """
    found: set[str] = set()
    primary = detect_lan_ip()
    if primary and primary != "127.0.0.1":
        found.add(primary)
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                found.add(ip)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.getfqdn(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                found.add(ip)
    except Exception:
        pass

    def _rank(ip: str) -> tuple[int, str]:
        if ip.startswith("198.18.") or ip.startswith("198.19."):
            return (4, ip)
        if ip.startswith("169.254."):
            return (5, ip)
        if ip.startswith("192.168."):
            return (0, ip)
        if ip.startswith("10."):
            return (1, ip)
        if ip.startswith("172."):
            try:
                second = int(ip.split(".")[1])
                if 16 <= second <= 31:
                    return (2, ip)
            except Exception:
                pass
        return (3, ip)

    ranked = sorted(found, key=_rank)
    out: list[tuple[str, str]] = []
    for ip in ranked:
        if ip.startswith("198.18.") or ip.startswith("198.19."):
            tag = "虚拟/代理网卡 (TUN)"
        elif ip.startswith("169.254."):
            tag = "链路本地"
        elif ip.startswith("192.168."):
            tag = "局域网 Wi-Fi/以太网"
        elif ip.startswith("10."):
            tag = "内网"
        else:
            tag = "其他网卡"
        out.append((ip, f"{ip}  ({tag})"))
    if not out:
        out.append(("127.0.0.1", "127.0.0.1  (仅本机环回)"))
    return out


class LanSyncServer:
    """后台线程运行的无账号局域网同步服务器。"""

    MAX_PIN_FAILURES = 5

    def __init__(
        self,
        db_path,
        on_log: Callable[[str], None] | None = None,
        on_merged: Callable[[dict[str, int]], None] | None = None,
        port: int = 8765,
        bind_host: str | None = None,
    ):
        self.db_path = db_path
        self.on_log = on_log
        self.on_merged = on_merged
        self.port = port
        self._explicit_bind = bind_host is not None
        self.lan_ip = bind_host or (list_lan_ipv4_candidates()[0][0])
        self.display_ip = self.lan_ip
        self._pin_lock = threading.Lock()
        self.pin = self._gen_pin()
        self.fail_count: dict[str, int] = {}
        self._ip_backoff_until: dict[str, float] = {}
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @staticmethod
    def _gen_pin() -> str:
        return f"{secrets.randbelow(900000) + 100000}"

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    def set_display_ip(self, ip: str) -> None:
        clean = (ip or "").strip()
        if clean:
            self.display_ip = clean
            self.lan_ip = clean

    @property
    def url(self) -> str:
        actual_port = self._httpd.server_address[1] if self._httpd else self.port
        if self._httpd and self._httpd.server_address[0] not in ("0.0.0.0", ""):
            host = self._httpd.server_address[0]
        else:
            host = self.display_ip or self.lan_ip
        return f"http://{host}:{actual_port}"

    @property
    def qr_payload(self) -> str:
        """供手机端「不胶虑 → 设置 → 局域网扫码同步」或系统相机直扫自动同步的 Deep Link。"""
        from urllib.parse import quote
        return f"rollease://sync?url={quote(self.url, safe='')}&pin={self.pin}"

    def _emit_log(self, msg: str):
        if self.on_log:
            self.on_log(msg)

    def verify_pin(self, candidate: str | None, client_ip: str) -> tuple[bool, str]:
        """校验 PIN，含按 IP 指数退避与连续 5 次失败自动重置 PIN。"""
        now = time.monotonic()
        with self._pin_lock:
            unlock_at = self._ip_backoff_until.get(client_ip, 0.0)
            if now < unlock_at:
                wait_s = max(1, int(unlock_at - now))
                return False, f"请求过于频繁，请 {wait_s} 秒后再试。"

            ok = secrets.compare_digest((candidate or "").strip(), self.pin)
            if ok:
                self.fail_count.pop(client_ip, None)
                self._ip_backoff_until.pop(client_ip, None)
                return True, ""

            ip_fails = self.fail_count.get(client_ip, 0) + 1
            self.fail_count[client_ip] = ip_fails
            backoff_s = min(2 ** (ip_fails - 1), 16)
            if ip_fails >= self.MAX_PIN_FAILURES:
                self.fail_count[client_ip] = 0
                self._ip_backoff_until[client_ip] = now + 120.0
                self._emit_log(f"安全防护：来源 {client_ip} 连续 {self.MAX_PIN_FAILURES} 次 PIN 错误，已单独锁定该 IP 120 秒（不影响其他正常配对设备）")
                return False, "连续 5 次 PIN 错误，已锁定当前设备 120 秒，请稍后再试。"

            self._ip_backoff_until[client_ip] = now + min(backoff_s * 0.25, 4.0)
            return False, f"配对 PIN 不正确（当前设备剩余 {self.MAX_PIN_FAILURES - ip_fails} 次机会）。"

    def start(self) -> tuple[str, str]:
        if self._httpd is not None:
            return self.url, self.pin

        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8", extra_headers: dict[str, str] | None = None):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/" or self.path.startswith("/?"):
                    self._send(200, _render_mobile_page("仅当前会话有效"))
                    return
                self._send(404, b"Not Found", "text/plain; charset=utf-8")

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0 or length > 20 * 1024 * 1024:
                    self._send(400, b'{"error":"invalid payload size"}', "application/json; charset=utf-8")
                    return
                raw_body = self.rfile.read(length)
                client_ip = self.client_address[0] if self.client_address else "unknown"

                # 1. JSON API 双向合并（供 App / 脚本直连）
                if self.path == "/api/sync":
                    pin = self.headers.get("X-RollEase-Pin", "")
                    ok, err_msg = server_ref.verify_pin(pin, client_ip)
                    if not ok:
                        self._send(403, json.dumps({"error": err_msg}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                        return
                    try:
                        incoming = json.loads(raw_body.decode("utf-8"))
                    except Exception as e:
                        self._send(400, json.dumps({"error": str(e)}).encode("utf-8"), "application/json; charset=utf-8")
                        return
                    store = DesktopStore(server_ref.db_path)
                    try:
                        summary = store.merge_v4_dict(incoming)
                        merged_dict = store.build_v4_json_dict(include_previews=True)
                    except Exception as e:
                        server_ref._emit_log(f"LAN API 合并异常：{e}")
                        self._send(500, json.dumps({"error": "merge failed"}).encode("utf-8"), "application/json; charset=utf-8")
                        return
                    finally:
                        store.conn.close()
                    server_ref._emit_log(f"LAN API 双向同步完成：库存 {summary['in_stock']} 卷，记录 {summary['records']} 卷，GPS 帧 {summary.get('exif_frames', 0)}")
                    if server_ref.on_merged:
                        server_ref.on_merged(summary)
                    self._send(200, json.dumps(merged_dict, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                    return

                # 2. 手机浏览器 POST 下载（PIN 走请求体，不留 URL 历史）
                if self.path == "/download":
                    form = parse_qs(raw_body.decode("utf-8", errors="ignore"))
                    pin = (form.get("pin") or [""])[0]
                    ok, err_msg = server_ref.verify_pin(pin, client_ip)
                    if not ok:
                        self._send(403, _render_mobile_page("PIN 校验失败", err_msg))
                        return
                    store = DesktopStore(server_ref.db_path)
                    try:
                        payload = json.dumps(store.build_v4_json_dict(), ensure_ascii=False, indent=2).encode("utf-8")
                    except Exception as e:
                        server_ref._emit_log(f"下载导出异常：{e}")
                        self._send(500, _render_mobile_page("导出失败", "服务器读取数据库失败，请稍后重试。"))
                        return
                    finally:
                        store.conn.close()
                    server_ref._emit_log(f"手机端已下载最新同步备份（{len(payload)} bytes）")
                    self._send(
                        200,
                        payload,
                        content_type="application/json; charset=utf-8",
                        extra_headers={"Content-Disposition": 'attachment; filename="rollease_sync_v4.json"'},
                    )
                    return

                # 3. 手机浏览器 multipart 表单上传
                if self.path == "/upload":
                    ctype = self.headers.get("Content-Type", "")
                    if "boundary=" not in ctype:
                        self._send(400, _render_mobile_page("格式错误", "请通过表单选择 JSON 文件上传。"))
                        return
                    boundary = ctype.split("boundary=", 1)[1].strip().strip('"').encode("utf-8")
                    parts = raw_body.split(b"--" + boundary)
                    pin_val = ""
                    json_bytes = b""
                    for part in parts:
                        if b"\r\n\r\n" not in part:
                            continue
                        head, content = part.split(b"\r\n\r\n", 1)
                        content = content.rstrip(b"\r\n--")
                        head_str = head.decode("utf-8", errors="ignore")
                        if 'name="pin"' in head_str:
                            pin_val = content.decode("utf-8", errors="ignore").strip()
                        elif 'name="backup"' in head_str:
                            json_bytes = content
                    ok, err_msg = server_ref.verify_pin(pin_val, client_ip)
                    if not ok:
                        self._send(403, _render_mobile_page("PIN 校验失败", err_msg))
                        return
                    try:
                        incoming = json.loads(json_bytes.decode("utf-8"))
                    except Exception as e:
                        self._send(400, _render_mobile_page("解析失败", f"JSON 文件解析失败：{e}"))
                        return
                    store = DesktopStore(server_ref.db_path)
                    try:
                        summary = store.merge_v4_dict(incoming)
                    except Exception as e:
                        server_ref._emit_log(f"网页上传合并异常：{e}")
                        self._send(500, _render_mobile_page("合并失败", "数据库写入失败，请稍后重试。"))
                        return
                    finally:
                        store.conn.close()
                    msg = f"同步成功！当前库存 {summary['in_stock']} 卷 · 记录 {summary['records']} 卷 · GPS 帧 {summary.get('exif_frames', 0)} 条"
                    server_ref._emit_log(msg)
                    if server_ref.on_merged:
                        server_ref.on_merged(summary)
                    self._send(200, _render_mobile_page("同步成功", msg))
                    return

                self._send(404, b"Not Found", "text/plain; charset=utf-8")

        self.is_loopback_fallback = False
        bind_target = self.lan_ip if self._explicit_bind else "0.0.0.0"
        if not self._explicit_bind and self.lan_ip == "127.0.0.1":
            bind_target = "127.0.0.1"
            self.is_loopback_fallback = True
        try:
            self._httpd = ThreadingHTTPServer((bind_target, self.port), Handler)
        except OSError:
            try:
                self._httpd = ThreadingHTTPServer((bind_target, 0), Handler)
            except OSError:
                self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                self.is_loopback_fallback = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        if self.is_loopback_fallback:
            self._emit_log(f"警告：无法绑定局域网网卡，已回退到本机环回 {self.url}（仅本机可用，手机无法连接，请检查 Wi-Fi 与防火墙）")
        else:
            self._emit_log(f"局域网无线同步已启动（仅限可信任 Wi-Fi）：{self.url}  |  配对 PIN：{self.pin}")
        return self.url, self.pin

    def stop(self):
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
            self._thread = None
            self._emit_log("局域网无线同步服务已停止。")
