# -*- coding: utf-8 -*-
"""
RollEase Desktop — 纯本地离线平面世界地图画布（内置 Natural Earth II 公共版权 CC0 等距圆柱投影世界底图）。
0ms 秒开 · 滚轮围绕光标平滑缩放 · 左键拖拽平移 · 双击复位 · 航点连线与高亮 · 右键拾取坐标。
"""
from __future__ import annotations

import math
import sys
import tkinter as tk
from pathlib import Path
from typing import Callable

from PIL import Image, ImageTk


# 模块级缓存底图，切 Tab 零重复解码
_WORLD_MAP_PIL: Image.Image | None = None


def _resolve_world_map_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    p = base / "assets" / "world_map_equirect.jpg"
    if p.exists():
        return p
    return Path(__file__).resolve().parent / "assets" / "world_map_equirect.jpg"


def _get_world_map_pil() -> Image.Image | None:
    global _WORLD_MAP_PIL
    if _WORLD_MAP_PIL is not None:
        return _WORLD_MAP_PIL
    p = _resolve_world_map_path()
    if p.exists():
        try:
            with Image.open(p) as raw:
                _WORLD_MAP_PIL = raw.convert("RGB").copy()
            return _WORLD_MAP_PIL
        except Exception:
            return None
    return None


# 常用城市坐标参考（lon, lat, 名称）
_MAJOR_CITIES: list[tuple[float, float, str]] = [
    (116.407, 39.904, "北京"),
    (121.474, 31.230, "上海"),
    (113.264, 23.129, "广州"),
    (114.058, 22.543, "深圳"),
    (120.155, 30.274, "杭州"),
    (104.066, 30.572, "成都"),
    (106.551, 29.563, "重庆"),
    (114.305, 30.593, "武汉"),
    (108.940, 34.342, "西安"),
    (118.797, 32.060, "南京"),
    (114.169, 22.319, "香港"),
    (121.565, 25.033, "台北"),
    (139.692, 35.690, "东京"),
    (135.502, 34.694, "大阪"),
    (126.978, 37.566, "首尔"),
    (103.820, 1.352, "新加坡"),
    (-0.128, 51.507, "伦敦"),
    (2.352, 48.857, "巴黎"),
    (-74.006, 40.713, "纽约"),
    (-118.244, 34.052, "洛杉矶"),
    (151.209, -33.869, "悉尼"),
]


class OfflineVectorMapCanvas(tk.Canvas):
    """纯本地离线交互式平面世界地图（Natural Earth II CC0 等距圆柱底图）：0ms 秒开，支持缩放、拖拽、点击航点与右键拾取坐标。"""

    def __init__(
        self,
        parent: tk.Misc,
        gps_points: list[tuple[int, float, float]],
        selected_fno: int | None = None,
        on_select_frame: Callable[[int], None] | None = None,
        on_pick_coord: Callable[[float, float], None] | None = None,
        font_fn: Callable[[int, str], tuple] | None = None,
        px_fn: Callable[[int], int] | None = None,
    ):
        super().__init__(parent, bg="#7AA5C9", highlightthickness=0, bd=0, cursor="fleur")
        self._points = list(gps_points)
        self._selected_fno = selected_fno
        self._on_select_frame = on_select_frame
        self._on_pick_coord = on_pick_coord
        self._font = font_fn or (lambda sz, wt="": ("Microsoft YaHei UI", sz, wt) if wt else ("Microsoft YaHei UI", sz))
        self._px = px_fn or (lambda v: v)
        self._base_map = _get_world_map_pil()
        self._tk_map_ref: ImageTk.PhotoImage | None = None
        self._hq_job: str | None = None

        # 视图中心 (lon, lat) 与视口经度跨度 (span_lon in degrees)
        self._center_lon: float = 108.0
        self._center_lat: float = 33.0
        self._span_lon: float = 68.0
        self._drag_last: tuple[int, int] | None = None
        self._fit_initial_view()

        self.bind("<Configure>", lambda _e: self.redraw(fast=False))
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Double-Button-1>", lambda _e: (self._fit_initial_view(), self.redraw(fast=False)))
        self.bind("<Button-3>", self._on_right_click)

    def _fit_initial_view(self):
        if self._points:
            lats = [p[1] for p in self._points]
            lons = [p[2] for p in self._points]
            self._center_lat = (min(lats) + max(lats)) / 2.0
            self._center_lon = (min(lons) + max(lons)) / 2.0
            span_lo = max(max(lons) - min(lons), 0.25)
            span_la = max(max(lats) - min(lats), 0.25)
            self._span_lon = max(0.6, min(220.0, max(span_lo, span_la * 1.4) * 2.2))
        else:
            # 默认居中中国/东亚视野
            self._center_lon = 108.0
            self._center_lat = 33.0
            self._span_lon = 68.0

    def set_selected_frame(self, fno: int | None, center_on_pin: bool = False):
        self._selected_fno = fno
        if center_on_pin and fno is not None:
            for p_fno, la, lo in self._points:
                if p_fno == fno:
                    self._center_lat = la
                    self._center_lon = lo
                    if self._span_lon > 16.0:
                        self._span_lon = 8.0
                    break
        self.redraw(fast=False)

    def _geo_to_px(self, lon: float, lat: float, w: int, h: int) -> tuple[float, float]:
        """等距圆柱投影（Plate Carrée）：经度与纬度严格等比线性映射到平面世界底图。"""
        px_per_deg = w / max(1e-5, self._span_lon)
        x = w / 2.0 + (lon - self._center_lon) * px_per_deg
        y = h / 2.0 - (lat - self._center_lat) * px_per_deg
        return x, y

    def _px_to_geo(self, x: float, y: float, w: int, h: int) -> tuple[float, float]:
        px_per_deg = w / max(1e-5, self._span_lon)
        lon = self._center_lon + (x - w / 2.0) / px_per_deg
        lat = self._center_lat - (y - h / 2.0) / px_per_deg
        return max(-180.0, min(180.0, lon)), max(-85.0, min(85.0, lat))

    def _clamp_center(self, w: int, h: int):
        half_lo = self._span_lon / 2.0
        half_la = (self._span_lon * (h / max(1.0, float(w)))) / 2.0
        if half_lo >= 180.0:
            self._center_lon = 0.0
        else:
            self._center_lon = max(-180.0 + half_lo, min(180.0 - half_lo, self._center_lon))
        if half_la >= 90.0:
            self._center_lat = 0.0
        else:
            self._center_lat = max(-90.0 + half_la, min(90.0 - half_la, self._center_lat))

    def _schedule_hq(self):
        if self._hq_job is not None:
            try:
                self.after_cancel(self._hq_job)
            except Exception:
                pass
        self._hq_job = self.after(90, lambda: self.redraw(fast=False) if self.winfo_exists() else None)

    def _on_wheel(self, event):
        w = max(100, self.winfo_width())
        h = max(100, self.winfo_height())
        anchor_lon, anchor_lat = self._px_to_geo(event.x, event.y, w, h)
        factor = 0.78 if event.delta > 0 else 1.28
        new_span = max(0.02, min(360.0, self._span_lon * factor))
        ratio = new_span / max(1e-6, self._span_lon)
        self._span_lon = new_span
        self._center_lon = anchor_lon - (anchor_lon - self._center_lon) * ratio
        self._center_lat = anchor_lat - (anchor_lat - self._center_lat) * ratio
        self._clamp_center(w, h)
        self.redraw(fast=True)
        self._schedule_hq()
        return "break"

    def _on_press(self, event):
        self._drag_last = (event.x, event.y)

    def _on_drag(self, event):
        if self._drag_last is None:
            return
        dx = event.x - self._drag_last[0]
        dy = event.y - self._drag_last[1]
        self._drag_last = (event.x, event.y)
        w = max(100, self.winfo_width())
        h = max(100, self.winfo_height())
        px_per_deg = w / max(1e-5, self._span_lon)
        self._center_lon -= dx / px_per_deg
        self._center_lat += dy / px_per_deg
        self._clamp_center(w, h)
        self.redraw(fast=True)

    def _on_release(self, _event):
        if self._drag_last is not None:
            self._drag_last = None
            self._schedule_hq()

    def _on_right_click(self, event):
        if not self._on_pick_coord:
            return
        w = max(100, self.winfo_width())
        h = max(100, self.winfo_height())
        lon, lat = self._px_to_geo(event.x, event.y, w, h)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(
            label=f"将此坐标 ({lat:.5f}, {lon:.5f}) 设为当前选中帧 GPS",
            command=lambda la=lat, lo=lon: self._on_pick_coord(la, lo),
        )
        menu.add_separator()
        menu.add_command(label="重置地图视野", command=lambda: (self._fit_initial_view(), self.redraw(fast=False)))
        menu.tk_popup(event.x_root, event.y_root)

    @staticmethod
    def _nice_grid_step(span: float) -> float:
        raw = span / 5.0
        for step in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0, 45.0, 60.0):
            if raw <= step:
                return step
        return 60.0

    def redraw(self, fast: bool = False):
        if not self.winfo_exists():
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if w < 40 or h < 40:
            return
        self._clamp_center(w, h)
        self.delete("all")

        # 1. 绘制 Natural Earth II 平面世界底图（按当前视口精确裁剪 + 重采样，毫秒级零抖动）
        self.create_rectangle(0, 0, w, h, fill="#7AA5C9", outline="")
        if self._base_map is not None:
            iw, ih = self._base_map.size
            lon_l, lat_t = self._px_to_geo(0, 0, w, h)
            lon_r, lat_b = self._px_to_geo(w, h, w, h)
            # 映射到原图像素坐标
            fx0 = (lon_l + 180.0) / 360.0 * iw
            fx1 = (lon_r + 180.0) / 360.0 * iw
            fy0 = (90.0 - lat_t) / 180.0 * ih
            fy1 = (90.0 - lat_b) / 180.0 * ih
            cx0 = max(0, int(math.floor(fx0)))
            cy0 = max(0, int(math.floor(fy0)))
            cx1 = min(iw, int(math.ceil(fx1)))
            cy1 = min(ih, int(math.ceil(fy1)))
            if cx1 > cx0 and cy1 > cy0:
                crop = self._base_map.crop((cx0, cy0, cx1, cy1))
                # 计算裁剪块在画布上的精确放置区域
                deg_per_px_x = 360.0 / iw
                deg_per_px_y = 180.0 / ih
                crop_lon0 = cx0 * deg_per_px_x - 180.0
                crop_lon1 = cx1 * deg_per_px_x - 180.0
                crop_lat0 = 90.0 - cy0 * deg_per_px_y
                crop_lat1 = 90.0 - cy1 * deg_per_px_y
                dx0, dy0 = self._geo_to_px(crop_lon0, crop_lat0, w, h)
                dx1, dy1 = self._geo_to_px(crop_lon1, crop_lat1, w, h)
                tw = max(1, int(round(dx1 - dx0)))
                th = max(1, int(round(dy1 - dy0)))
                resamp = Image.Resampling.BILINEAR if fast else Image.Resampling.LANCZOS
                disp = crop.resize((tw, th), resamp)
                self._tk_map_ref = ImageTk.PhotoImage(disp)
                self.create_image(int(round(dx0)), int(round(dy0)), anchor="nw", image=self._tk_map_ref)

        # 2. 轻柔经纬网与刻度
        lon_l, lat_t = self._px_to_geo(0, 0, w, h)
        lon_r, lat_b = self._px_to_geo(w, h, w, h)
        step = self._nice_grid_step(self._span_lon)
        dec = 2 if step < 0.5 else (1 if step < 2.0 else 0)

        lo = math.floor(lon_l / step) * step
        while lo <= lon_r + step:
            gx, _ = self._geo_to_px(lo, self._center_lat, w, h)
            if 0 <= gx <= w:
                self.create_line(gx, 0, gx, h, fill="#FFFFFF", stipple="gray25")
                self.create_text(gx + 3, h - self._px(8), anchor="sw", text=f"{lo:.{dec}f}°", font=("Consolas", 8), fill="#1F3244")
            lo += step

        la = math.floor(lat_b / step) * step
        while la <= lat_t + step:
            _, gy = self._geo_to_px(self._center_lon, la, w, h)
            if 0 <= gy <= h:
                self.create_line(0, gy, w, gy, fill="#FFFFFF", stipple="gray25")
                self.create_text(self._px(6), gy - 2, anchor="sw", text=f"{la:.{dec}f}°", font=("Consolas", 8), fill="#1F3244")
            la += step

        # 3. 主要城市参考标注（带浅白描边，地形图上清晰可读）
        if self._span_lon <= 140.0:
            for clo, cla, cname in _MAJOR_CITIES:
                cx, cy = self._geo_to_px(clo, cla, w, h)
                if 16 <= cx <= w - 16 and 36 <= cy <= h - 18:
                    self.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill="#2A3846", outline="#FFFFFF", width=1)
                    self.create_text(cx + 6, cy + 1, anchor="w", text=cname, font=self._font(8), fill="#FFFFFF")
                    self.create_text(cx + 5, cy, anchor="w", text=cname, font=self._font(8), fill="#263340")

        # 4. 整卷拍摄轨迹连线 + 帧号图钉
        pts_xy = [(fno, la, lo, *self._geo_to_px(lo, la, w, h)) for fno, la, lo in self._points]
        if len(pts_xy) >= 2:
            flat: list[float] = []
            for _, _, _, px, py in pts_xy:
                flat.extend((px, py))
            self.create_line(*flat, fill="#FFFFFF", width=4)
            self.create_line(*flat, fill="#1D5D96", width=2)

        r_pin = self._px(7)
        for fno, _la, _lo, px, py in pts_xy:
            is_sel = (self._selected_fno == fno)
            rr = r_pin + (2 if is_sel else 0)
            fill_c = "#D93A2B" if is_sel else "#1E629C"
            tag = f"pin_{fno}"
            self.create_oval(px - rr, py - rr, px + rr, py + rr, fill=fill_c, outline="#FFFFFF", width=2, tags=(tag,))
            self.create_text(px + 1, py - rr - self._px(7), text=f"#{fno:02d}", font=("Consolas", 9, "bold"), fill="#FFFFFF", tags=(tag,))
            self.create_text(px, py - rr - self._px(8), text=f"#{fno:02d}", font=("Consolas", 9, "bold"), fill=("#A81D12" if is_sel else "#133B5C"), tags=(tag,))
            if self._on_select_frame:
                self.tag_bind(tag, "<Button-1>", lambda _e, f=fno: self._on_select_frame(f))

        # 5. 顶部提示条
        info = f"本地世界底图（Natural Earth CC0 · 0ms 离线）· {len(self._points)} 个航点 · 滚轮缩放 / 拖拽 / 右键拾取"
        self.create_rectangle(self._px(8), self._px(8), w - self._px(8), self._px(30), fill="#F8FAFC", outline="#B5C6D6")
        self.create_text(self._px(14), self._px(19), anchor="w", text=info, font=self._font(8), fill="#33485C")
