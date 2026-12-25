# -*- coding: utf-8 -*-
"""
RollEase Desktop — Windows 原生 Edge WebView2 + 本地 Leaflet 1.9.4 GPU 60fps 交互地图组件。
特性：
  1. 复用 Windows 10/11 系统自带 Edge WebView2 Runtime（GPU 硬件加速 60fps 丝滑缩放/拖拽 + 浏览器级瓦片磁盘缓存）；
  2. Leaflet JS/CSS 与 Natural Earth II 平面世界底图全部本地 127.0.0.1 零延迟加载；
  3. 支持 4 套底图一键切换：高德街道（4 子域并发秒开）/ 高德卫星 / OSM / 本地世界底图（纯离线 0ms）；
  4. 支持整卷轨迹连线、编号航点图钉、点击图钉联动帧表、点击帧表平滑飞入（flyTo）、右键菜单拾取坐标写入当前帧。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable


def _assets_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    p = base / "assets"
    if p.exists():
        return p
    return Path(__file__).resolve().parent / "assets"


_NET_READY = False


def _ensure_net_webview2():
    global _NET_READY
    if _NET_READY:
        return
    import clr
    import webview

    lib_dir = Path(webview.__file__).parent / "lib"
    if str(lib_dir) not in sys.path:
        sys.path.append(str(lib_dir))
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    clr.AddReference("System.Threading")
    clr.AddReference(str(lib_dir / "Microsoft.Web.WebView2.Core.dll"))
    clr.AddReference(str(lib_dir / "Microsoft.Web.WebView2.WinForms.dll"))
    _NET_READY = True


def is_webview2_available() -> bool:
    """检测当前环境是否可用原生 Edge WebView2 Runtime（测试/无头模式可通过环境变量禁用）。"""
    if os.environ.get("ROLLEASE_DISABLE_WEBVIEW2") == "1":
        return False
    try:
        _ensure_net_webview2()
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment
        ver = CoreWebView2Environment.GetAvailableBrowserVersionString()
        return bool(ver)
    except Exception:
        return False


_MAP_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<link rel="stylesheet" href="/leaflet.css" />
<style>
  html, body, #map {
    margin: 0; padding: 0; width: 100%; height: 100%;
    overflow: hidden; background: #DCE8F2;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    user-select: none;
  }
  .re-pin {
    display: flex; align-items: center; justify-content: center;
    width: 28px; height: 28px; border-radius: 50%;
    background: #1F639E; color: #FFFFFF;
    border: 2px solid #FFFFFF;
    box-shadow: 0 2px 6px rgba(0,0,0,0.38);
    font: 700 11px/1 Consolas, monospace;
    transition: transform 0.14s ease, background 0.14s ease;
    cursor: pointer;
  }
  .re-pin:hover { transform: scale(1.14); }
  .re-pin.selected {
    background: #D93B2C;
    transform: scale(1.18);
    box-shadow: 0 3px 10px rgba(217,59,44,0.55);
    z-index: 900 !important;
  }
  #ctx-menu {
    position: fixed; display: none; z-index: 2000;
    background: rgba(255,255,255,0.97);
    border: 1px solid #B8C2CE; border-radius: 7px;
    box-shadow: 0 6px 20px rgba(0,0,0,0.22);
    padding: 4px 0; min-width: 210px; font-size: 12px; color: #26323F;
  }
  #ctx-menu .item {
    padding: 7px 14px; cursor: pointer; display: flex; align-items: center; gap: 8px;
  }
  #ctx-menu .item:hover { background: #E9F2FA; color: #17548A; }
  #ctx-menu .sep { height: 1px; background: #E3E8EE; margin: 3px 0; }
  #coord-hud {
    position: fixed; left: 10px; bottom: 10px; z-index: 1200;
    background: rgba(255,255,255,0.88); backdrop-filter: blur(4px);
    border: 1px solid #C2CEDB; border-radius: 5px;
    padding: 3px 8px; font: 11px/1.4 Consolas, monospace; color: #354759;
    pointer-events: none;
  }
  .leaflet-control-attribution { font-size: 10px !important; opacity: 0.72; }
</style>
</head>
<body>
<div id="map"></div>
<div id="coord-hud">右键地图可拾取坐标设为当前照片 GPS</div>
<div id="ctx-menu">
  <div class="item" id="ctx-pick">📍 将此坐标设为当前照片 GPS</div>
  <div class="item" id="ctx-copy">📋 复制此经纬度</div>
  <div class="sep"></div>
  <div class="item" id="ctx-fit">🗺️ 复位到全卷视野</div>
</div>
<script src="/leaflet.js"></script>
<script>
(function() {
  const INIT = __INIT_DATA__;
  const IS_EN = (INIT.lang === "en_US");
  const T = IS_EN ? {
    hudHint: "Right-click map to set current frame GPS",
    hudSuffix: "Right-click to pick GPS",
    pickBtn: (la, lo) => `📍 Set (${la}, ${lo}) as Frame GPS`,
    copyBtn: "📋 Copy Coordinates",
    fitBtn: "🗺️ Fit All Waypoints",
    copied: "Copied: ",
    gaode: "Gaode Map",
    sat: "Gaode Satellite",
    offline: "Natural Earth II (CC0 Offline)"
  } : {
    hudHint: "右键地图可拾取坐标设为当前照片 GPS",
    hudSuffix: "右键拾取坐标",
    pickBtn: (la, lo) => `📍 设 (${la}, ${lo}) 为当前照片 GPS`,
    copyBtn: "📋 复制此经纬度",
    fitBtn: "🗺️ 复位到全卷视野",
    copied: "已复制坐标：",
    gaode: "高德地图",
    sat: "高德卫星",
    offline: "Natural Earth II (CC0 离线)"
  };
  document.getElementById("coord-hud").textContent = T.hudHint;
  document.getElementById("ctx-copy").textContent = T.copyBtn;
  document.getElementById("ctx-fit").textContent = T.fitBtn;

  let curSource = INIT.source || "gaode";
  let curPoints = INIT.points || [];
  let selectedFno = INIT.selectedFno || null;

  const map = L.map("map", {
    zoomControl: true,
    zoomSnap: 0.25,
    zoomDelta: 0.5,
    wheelPxPerZoomLevel: 72,
    preferCanvas: true,
    fadeAnimation: true,
    zoomAnimation: true,
    markerZoomAnimation: true,
    worldCopyJump: true,
    minZoom: 2,
    maxZoom: 18
  });

  const layers = {
    gaode: L.tileLayer(
      "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}",
      { subdomains: ["1", "2", "3", "4"], maxZoom: 18, attribution: T.gaode }
    ),
    sat: L.tileLayer(
      "https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
      { subdomains: ["1", "2", "3", "4"], maxZoom: 18, attribution: T.sat }
    ),
    osm: L.tileLayer(
      "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
      { subdomains: ["a", "b", "c"], maxZoom: 19, attribution: "© OpenStreetMap" }
    ),
    offline: L.imageOverlay("/world_map_equirect.jpg", [[-85, -180], [85, 180]], {
      opacity: 1.0, attribution: T.offline
    })
  };

  let activeLayer = null;
  function setBaseLayer(key) {
    if (!layers[key]) key = "gaode";
    if (activeLayer) map.removeLayer(activeLayer);
    curSource = key;
    activeLayer = layers[key];
    activeLayer.addTo(map);
  }
  setBaseLayer(curSource);

  const markerMap = {};
  let pathLine = null;
  const overlayGroup = L.layerGroup().addTo(map);

  function renderPoints(pts, selFno, doFit) {
    overlayGroup.clearLayers();
    for (const k in markerMap) delete markerMap[k];
    curPoints = pts || [];
    selectedFno = selFno || null;

    if (curPoints.length >= 2) {
      const latlngs = curPoints.map(p => [p.lat, p.lon]);
      L.polyline(latlngs, { color: "#FFFFFF", weight: 5, opacity: 0.85 }).addTo(overlayGroup);
      pathLine = L.polyline(latlngs, { color: "#1E629C", weight: 2.8, opacity: 0.95 }).addTo(overlayGroup);
    }

    for (const p of curPoints) {
      const isSel = (selectedFno === p.fno);
      const label = "#" + String(p.fno).padStart(2, "0");
      const icon = L.divIcon({
        className: "",
        html: `<div class="re-pin${isSel ? " selected" : ""}">${label}</div>`,
        iconSize: [28, 28],
        iconAnchor: [14, 14]
      });
      const mk = L.marker([p.lat, p.lon], { icon: icon, zIndexOffset: isSel ? 500 : 0 }).addTo(overlayGroup);
      mk.bindTooltip(`${label}  (${p.lat.toFixed(5)}, ${p.lon.toFixed(5)})`, { direction: "top", offset: [0, -14] });
      mk.on("click", function() {
        highlightFrame(p.fno, false);
        fetch("/api/select", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fno: p.fno })
        }).catch(() => {});
      });
      markerMap[p.fno] = { mk, lat: p.lat, lon: p.lon };
    }

    if (doFit) fitAll();
  }

  function fitAll() {
    if (curPoints.length >= 2) {
      const bounds = L.latLngBounds(curPoints.map(p => [p.lat, p.lon]));
      map.fitBounds(bounds, { padding: [46, 46], maxZoom: 15, animate: false });
    } else if (curPoints.length === 1) {
      map.setView([curPoints[0].lat, curPoints[0].lon], 14, { animate: false });
    } else {
      map.setView([33.5, 108.5], 4, { animate: false });
    }
  }

  function highlightFrame(fno, fly) {
    selectedFno = fno;
    for (const k in markerMap) {
      const num = parseInt(k, 10);
      const el = markerMap[k].mk.getElement();
      if (el) {
        const pin = el.querySelector(".re-pin");
        if (pin) pin.classList.toggle("selected", num === fno);
      }
      markerMap[k].mk.setZIndexOffset(num === fno ? 500 : 0);
    }
    if (fly && markerMap[fno]) {
      const target = markerMap[fno];
      const z = Math.max(map.getZoom(), 14);
      map.flyTo([target.lat, target.lon], z, { duration: 0.45 });
    }
  }

  renderPoints(curPoints, selectedFno, true);

  // 实时经纬度 HUD + 右键拾取菜单
  const hud = document.getElementById("coord-hud");
  const ctx = document.getElementById("ctx-menu");
  let ctxLatLng = null;

  map.on("mousemove", function(e) {
    hud.textContent = `${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}  ·  Zoom ${map.getZoom().toFixed(1)}  ·  ${T.hudSuffix}`;
  });

  map.on("contextmenu", function(e) {
    ctxLatLng = e.latlng;
    const pickEl = document.getElementById("ctx-pick");
    pickEl.textContent = T.pickBtn(e.latlng.lat.toFixed(5), e.latlng.lng.toFixed(5));
    const mx = Math.min(window.innerWidth - 240, e.originalEvent.clientX);
    const my = Math.min(window.innerHeight - 110, e.originalEvent.clientY);
    ctx.style.left = Math.max(6, mx) + "px";
    ctx.style.top = Math.max(6, my) + "px";
    ctx.style.display = "block";
  });

  function hideCtx() { ctx.style.display = "none"; }
  map.on("click movestart zoomstart", hideCtx);
  document.addEventListener("keydown", e => { if (e.key === "Escape") hideCtx(); });

  document.getElementById("ctx-pick").onclick = function() {
    hideCtx();
    if (!ctxLatLng) return;
    fetch("/api/pick", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lat: ctxLatLng.lat, lon: ctxLatLng.lng })
    }).catch(() => {});
  };
  document.getElementById("ctx-copy").onclick = function() {
    hideCtx();
    if (!ctxLatLng) return;
    const txt = `${ctxLatLng.lat.toFixed(6)}, ${ctxLatLng.lng.toFixed(6)}`;
    if (navigator.clipboard) navigator.clipboard.writeText(txt).catch(() => {});
    hud.textContent = T.copied + txt;
  };
  document.getElementById("ctx-fit").onclick = function() {
    hideCtx();
    fitAll();
  };

  window.rollEaseMap = {
    setLayer: setBaseLayer,
    highlightFrame: highlightFrame,
    fitAll: fitAll,
    updatePoints: function(pts, selFno) { renderPoints(pts, selFno, false); }
  };
})();
</script>
</body>
</html>
"""


class _LocalMapBridgeServer:
    """单实例轻量本地 HTTP 服务（仅监听 127.0.0.1），零延迟提供 Leaflet 资源并桥接 JS→Python 回调。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._html_bytes: bytes = b""
        self._on_pick: Callable[[float, float], None] | None = None
        self._on_select: Callable[[int], None] | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self.port: int = 0

    def ensure_started(self) -> int:
        if self._httpd is not None:
            return self.port
        assets = _assets_dir()
        leaflet_js = (assets / "leaflet" / "leaflet.js").read_bytes() if (assets / "leaflet" / "leaflet.js").exists() else b""
        leaflet_css = (assets / "leaflet" / "leaflet.css").read_bytes() if (assets / "leaflet" / "leaflet.css").exists() else b""
        world_jpg = (assets / "world_map_equirect.jpg").read_bytes() if (assets / "world_map_equirect.jpg").exists() else b""
        srv_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                return

            def _send(self, code: int, body: bytes, ctype: str, cache: bool = False):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                if cache:
                    self.send_header("Cache-Control", "public, max-age=86400")
                else:
                    self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path in ("/", "/map.html"):
                    with srv_ref._lock:
                        data = srv_ref._html_bytes
                    self._send(200, data, "text/html; charset=utf-8", cache=False)
                elif path == "/leaflet.js":
                    self._send(200, leaflet_js, "application/javascript; charset=utf-8", cache=True)
                elif path == "/leaflet.css":
                    self._send(200, leaflet_css, "text/css; charset=utf-8", cache=True)
                elif path == "/world_map_equirect.jpg":
                    self._send(200, world_jpg, "image/jpeg", cache=True)
                else:
                    self._send(404, b"Not Found", "text/plain")

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 65536)) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    payload = {}
                path = self.path.split("?", 1)[0]
                if path == "/api/pick" and srv_ref._on_pick:
                    try:
                        srv_ref._on_pick(float(payload["lat"]), float(payload["lon"]))
                    except Exception:
                        pass
                elif path == "/api/select" and srv_ref._on_select:
                    try:
                        srv_ref._on_select(int(payload["fno"]))
                    except Exception:
                        pass
                self._send(200, b'{"ok":true}', "application/json")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._httpd.server_address[1])
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        return self.port

    def configure_page(
        self,
        source: str,
        gps_points: list[tuple[int, float, float]],
        selected_fno: int | None,
        on_pick: Callable[[float, float], None] | None,
        on_select: Callable[[int], None] | None,
        lang: str = "zh_CN",
    ) -> str:
        port = self.ensure_started()
        init_payload = {
            "source": source,
            "lang": lang,
            "selectedFno": selected_fno,
            "points": [{"fno": int(f), "lat": float(la), "lon": float(lo)} for f, la, lo in gps_points],
        }
        html_str = _MAP_HTML_TEMPLATE.replace("__INIT_DATA__", json.dumps(init_payload, ensure_ascii=False))
        with self._lock:
            self._html_bytes = html_str.encode("utf-8")
            self._on_pick = on_pick
            self._on_select = on_select
        import time
        return f"http://127.0.0.1:{port}/map.html?v={int(time.time() * 1000)}"


_BRIDGE = _LocalMapBridgeServer()


class WebViewMapWidget(tk.Frame):
    """与 Tkinter 主线程同 STA 线程运行的 Windows 原生 Edge WebView2 地图容器（60fps GPU 加速 · 零跨线程死锁）。"""

    def __init__(
        self,
        parent: tk.Misc,
        source: str,
        gps_points: list[tuple[int, float, float]],
        selected_fno: int | None = None,
        on_select_frame: Callable[[int], None] | None = None,
        on_pick_coord: Callable[[float, float], None] | None = None,
        cache_dir: Path | None = None,
        lang: str = "zh_CN",
    ):
        super().__init__(parent, bg="#DCE8F2")
        import ctypes
        _ensure_net_webview2()
        import System
        from Microsoft.Web.WebView2.WinForms import WebView2 as NetWebView2
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment

        self._user32 = ctypes.windll.user32
        self._wv = None
        self._child_hwnd: int = 0
        self._core_ready = False
        self._pending_js: list[str] = []
        self._disposed = False

        self._url = _BRIDGE.configure_page(
            source=source,
            gps_points=gps_points,
            selected_fno=selected_fno,
            on_pick=on_pick_coord,
            on_select=on_select_frame,
            lang=lang,
        )
        self._cache_dir = str(cache_dir) if cache_dir else str(Path.home() / ".rollease_webview2_cache")

        self.update_idletasks()
        parent_hwnd = int(self.winfo_id())
        init_w = max(200, int(self.winfo_width() or 640))
        init_h = max(200, int(self.winfo_height() or 480))

        wv = NetWebView2()
        wv.CreateControl()
        child_hwnd = int(wv.Handle.ToInt64())
        self._wv = wv
        self._child_hwnd = child_hwnd
        self._user32.SetParent(child_hwnd, parent_hwnd)
        self._user32.MoveWindow(child_hwnd, 0, 0, init_w, init_h, True)

        def _on_init(_sender, args):
            if self._disposed:
                return
            if args.IsSuccess and wv.CoreWebView2 is not None:
                try:
                    wv.CoreWebView2.Settings.AreDefaultContextMenusEnabled = False
                    wv.CoreWebView2.Settings.AreDevToolsEnabled = False
                    wv.CoreWebView2.Settings.IsStatusBarEnabled = False
                except Exception:
                    pass
                self._core_ready = True
                wv.CoreWebView2.Navigate(self._url)
                for js in list(self._pending_js):
                    try:
                        wv.CoreWebView2.ExecuteScriptAsync(js)
                    except Exception:
                        pass
                self._pending_js.clear()

        wv.CoreWebView2InitializationCompleted += _on_init
        env_task = CoreWebView2Environment.CreateAsync(None, self._cache_dir, None)

        def _on_env_done():
            if self._disposed:
                return
            try:
                env = env_task.Result
                wv.EnsureCoreWebView2Async(env)
            except Exception:
                try:
                    wv.EnsureCoreWebView2Async(None)
                except Exception:
                    pass

        env_task.GetAwaiter().OnCompleted(System.Action(_on_env_done))

        self.bind("<Configure>", self._on_resize)
        self.bind("<Destroy>", self._on_destroy)

    def _on_resize(self, event):
        if self._disposed or not self._child_hwnd:
            return
        w = max(1, int(event.width))
        h = max(1, int(event.height))
        try:
            self._user32.MoveWindow(self._child_hwnd, 0, 0, w, h, True)
        except Exception:
            pass

    def _on_destroy(self, event):
        if event.widget is not self or self._disposed:
            return
        self._disposed = True
        wv = self._wv
        self._wv = None
        self._child_hwnd = 0
        if wv is not None:
            try:
                wv.Dispose()
            except Exception:
                pass

    def _exec_js(self, js: str):
        if self._disposed:
            return
        if not self._core_ready or self._wv is None or self._wv.CoreWebView2 is None:
            self._pending_js.append(js)
            return
        try:
            self._wv.CoreWebView2.ExecuteScriptAsync(js)
        except Exception:
            pass

    def set_layer(self, key: str):
        self._exec_js(f"window.rollEaseMap && window.rollEaseMap.setLayer({json.dumps(key)});")

    def select_frame(self, fno: int, fly: bool = True):
        self._exec_js(
            f"window.rollEaseMap && window.rollEaseMap.highlightFrame({int(fno)}, {'true' if fly else 'false'});"
        )

    def fit_all(self):
        self._exec_js("window.rollEaseMap && window.rollEaseMap.fitAll();")
