# -*- coding: utf-8 -*-
"""
RollEase Desktop — 纯正 经典圆润银白拟物控件引擎（V0.1.0）。
提供与 经典 1:1 对应的圆润银白渐变压纹控件：
  - ClassicPillButton   : 圆角 5px 银白渐变微立体按钮（支持图标 + 文字、悬停天蓝柔光）
  - ClassicSectionHeader: 左侧目录树圆润金属银分组标题栏（圆角 6px、上亮下暗柔和渐变）
  - ClassicZoomSlider   : Classic 标志性沉孔圆槽 + 立体圆形银珠缩放滑块
  - make_classic_card   : 经典柔和 1px 灰边 + 顶缘微高光白色卡片容器
"""
from __future__ import annotations

import ctypes
import math
import os
import struct
import sys
import tempfile
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from i18n import tx as _i18n_tx


@dataclass(frozen=True)
class DesktopSkin:
    id: str
    title: str
    is_dark: bool
    bg: str              # 右侧相册中性浅灰底 (#EFEFEF)
    sidebar_bg: str      # 左侧目录树纯浅灰 (#F5F5F5)
    chrome_bg: str       # 顶/底工具条银灰 (#ECEDF0)
    surface: str         # 卡片/托盘纯白 (#FFFFFF)
    surface_alt: str     # 次级浅灰 (#E6E8EC)
    border: str          # 经典 1px 银灰描边 (#BFC5CE)
    specular: str        # 顶缘纯白高光 (#FFFFFF)
    text: str            # 主深灰文字 (#22262C)
    muted: str           # 次级说明灰 (#646C78)
    accent: str          # Classic 天蓝强调 (#4A89DC)
    accent_text: str     # 强调字色 (#FFFFFF)
    accent_soft: str     # 选中态浅天蓝 (#DCEAF9)
    led: str             # 状态绿 (#37A854)


CLASSIC_SKIN = DesktopSkin(
    id="classic_classic",
    title="经典 · 经典银白相册",
    is_dark=False,
    bg="#FFFFFF",               # 官方 经典 实机库画布纯白底
    sidebar_bg="#F3F3F3",       # 官方 经典 constants.ui: alist_bgcolor=0xFFF3F3F3
    chrome_bg="#ECEEEF",
    surface="#FFFFFF",
    surface_alt="#F4F5F7",
    border="#C4C9D1",
    specular="#FFFFFF",
    text="#22262C",
    muted="#646C78",
    accent="#25648B",           # 官方 经典 constants.ui: alist_selcolor_win=0xFF25648B
    accent_text="#FFFFFF",
    accent_soft="#83A7BD",      # 官方 经典 constants.ui: alist_hicolor_win=0xFF83A7BD
    led="#37A854",
)

DESKTOP_SKINS: dict[str, DesktopSkin] = {
    "classic_classic": CLASSIC_SKIN,
}


def enable_windows_dpi_awareness() -> None:
    """在创建 tk.Tk() 之前开启 Windows Per-Monitor 高分屏 DPI 感知，彻底根治字体发虚发糊。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_windows_glass(window: tk.Misc, dark_mode: bool = False) -> None:
    """为 Windows 10/11 启用原生浅色/深色标题栏与现代圆角。"""
    if sys.platform != "win32":
        return
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dwmapi = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1 if dark_mode else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        corner_val = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_val), ctypes.sizeof(corner_val))
    except Exception:
        pass


def _lerp(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


_PILL_IMAGE_CACHE: dict[tuple, ImageTk.PhotoImage] = {}


def _render_rounded_pill(
    w: int,
    h: int,
    radius: int,
    top_rgb: tuple[int, int, int],
    bot_rgb: tuple[int, int, int],
    border_rgb: tuple[int, int, int],
    inner_rgb: tuple[int, int, int] = (255, 255, 255),
    bg_hex: str = "#ECEDF0",
) -> ImageTk.PhotoImage:
    """2× 超采样抗锯齿渲染 经典 瓷白→缎银两段式光泽按钮（带底部柔和投影与全局缓存）。"""
    cache_key = (w, h, radius, top_rgb, bot_rgb, border_rgb, inner_rgb, bg_hex)
    cached = _PILL_IMAGE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    s = 2
    W, H, R = max(24, w * s), max(16, h * s), radius * s
    bg_rgb = tuple(int(bg_hex.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    base = Image.new("RGBA", (W, H), (*bg_rgb, 255))

    # 底部 1px 柔和投影（经典 标志性悬浮微立体）
    sh = ImageDraw.Draw(base)
    sh.rounded_rectangle([2, 3, W - 2, H - 1], radius=R, fill=(208, 212, 218, 255))

    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    mid = int(H * 0.52)
    for y in range(H):
        if y < mid:
            col = _lerp(top_rgb, _lerp(top_rgb, bot_rgb, 0.24), y / max(1, mid - 1))
        else:
            col = _lerp(_lerp(top_rgb, bot_rgb, 0.56), bot_rgb, (y - mid) / max(1, H - mid - 1))
        gd.line([(0, y), (W, y)], fill=(*col, 255))

    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([1, 1, W - 2, H - 3], radius=R, fill=255)
    base.paste(grad, (0, 0), mask)

    bd = ImageDraw.Draw(base)
    bd.rounded_rectangle([1, 1, W - 2, H - 3], radius=R, outline=(*border_rgb, 255), width=2)
    bd.rounded_rectangle([3, 3, W - 4, H - 5], radius=max(2, R - 2), outline=(*inner_rgb, 225), width=2)

    out = base.resize((w, h), Image.Resampling.LANCZOS).convert("RGB")
    tk_im = ImageTk.PhotoImage(out)
    if len(_PILL_IMAGE_CACHE) > 256:
        _PILL_IMAGE_CACHE.clear()
    _PILL_IMAGE_CACHE[cache_key] = tk_im
    return tk_im


_EYEDROPPER_ICON_CACHE: dict[tuple[int, bool], ImageTk.PhotoImage] = {}
_EYEDROPPER_CURSOR_CACHE: dict[str, str] = {}


def _draw_ps_eyedropper_rgba(
    size_px: int,
    ink_rgba: tuple[int, int, int, int],
    tube_fill_rgba: tuple[int, int, int, int],
    halo_rgba: tuple[int, int, int, int] | None = None,
) -> Image.Image:
    """4× 超采样绘制 Photoshop 45° 倾斜经典吸管（左下玻璃吸嘴尖端 → 右上圆头橡胶捏球）。"""
    s = 4
    sz = max(12, int(size_px))
    W = sz * s
    im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    # 吸嘴尖端在左下 (0.09, 0.91)，沿 45° 向右上延伸
    ox, oy = W * 0.085, W * 0.915
    inv_sqrt2 = 1.0 / math.sqrt(2.0)
    ux, uy = inv_sqrt2, -inv_sqrt2
    nx, ny = inv_sqrt2, inv_sqrt2

    def _pt(along: float, perp: float) -> tuple[float, float]:
        return (ox + (along * ux + perp * nx) * W, oy + (along * uy + perp * ny) * W)

    # 关键几何轮廓：玻璃吸嘴 + 管身、横护翼挡圈、右上圆头胶球
    tube_poly = [
        _pt(0.00, -0.022),
        _pt(0.14, -0.072),
        _pt(0.58, -0.072),
        _pt(0.58, 0.072),
        _pt(0.14, 0.072),
        _pt(0.00, 0.022),
    ]
    collar_poly = [
        _pt(0.555, -0.172),
        _pt(0.675, -0.172),
        _pt(0.675, 0.172),
        _pt(0.555, 0.172),
    ]
    bulb_poly = [
        _pt(0.655, -0.105),
        _pt(0.865, -0.105),
        _pt(0.865, 0.105),
        _pt(0.655, 0.105),
    ]
    bulb_cx, bulb_cy = _pt(0.865, 0.0)
    bulb_r = 0.105 * W
    bulb_bbox = [bulb_cx - bulb_r, bulb_cy - bulb_r, bulb_cx + bulb_r, bulb_cy + bulb_r]

    # 光标模式下先铺一圈纯白外描边，保证在纯黑底片边框和纯白灯箱上都清晰锐利
    if halo_rgba is not None:
        hw = max(3, int(round(0.075 * W)))
        d.polygon(tube_poly, fill=halo_rgba, outline=halo_rgba)
        d.line(tube_poly + [tube_poly[0]], fill=halo_rgba, width=hw, joint="curve")
        d.polygon(collar_poly, fill=halo_rgba, outline=halo_rgba)
        d.line(collar_poly + [collar_poly[0]], fill=halo_rgba, width=hw, joint="curve")
        d.polygon(bulb_poly, fill=halo_rgba, outline=halo_rgba)
        d.line(bulb_poly + [bulb_poly[0]], fill=halo_rgba, width=hw, joint="curve")
        hr = bulb_r + hw * 0.52
        d.ellipse([bulb_cx - hr, bulb_cy - hr, bulb_cx + hr, bulb_cy + hr], fill=halo_rgba)

    # 填充玻璃管与左侧细高光
    d.polygon(tube_poly, fill=tube_fill_rgba)
    d.line([_pt(0.16, -0.028), _pt(0.53, -0.028)], fill=(255, 255, 255, 210), width=max(2, int(round(0.026 * W))))
    # 玻璃管描边 + 实心挡圈 + 实心捏球
    stroke_w = max(2, int(round(0.056 * W)))
    d.line(tube_poly + [tube_poly[0]], fill=ink_rgba, width=stroke_w, joint="curve")
    d.polygon(collar_poly, fill=ink_rgba)
    d.line(collar_poly + [collar_poly[0]], fill=ink_rgba, width=max(2, int(round(0.036 * W))), joint="curve")
    d.polygon(bulb_poly, fill=ink_rgba)
    d.ellipse(bulb_bbox, fill=ink_rgba)

    # 尖端留出 1 个极细采样针口（更像 PS 吸管尖）
    tip_r = max(1.0, 0.014 * W)
    tx, ty = _pt(0.0, 0.0)
    d.ellipse([tx - tip_r, ty - tip_r, tx + tip_r, ty + tip_r], fill=ink_rgba)

    return im.resize((sz, sz), Image.Resampling.LANCZOS)


def make_eyedropper_icon(size_px: int = 14, active: bool = False) -> ImageTk.PhotoImage:
    """生成用于「吸取片基 / 白平衡」按钮的 Photoshop 风格 45° 吸管图标（带缓存）。"""
    key = (max(12, int(size_px)), bool(active))
    cached = _EYEDROPPER_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    if active:
        ink = (255, 255, 255, 255)
        fill = (120, 175, 228, 170)
    else:
        ink = (30, 41, 59, 255)
        fill = (214, 232, 250, 200)
    tk_im = ImageTk.PhotoImage(_draw_ps_eyedropper_rgba(key[0], ink, fill, halo_rgba=None))
    _EYEDROPPER_ICON_CACHE[key] = tk_im
    return tk_im


def _to_ascii_path_str(p: Path) -> str | None:
    """确保传给 Windows Tcl/Tk `@cursor.cur` 的路径为纯 ASCII（规避 LoadCursorFromFileA 中文路径报错）。"""
    s = str(p)
    if s.isascii():
        return s
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = ctypes.windll.kernel32.GetShortPathNameW(s, buf, len(buf))
            if n > 0:
                short_s = buf.value
                if short_s.isascii():
                    return short_s
        except Exception:
            pass
    return None


def get_eyedropper_cursor_spec() -> str:
    """生成并缓存 32×32 原生 Win32 RGBA 吸管光标 (.cur)，热点精确对准左下吸嘴尖端 (2, 29)。"""
    cached = _EYEDROPPER_CURSOR_CACHE.get("default")
    if cached is not None:
        if cached == "crosshair":
            return cached
        cur_file = Path(cached[1:]) if cached.startswith("@") else None
        if cur_file is not None and cur_file.exists():
            return cached

    if sys.platform != "win32":
        _EYEDROPPER_CURSOR_CACHE["default"] = "crosshair"
        return "crosshair"

    try:
        sz = 32
        hot_x, hot_y = 2, 29
        im = _draw_ps_eyedropper_rgba(
            sz,
            ink_rgba=(15, 23, 42, 255),
            tube_fill_rgba=(236, 246, 255, 235),
            halo_rgba=(255, 255, 255, 248),
        )
        px = im.load()
        xor_bytes = bytearray()
        and_bytes = bytearray()
        for y in range(sz - 1, -1, -1):  # Win32 DIB 自底向上
            row_bits = 0
            for x in range(sz):
                r, g, b, a = px[x, y]
                xor_bytes += bytes((b, g, r, a))
                row_bits = (row_bits << 1) | (0 if a > 8 else 1)
            and_bytes += struct.pack(">I", row_bits)
        dib_data = (
            struct.pack("<IIIHHIIIIII", 40, sz, sz * 2, 1, 32, 0, len(xor_bytes) + len(and_bytes), 0, 0, 0, 0)
            + bytes(xor_bytes)
            + bytes(and_bytes)
        )
        cur_bytes = (
            struct.pack("<HHH", 0, 2, 1)
            + struct.pack("<BBBBHHII", sz, sz, 0, 0, hot_x, hot_y, len(dib_data), 22)
            + dib_data
        )

        # 优先写入纯 ASCII 临时目录，彻底避开 Tcl/Tk LoadCursorFromFileA 的中文路径 BUG
        candidates: list[Path] = []
        tmp_dir = Path(tempfile.gettempdir())
        if str(tmp_dir).isascii():
            candidates.append(tmp_dir)
        pub_dir = Path(os.environ.get("PUBLIC", "C:/Users/Public"))
        if str(pub_dir).isascii():
            candidates.append(pub_dir / "RollEaseTemp")
        candidates.append(tmp_dir)

        for d_cand in candidates:
            try:
                d_cand.mkdir(parents=True, exist_ok=True)
                target = d_cand / "rollease_ps_eyedropper_v2.cur"
                target.write_bytes(cur_bytes)
                ascii_p = _to_ascii_path_str(target)
                if ascii_p:
                    spec = "@" + ascii_p.replace("\\", "/")
                    _EYEDROPPER_CURSOR_CACHE["default"] = spec
                    return spec
            except Exception:
                continue
    except Exception:
        pass

    _EYEDROPPER_CURSOR_CACHE["default"] = "crosshair"
    return "crosshair"


class ClassicPillButton(tk.Canvas):
    """经典 标志性圆润银白渐变小方/胶囊按钮（支持 15px 图标 + 文字，悬停淡蓝高光）。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        icon: ImageTk.PhotoImage | None = None,
        command: Callable[[], None] | None = None,
        active: bool = False,
        variant: str = "silver",  # "silver" | "blue" | "green"
        width: int | None = None,
        height: int = 26,
        radius: int = 6,
        font: tuple = ("Microsoft YaHei UI", 8),
        parent_bg: str | None = None,
    ):
        bg = parent_bg or parent.cget("bg")
        text = _i18n_tx(text) if text else ""
        f_family = font[0] if len(font) > 0 else "Microsoft YaHei UI"
        f_size = font[1] if len(font) > 1 else 9
        f_weight = font[2] if len(font) > 2 else "normal"
        f_obj = tkfont.Font(family=f_family, size=f_size, weight=f_weight)
        linespace = f_obj.metrics("linespace")
        txt_w = f_obj.measure(text) if text else 0
        gap_px = max(5, int(linespace * 0.35)) if (icon and text) else 0
        ic_w = icon.width() if icon else 0
        pad_x = max(16, int(linespace * 0.90))
        calc_w = width if width is not None else max(38, txt_w + ic_w + gap_px + pad_x)
        calc_h = max(height, (icon.height() if icon else 0) + 12, linespace + 12)

        super().__init__(parent, width=calc_w, height=calc_h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._icon_ref = icon

        if variant == "green":
            # 克制沉稳的经典松石绿（仅用于底栏主操作，不刺眼）
            n_top, n_bot, n_bd = (92, 168, 108), (58, 134, 78), (44, 106, 62)
            h_top, h_bot, h_bd = (106, 182, 122), (68, 148, 88), (38, 96, 54)
            fg = "#FFFFFF"
        elif variant == "blue" or active:
            # 经典沉稳钢蓝（作为全软件统一主按钮色，取代泛滥的高饱和亮绿）
            n_top, n_bot, n_bd = (86, 140, 192), (52, 106, 160), (40, 84, 130)
            h_top, h_bot, h_bd = (100, 154, 206), (62, 118, 174), (34, 76, 122)
            fg = "#FFFFFF"
        else:
            n_top, n_bot, n_bd = (255, 255, 255), (213, 216, 223), (180, 185, 194)
            h_top, h_bot, h_bd = (252, 254, 255), (222, 232, 244), (132, 166, 204)
            fg = "#2A3038"

        p_top, p_bot, p_bd = (212, 220, 230), (232, 236, 242), (138, 152, 170)

        self._im_norm = _render_rounded_pill(calc_w, calc_h, radius, n_top, n_bot, n_bd, bg_hex=bg)
        self._im_hov = _render_rounded_pill(calc_w, calc_h, radius, h_top, h_bot, h_bd, bg_hex=bg)
        self._im_prs = _render_rounded_pill(calc_w, calc_h, radius, p_top, p_bot, p_bd, bg_hex=bg)

        self._bg_id = self.create_image(0, 0, anchor="nw", image=self._im_norm)
        self._icon_id: int | None = None
        cx = calc_w // 2
        cy = calc_h // 2
        if icon and text:
            total_w = ic_w + gap_px + txt_w
            x0 = max(10, (calc_w - total_w) // 2)
            self._icon_id = self.create_image(x0, cy, anchor="w", image=icon)
            self.create_text(x0 + ic_w + gap_px, cy, anchor="w", text=text, fill=fg, font=font)
        elif icon:
            self._icon_id = self.create_image(cx, cy, anchor="center", image=icon)
        else:
            self.create_text(cx, cy, anchor="center", text=text, fill=fg, font=font)

        self.bind("<Enter>", lambda _e: self.itemconfig(self._bg_id, image=self._im_hov))
        self.bind("<Leave>", lambda _e: self.itemconfig(self._bg_id, image=self._im_norm))
        self.bind("<ButtonPress-1>", lambda _e: self.itemconfig(self._bg_id, image=self._im_prs))
        self.bind("<ButtonRelease-1>", self._on_release)

    def set_icon(self, new_icon: ImageTk.PhotoImage):
        self._icon = new_icon
        if self._icon_id is not None:
            self.itemconfig(self._icon_id, image=new_icon)

    def _on_release(self, _e):
        self.itemconfig(self._bg_id, image=self._im_hov)
        if self._cmd:
            self._cmd()


class ClassicSectionHeader(tk.Canvas):
    """
    1:1 复刻 经典左侧全宽相连折叠标题栏：
    - 100% 贴边全宽相连（无左右悬空留白），顶部 1px 纯白高光 + 底部 1px 深灰细线
    - 柔和银灰立体渐变（#F5F6F8 → #DFDFE3）
    - 左侧标志性 16px 立体白银圆纽 + 翡翠绿三角箭头（展开 ▾ / 折叠 ▸），点击支持折叠/展开！
    """

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        collapsed: bool = False,
        on_toggle: Callable[[], None] | None = None,
        width: int = 212,
        height: int = 25,
    ):
        super().__init__(parent, width=width, height=height, bg="#EBECEF", highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._collapsed = collapsed
        self._on_toggle = on_toggle
        self._w_px = width
        self._h_px = height
        self._hover = False
        self._im_norm: ImageTk.PhotoImage | None = None
        self._im_hov: ImageTk.PhotoImage | None = None
        self._bg_id: int | None = None

        self._redraw()
        self.bind("<Configure>", self._on_resize)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", lambda _e: self._on_toggle() if self._on_toggle else None)

    def _on_resize(self, event):
        if event.width > 40 and event.width != self._w_px:
            self._w_px = event.width
            self._redraw()

    def _set_hover(self, state: bool):
        if self._hover == state:
            return
        self._hover = state
        if self._bg_id is not None and self._im_norm is not None and self._im_hov is not None:
            self.itemconfig(self._bg_id, image=self._im_hov if state else self._im_norm)

    def _render_bg(self, top_c: tuple[int, int, int], bot_c: tuple[int, int, int]) -> ImageTk.PhotoImage:
        w, h = max(80, self._w_px), self._h_px
        im = Image.new("RGB", (w, h), top_c)
        d = ImageDraw.Draw(im)
        for y in range(h):
            col = _lerp(top_c, bot_c, y / max(1, h - 1))
            d.line([(0, y), (w, y)], fill=col)
        d.line([(0, 0), (w, 0)], fill=(208, 211, 217))
        d.line([(0, 1), (w, 1)], fill=(252, 252, 253))
        d.line([(0, h - 1), (w, h - 1)], fill=(196, 200, 207))
        return ImageTk.PhotoImage(im)

    def _redraw(self):
        self.delete("all")
        h = self._h_px
        self._im_norm = self._render_bg((243, 244, 246), (231, 233, 236))
        self._im_hov = self._render_bg((247, 249, 251), (234, 238, 243))
        self._bg_id = self.create_image(0, 0, anchor="nw", image=self._im_hov if self._hover else self._im_norm)

        # 轻量级 经典 左侧小圆纽 + 翡翠绿三角
        cx, cy = 13, h // 2
        r = 6
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#F7F8FA", outline="#B5BAC3", width=1)
        if self._collapsed:
            self.create_polygon(cx - 2, cy - 3, cx + 3, cy, cx - 2, cy + 3, fill="#458B3B", outline="")
        else:
            self.create_polygon(cx - 3, cy - 2, cx + 3, cy - 2, cx, cy + 3, fill="#458B3B", outline="")

        self.create_text(25, cy, anchor="w", text=self._text, font=("Microsoft YaHei UI", 9, "bold"), fill="#3A4048")


class ClassicSegmentedBar(tk.Canvas):
    """
    1:1 复刻 经典 顶部相连分段按钮组（外侧圆角 6px，内部共享 1px 细分割线，选中态沉孔淡天蓝）。
    items: list of (key, label, icon_or_None, is_active, callback)
    """

    def __init__(
        self,
        parent: tk.Misc,
        items: list[tuple[str, str, ImageTk.PhotoImage | None, bool, Callable[[], None]]],
        height: int = 32,
        radius: int = 6,
        font: tuple = ("Microsoft YaHei UI", 9),
        parent_bg: str = "#ECEDF0",
    ):
        f_family = font[0] if len(font) > 0 else "Microsoft YaHei UI"
        f_size = font[1] if len(font) > 1 else 9
        f_obj = tkfont.Font(family=f_family, size=f_size, weight="bold")

        self._items = items
        self._font = font
        self._radius = radius
        self._parent_bg = parent_bg
        self._hover_idx: int = -1
        self._icon_refs = [ic for _, _, ic, _, _ in items if ic is not None]

        # 计算每一段的精确 DPI 宽度（与 ClassicPillButton 使用统一等比内边距与行高）
        items = [(k, _i18n_tx(label) if label else "", ic, act, cb) for k, label, ic, act, cb in items]
        self._items = items
        linespace = f_obj.metrics("linespace")
        seg_gap = max(4, int(linespace * 0.30))
        seg_pad = max(16, int(linespace * 0.88))
        self._segs: list[tuple[int, int]] = []
        cur_x = 0
        max_ic_h = 0
        for _, label, ic, _, _ in items:
            tw = f_obj.measure(label) if label else 0
            iw = ic.width() if ic else 0
            if ic:
                max_ic_h = max(max_ic_h, ic.height())
            gap = seg_gap if (ic and label) else 0
            sw = max(34, tw + iw + gap + seg_pad)
            self._segs.append((cur_x, cur_x + sw))
            cur_x += sw

        self._w_px = max(40, cur_x)
        self._h_px = max(height, max_ic_h + 12, linespace + 12)
        super().__init__(parent, width=self._w_px, height=self._h_px, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._bg_cache: dict[int, ImageTk.PhotoImage] = {}
        self._bg_id: int | None = None

        self._init_draw()
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(-1))
        self.bind("<ButtonRelease-1>", self._on_click)

    def _hit_index(self, x: int) -> int:
        for i, (x0, x1) in enumerate(self._segs):
            if x0 <= x < x1:
                return i
        return -1

    def _set_hover(self, idx: int):
        if idx != self._hover_idx:
            self._hover_idx = idx
            if self._bg_id is not None:
                self.itemconfig(self._bg_id, image=self._get_bg_for_hover(idx))

    def _on_motion(self, event):
        self._set_hover(self._hit_index(event.x))

    def _on_click(self, event):
        idx = self._hit_index(event.x)
        if 0 <= idx < len(self._items):
            cb = self._items[idx][4]
            if cb:
                cb()

    def set_active_key(self, key: str):
        """原地切换激活分段（零销毁、零闪烁）。"""
        changed = False
        new_items = []
        for k, label, ic, act, cb in self._items:
            want = (k == key)
            if want != act:
                changed = True
            new_items.append((k, label, ic, want, cb))
        if not changed:
            return
        self._items = new_items
        self._bg_cache.clear()
        self._init_draw()

    def _get_bg_for_hover(self, hover_idx: int) -> ImageTk.PhotoImage:
        cached = self._bg_cache.get(hover_idx)
        if cached is not None:
            return cached
        s = 2
        W, H, R = self._w_px * s, self._h_px * s, self._radius * s
        bg_rgb = tuple(int(self._parent_bg.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
        base = Image.new("RGBA", (W, H), (*bg_rgb, 255))
        grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)

        for i, (x0, x1) in enumerate(self._segs):
            active = self._items[i][3]
            hovered = (i == hover_idx)
            sx0, sx1 = x0 * s, x1 * s
            if active:
                # 1:1 经典 沉孔钢蓝按下态（带顶部内阴影）
                t_col, b_col = (148, 174, 196), (186, 206, 222)
                for y in range(H):
                    col = _lerp(t_col, b_col, y / max(1, H - 1))
                    gd.line([(sx0, y), (sx1, y)], fill=(*col, 255))
                gd.line([(sx0, 2), (sx1, 2)], fill=(116, 142, 166, 255), width=2)
            else:
                if hovered:
                    t_col, b_col = (254, 255, 255), (224, 234, 246)
                else:
                    t_col, b_col = (255, 255, 255), (214, 218, 224)
                mid = int(H * 0.52)
                for y in range(H):
                    if y < mid:
                        col = _lerp(t_col, _lerp(t_col, b_col, 0.22), y / max(1, mid - 1))
                    else:
                        col = _lerp(_lerp(t_col, b_col, 0.55), b_col, (y - mid) / max(1, H - mid - 1))
                    gd.line([(sx0, y), (sx1, y)], fill=(*col, 255))
            if i > 0:
                gd.line([(sx0, 2), (sx0, H - 3)], fill=(182, 187, 196, 255), width=2)

        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([1, 1, W - 2, H - 3], radius=R, fill=255)
        sh = ImageDraw.Draw(base)
        sh.rounded_rectangle([2, 3, W - 2, H - 1], radius=R, fill=(210, 214, 220, 255))
        base.paste(grad, (0, 0), mask)

        bd = ImageDraw.Draw(base)
        bd.rounded_rectangle([1, 1, W - 2, H - 3], radius=R, outline=(176, 182, 192, 255), width=2)
        bd.rounded_rectangle([3, 3, W - 4, H - 5], radius=max(2, R - 2), outline=(255, 255, 255, 210), width=2)

        im = ImageTk.PhotoImage(base.resize((self._w_px, self._h_px), Image.Resampling.LANCZOS).convert("RGB"))
        self._bg_cache[hover_idx] = im
        return im

    def _init_draw(self):
        self.delete("all")
        self._bg_id = self.create_image(0, 0, anchor="nw", image=self._get_bg_for_hover(-1))

        cy = self._h_px // 2
        for i, (x0, x1) in enumerate(self._segs):
            _, label, ic, active, _ = self._items[i]
            sw = x1 - x0
            fg = "#FFFFFF" if active else "#2C323B"
            f_use = (self._font[0], self._font[1], "bold") if active else self._font
            if ic and label:
                f_obj = tkfont.Font(family=f_use[0], size=f_use[1], weight=f_use[2] if len(f_use) > 2 else "normal")
                tw = f_obj.measure(label)
                tot = ic.width() + 5 + tw
                px = x0 + max(8, (sw - tot) // 2)
                self.create_image(px, cy, anchor="w", image=ic)
                self.create_text(px + ic.width() + 5, cy, anchor="w", text=label, fill=fg, font=f_use)
            elif ic:
                self.create_image(x0 + sw // 2, cy, anchor="center", image=ic)
            else:
                self.create_text(x0 + sw // 2, cy, anchor="center", text=label, fill=fg, font=f_use)


def make_classic_sunken_pane(parent: tk.Misc, inner_bg: str = "#F3F3F3") -> tuple[tk.Frame, tk.Frame]:
    """
    经典 经典沉孔立体面板框架（外层 1px 柔和灰框 + 内层 1px 顶部/左侧微妙内阴影 + 纯净内底）。
    返回 (outer_frame, inner_frame)。
    """
    outer = tk.Frame(parent, bg="#AEB3BC", padx=1, pady=1)
    shadow = tk.Frame(outer, bg="#DFE2E7", padx=1, pady=1)
    shadow.pack(fill="both", expand=True)
    inner = tk.Frame(shadow, bg=inner_bg)
    inner.pack(fill="both", expand=True)
    return outer, inner


class ClassicZoomSlider(tk.Canvas):
    """1:1 复刻 经典 冰蓝沉孔滑槽 + 3D 竖椭圆瓷白压纹滑块（带居中刻槽与柔和投影）。"""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.IntVar,
        min_val: int = 0,
        max_val: int = 100,
        width: int = 148,
        height: int = 26,
        command: Callable[[int], None] | None = None,
        on_release: Callable[[int], None] | None = None,
        parent_bg: str = "#ECEEEF",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._var = variable
        self._min = min_val
        self._max = max_val
        self._w_px = width
        self._h_px = height
        self._cmd = command
        self._on_release_cb = on_release
        self._hover = False
        self._pad = 10
        self._bg_hex = parent_bg
        self._track_im: ImageTk.PhotoImage | None = None
        self._thumb_norm: ImageTk.PhotoImage | None = None
        self._thumb_hov: ImageTk.PhotoImage | None = None
        self._thumb_id: int | None = None

        self._build_assets()
        self._init_draw()
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _build_assets(self):
        s = 2
        w, h = self._w_px, self._h_px
        W, H = w * s, h * s
        bg_rgb = tuple(int(self._bg_hex.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))

        # 1. 冰蓝沉孔滑槽（2× 超采样 + 两端白色细刻度）
        tr = Image.new("RGBA", (W, H), (*bg_rgb, 255))
        td = ImageDraw.Draw(tr)
        x0, x1 = (self._pad - 4) * s, (w - self._pad + 4) * s
        ty0, ty1 = H // 2 - 9, H // 2 + 9
        # 外缘底部白色高光 + 上部沉孔阴影
        td.rounded_rectangle([x0, ty0 + 2, x1, ty1 + 2], radius=9, fill=(255, 255, 255, 230))
        td.rounded_rectangle([x0, ty0, x1, ty1], radius=9, fill=(176, 190, 210, 255))
        # 冰蓝内部渐变槽
        for y in range(ty0 + 2, ty1 - 1):
            t = (y - (ty0 + 2)) / max(1, (ty1 - ty0 - 4))
            col = _lerp((202, 215, 232), (235, 241, 248), t)
            td.line([(x0 + 4, y), (x1 - 4, y)], fill=(*col, 255))
        # 居中细亮线 + 两端白色竖向刻度
        td.line([(x0 + 8, H // 2), (x1 - 8, H // 2)], fill=(250, 252, 255, 220), width=2)
        td.line([(x0 + 10, ty0 + 4), (x0 + 10, ty1 - 4)], fill=(255, 255, 255, 245), width=2)
        td.line([(x1 - 10, ty0 + 4), (x1 - 10, ty1 - 4)], fill=(255, 255, 255, 245), width=2)
        self._track_im = ImageTk.PhotoImage(tr.resize((w, h), Image.Resampling.LANCZOS).convert("RGB"))

        # 2. 经典 经典竖椭圆瓷白滑块（13×21，带柔和底阴影 + 居中竖刻槽）
        def _make_thumb(hovered: bool) -> ImageTk.PhotoImage:
            tw, th = 16, 24
            TW, TH = tw * s, th * s
            im = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            # 柔和投影
            d.rounded_rectangle([4, 5, TW - 4, TH - 1], radius=12, fill=(140, 148, 160, 110))
            # 胶囊主体
            body = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
            bd = ImageDraw.Draw(body)
            top_c = (255, 255, 255) if not hovered else (246, 251, 255)
            bot_c = (212, 216, 223) if not hovered else (206, 224, 244)
            for y in range(2, TH - 4):
                col = _lerp(top_c, bot_c, (y - 2) / max(1, TH - 7))
                bd.line([(3, y), (TW - 4, y)], fill=(*col, 255))
            msk = Image.new("L", (TW, TH), 0)
            ImageDraw.Draw(msk).rounded_rectangle([3, 2, TW - 4, TH - 4], radius=12, fill=255)
            im.paste(body, (0, 0), msk)
            bd_col = (118, 154, 192, 255) if hovered else (154, 161, 172, 255)
            d.rounded_rectangle([3, 2, TW - 4, TH - 4], radius=12, outline=bd_col, width=2)
            d.rounded_rectangle([5, 4, TW - 6, TH - 6], radius=10, outline=(255, 255, 255, 230), width=2)
            # 居中垂直刻槽（暗线 + 亮高光线）
            cx = TW // 2
            d.line([(cx - 1, 10), (cx - 1, TH - 12)], fill=(156, 162, 172, 235), width=2)
            d.line([(cx + 1, 10), (cx + 1, TH - 12)], fill=(255, 255, 255, 220), width=2)
            return ImageTk.PhotoImage(im.resize((tw, th), Image.Resampling.LANCZOS))

        self._thumb_norm = _make_thumb(False)
        self._thumb_hov = _make_thumb(True)

    def _thumb_x(self) -> int:
        x0, x1 = self._pad, self._w_px - self._pad
        val = max(self._min, min(self._max, int(self._var.get())))
        ratio = (val - self._min) / max(1, (self._max - self._min))
        return int(x0 + ratio * (x1 - x0))

    def _init_draw(self):
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._track_im)
        self._thumb_id = self.create_image(self._thumb_x(), self._h_px // 2, anchor="center", image=self._thumb_norm)

    def _set_hover(self, state: bool):
        if self._hover == state:
            return
        self._hover = state
        if self._thumb_id is not None:
            self.itemconfig(self._thumb_id, image=self._thumb_hov if state else self._thumb_norm)

    def _on_drag(self, event):
        x = max(self._pad, min(self._w_px - self._pad, event.x))
        ratio = (x - self._pad) / max(1, (self._w_px - 2 * self._pad))
        val = int(round(self._min + ratio * (self._max - self._min)))
        if val != self._var.get():
            self._var.set(val)
            if self._thumb_id is not None:
                self.coords(self._thumb_id, self._thumb_x(), self._h_px // 2)
            if self._cmd:
                self._cmd(val)

    def _on_release(self, _event):
        if self._on_release_cb:
            self._on_release_cb(int(self._var.get()))


class ClassicParamSlider(tk.Canvas):
    """通用拟物浮点参数滑块（冰蓝沉孔槽 + 立体瓷白圆珠，支持双击复位、零闪烁平滑拖动）。"""

    def __init__(
        self,
        parent: tk.Misc,
        from_: float,
        to: float,
        value: float,
        default_val: float | None = None,
        resolution: float = 0.01,
        height: int = 22,
        command: Callable[[float], None] | None = None,
        on_release: Callable[[float], None] | None = None,
        parent_bg: str = "#FFFFFF",
    ):
        super().__init__(parent, width=140, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._min = float(from_)
        self._max = float(to)
        self._res = max(1e-6, float(resolution))
        self._val = float(value)
        self._default = float(value if default_val is None else default_val)
        self._h_px = max(18, int(height))
        self._w_px = 140
        self._pad = 9
        self._bg_hex = parent_bg
        self._cmd = command
        self._on_release_cb = on_release
        self._hover = False
        self._dragging = False
        self._track_im: ImageTk.PhotoImage | None = None
        self._thumb_norm: ImageTk.PhotoImage | None = None
        self._thumb_hov: ImageTk.PhotoImage | None = None
        self._track_id: int | None = None
        self._thumb_id: int | None = None
        self._fill_id: int | None = None
        self._build_thumbs()
        self._redraw_track()

        self.bind("<Configure>", self._on_resize)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Double-Button-1>", self._on_double_click)

    def _build_thumbs(self):
        s = 2
        d_px = min(16, self._h_px - 4)
        D = d_px * s

        def _make_knob(hovered: bool) -> ImageTk.PhotoImage:
            im = Image.new("RGBA", (D + 4, D + 4), (0, 0, 0, 0))
            dr = ImageDraw.Draw(im)
            dr.ellipse([2, 3, D + 1, D + 2], fill=(120, 132, 148, 105))
            body = Image.new("RGBA", (D + 4, D + 4), (0, 0, 0, 0))
            bd = ImageDraw.Draw(body)
            top_c = (255, 255, 255) if not hovered else (244, 251, 255)
            bot_c = (206, 214, 224) if not hovered else (194, 218, 242)
            for y in range(2, D + 2):
                col = _lerp(top_c, bot_c, (y - 2) / max(1, D - 1))
                bd.line([(2, y), (D + 2, y)], fill=(*col, 255))
            msk = Image.new("L", (D + 4, D + 4), 0)
            ImageDraw.Draw(msk).ellipse([2, 1, D + 1, D], fill=255)
            im.paste(body, (0, 0), msk)
            bd_col = (96, 140, 186, 255) if hovered else (146, 156, 170, 255)
            dr.ellipse([2, 1, D + 1, D], outline=bd_col, width=2)
            dr.ellipse([5, 3, D - 2, D // 2 + 2], fill=(255, 255, 255, 165))
            return ImageTk.PhotoImage(im.resize((d_px + 2, d_px + 2), Image.Resampling.LANCZOS))

        self._thumb_norm = _make_knob(False)
        self._thumb_hov = _make_knob(True)

    def _on_resize(self, event):
        nw = max(48, int(event.width))
        if nw != self._w_px:
            self._w_px = nw
            self._redraw_track()

    def _val_to_x(self, v: float) -> int:
        x0, x1 = self._pad, max(self._pad + 4, self._w_px - self._pad)
        ratio = (v - self._min) / max(1e-9, (self._max - self._min))
        ratio = max(0.0, min(1.0, ratio))
        return int(round(x0 + ratio * (x1 - x0)))

    def _redraw_track(self):
        s = 2
        w, h = self._w_px, self._h_px
        W, H = w * s, h * s
        hx = self._bg_hex.lstrip("#")
        bg_rgb = tuple(int(hx[i : i + 2], 16) for i in (0, 2, 4))
        tr = Image.new("RGBA", (W, H), (*bg_rgb, 255))
        td = ImageDraw.Draw(tr)
        x0, x1 = (self._pad - 3) * s, (w - self._pad + 3) * s
        cy = H // 2
        ty0, ty1 = cy - 6, cy + 6
        td.rounded_rectangle([x0, ty0 + 2, x1, ty1 + 2], radius=6, fill=(255, 255, 255, 235))
        td.rounded_rectangle([x0, ty0, x1, ty1], radius=6, fill=(178, 190, 206, 255))
        for y in range(ty0 + 2, ty1 - 1):
            t = (y - (ty0 + 2)) / max(1, (ty1 - ty0 - 4))
            col = _lerp((204, 216, 232), (236, 242, 249), t)
            td.line([(x0 + 3, y), (x1 - 3, y)], fill=(*col, 255))
        # 中性零点刻度（若范围跨 0 或默认在中间）
        if self._min < self._default < self._max:
            dx = self._val_to_x(self._default) * s
            td.line([(dx, ty0 - 3), (dx, ty1 + 3)], fill=(156, 168, 184, 190), width=2)
        self._track_im = ImageTk.PhotoImage(tr.resize((w, h), Image.Resampling.LANCZOS).convert("RGB"))

        self.delete("all")
        self._track_id = self.create_image(0, 0, anchor="nw", image=self._track_im)
        cx = self._val_to_x(self._val)
        ox = self._val_to_x(self._default) if (self._min < self._default < self._max) else self._pad
        self._fill_id = self.create_rectangle(
            min(ox, cx), h // 2 - 2, max(ox, cx), h // 2 + 2,
            fill="#5E95C8", outline="",
        )
        self._thumb_id = self.create_image(cx, h // 2, anchor="center", image=self._thumb_hov if self._hover else self._thumb_norm)

    def _update_thumb_pos(self):
        cx = self._val_to_x(self._val)
        ox = self._val_to_x(self._default) if (self._min < self._default < self._max) else self._pad
        if self._fill_id is not None:
            self.coords(self._fill_id, min(ox, cx), self._h_px // 2 - 2, max(ox, cx), self._h_px // 2 + 2)
        if self._thumb_id is not None:
            self.coords(self._thumb_id, cx, self._h_px // 2)

    def set_value(self, val: float):
        nv = max(self._min, min(self._max, float(val)))
        self._val = nv
        self._update_thumb_pos()

    def get_value(self) -> float:
        return self._val

    def _set_hover(self, st: bool):
        if self._hover == st:
            return
        self._hover = st
        if self._thumb_id is not None:
            self.itemconfig(self._thumb_id, image=self._thumb_hov if st else self._thumb_norm)

    def _apply_x(self, ex: int):
        x0, x1 = self._pad, max(self._pad + 4, self._w_px - self._pad)
        ratio = max(0.0, min(1.0, (ex - x0) / float(x1 - x0)))
        raw_v = self._min + ratio * (self._max - self._min)
        steps = round((raw_v - self._min) / self._res)
        nv = max(self._min, min(self._max, self._min + steps * self._res))
        if abs(nv - self._val) >= self._res * 0.45:
            self._val = nv
            self._update_thumb_pos()
            if self._cmd:
                self._cmd(nv)

    def _on_press(self, event):
        self._dragging = True
        self._apply_x(event.x)

    def _on_motion(self, event):
        if self._dragging:
            self._apply_x(event.x)

    def _on_release(self, _event):
        if self._dragging:
            self._dragging = False
            if self._on_release_cb:
                self._on_release_cb(self._val)

    def _on_double_click(self, _event):
        self._val = self._default
        self._update_thumb_pos()
        if self._cmd:
            self._cmd(self._val)
        if self._on_release_cb:
            self._on_release_cb(self._val)


class ClassicProgressBar(tk.Canvas):
    """经典冰蓝玻璃光泽进度条（沉孔银灰外框 + 高光钢蓝液体填充，支持确定进度与循环动画）。"""

    def __init__(self, parent: tk.Misc, height: int = 18, maximum: float = 100.0, mode: str = "determinate", parent_bg: str = "#FFFFFF"):
        super().__init__(parent, width=260, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self._h_px = max(14, int(height))
        self._w_px = 260
        self._max = max(1e-6, float(maximum))
        self._val = 0.0
        self._mode = mode
        self._bg_hex = parent_bg
        self._anim_pos = 0.0
        self._anim_job: str | None = None
        self._im_ref: ImageTk.PhotoImage | None = None
        self.bind("<Configure>", self._on_resize)
        self._redraw()

    def _on_resize(self, e):
        nw = max(60, int(e.width))
        if nw != self._w_px:
            self._w_px = nw
            self._redraw()

    def set_value(self, val: float):
        self._val = max(0.0, min(self._max, float(val)))
        self._redraw()

    def start(self, interval_ms: int = 35):
        self.stop()
        def _tick():
            if not self.winfo_exists():
                return
            self._anim_pos = (self._anim_pos + 0.035) % 1.35
            self._redraw()
            self._anim_job = self.after(interval_ms, _tick)
        self._anim_job = self.after(interval_ms, _tick)

    def stop(self):
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

    def _redraw(self):
        w, h = self._w_px, self._h_px
        hx = self._bg_hex.lstrip("#")
        bg_rgb = tuple(int(hx[i : i + 2], 16) for i in (0, 2, 4))
        im = Image.new("RGB", (w, h), bg_rgb)
        d = ImageDraw.Draw(im)
        r = max(4, h // 2 - 1)
        # 沉孔灰蓝底槽
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=(224, 230, 238), outline=(168, 178, 192))
        for y in range(2, h - 2):
            t = (y - 2) / max(1, h - 5)
            col = _lerp((210, 218, 228), (240, 244, 249), t)
            d.line([(r, y), (w - r - 1, y)], fill=col)

        # 填充区间
        inner_w = max(1, w - 4)
        if self._mode == "indeterminate":
            seg_w = max(40, int(inner_w * 0.30))
            fx0 = int((self._anim_pos - 0.30) * inner_w) + 2
            fx1 = fx0 + seg_w
            fx0 = max(2, fx0)
            fx1 = min(w - 3, fx1)
        else:
            frac = max(0.0, min(1.0, self._val / self._max))
            fx0 = 2
            fx1 = 2 + int(round(inner_w * frac))

        if fx1 - fx0 >= 4:
            fill_im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            fd = ImageDraw.Draw(fill_im)
            mid = h // 2
            for y in range(2, h - 2):
                if y < mid:
                    col = _lerp((132, 188, 236), (78, 146, 208), (y - 2) / max(1, mid - 2))
                else:
                    col = _lerp((54, 122, 188), (88, 158, 218), (y - mid) / max(1, h - 3 - mid))
                fd.line([(fx0, y), (fx1, y)], fill=(*col, 255))
            fd.line([(fx0 + 2, 3), (fx1 - 2, 3)], fill=(225, 242, 255, 200))
            msk = Image.new("L", (w, h), 0)
            ImageDraw.Draw(msk).rounded_rectangle([fx0, 2, fx1, h - 3], radius=max(3, r - 2), fill=255)
            im.paste(fill_im, (0, 0), msk)

        self._im_ref = ImageTk.PhotoImage(im)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._im_ref)


class ClassicCheckToggle(tk.Canvas):
    """经典拟物光泽勾选框（替代原生 Win95 tk.Checkbutton，与银白玻璃界面浑然一体）。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        variable: tk.BooleanVar,
        command: Callable[[], None] | None = None,
        font: tuple = ("Microsoft YaHei UI", 8),
        fg: str = "#2C323B",
        parent_bg: str = "#FFFFFF",
    ):
        text = _i18n_tx(text) if text else ""
        f_obj = tkfont.Font(family=font[0], size=font[1], weight=font[2] if len(font) > 2 else "normal")
        tw = f_obj.measure(text)
        th = max(20, f_obj.metrics("linespace") + 4)
        super().__init__(parent, width=tw + 24, height=th, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._var = variable
        self._cmd = command
        self._font = font
        self._fg = fg
        self._h_px = th
        self._hover = False
        self._redraw()
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        try:
            self._var.trace_add("write", lambda *_: self._redraw() if self.winfo_exists() else None)
        except Exception:
            pass

    def _set_hover(self, st: bool):
        if self._hover != st:
            self._hover = st
            self._redraw()

    def _toggle(self, _e=None):
        self._var.set(not bool(self._var.get()))
        self._redraw()
        if self._cmd:
            self._cmd()

    def _redraw(self):
        self.delete("all")
        cy = self._h_px // 2
        checked = bool(self._var.get())
        x0, y0, x1, y1 = 2, cy - 7, 16, cy + 7
        if checked:
            self.create_rectangle(x0, y0, x1, y1, fill="#2F72A8", outline="#1F5380", width=1)
            self.create_line(x0 + 1, y0 + 1, x1 - 1, y0 + 1, fill="#7CB4E2")
            self.create_line(x0 + 3, cy, x0 + 6, cy + 4, x1 - 3, cy - 4, fill="#FFFFFF", width=2)
        else:
            bd = "#6E98C2" if self._hover else "#A6B0BE"
            self.create_rectangle(x0, y0, x1, y1, fill="#F7F9FC", outline=bd, width=1)
            self.create_line(x0 + 1, y0 + 1, x1 - 1, y0 + 1, fill="#FFFFFF")
        self.create_text(21, cy, anchor="w", text=self._text, font=self._font, fill=self._fg)


class ClassicHScrollbar(tk.Canvas):
    """经典水平金属沉槽滚动条（与垂直 ClassicScrollbar 100% 视觉同源，用于暗房底部胶片带）。"""

    def __init__(self, parent: tk.Misc, command: Callable | None = None, height: int = 13, parent_bg: str = "#EFF1F5"):
        super().__init__(parent, height=height, bg="#E2E4E9", highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._h_px = max(12, height)
        self._btn_w = 14
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._drag_x: int | None = None
        self._drag_first = 0.0
        self._last_w = 0
        self._track_im: ImageTk.PhotoImage | None = None
        self._thumb_im: ImageTk.PhotoImage | None = None

        self.bind("<Configure>", self._on_cfg)
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_drag_x", None))

    def _on_cfg(self, e):
        if int(e.width) != self._last_w:
            self._last_w = int(e.width)
            self._redraw()

    def set(self, first: str | float, last: str | float):
        nf = max(0.0, min(1.0, float(first)))
        nl = max(nf, min(1.0, float(last)))
        if abs(nf - self._first) < 1e-4 and abs(nl - self._last) < 1e-4:
            return
        self._first, self._last = nf, nl
        self._redraw()

    def _set_hover(self, st: bool):
        if self._hover != st:
            self._hover = st
            self._redraw()

    def _on_press(self, event):
        w = max(1, self.winfo_width())
        if event.x <= self._btn_w:
            if self._cmd:
                self._cmd("scroll", -2, "units")
            return
        if event.x >= w - self._btn_w:
            if self._cmd:
                self._cmd("scroll", 2, "units")
            return
        track_w = max(1, w - self._btn_w * 2)
        span = max(0.08, self._last - self._first)
        x0 = self._btn_w + int(self._first * track_w)
        x1 = self._btn_w + int(min(track_w, (self._first + span) * track_w))
        if x0 <= event.x <= x1:
            self._drag_x = event.x
            self._drag_first = self._first
        else:
            frac = max(0.0, min(1.0 - span, (event.x - self._btn_w) / track_w - span / 2))
            if self._cmd:
                self._cmd("moveto", frac)

    def _on_motion(self, event):
        if self._drag_x is None or not self._cmd:
            return
        w = max(1, self.winfo_width())
        track_w = max(1, w - self._btn_w * 2)
        dx = (event.x - self._drag_x) / track_w
        span = max(0.08, self._last - self._first)
        target = max(0.0, min(1.0 - span, self._drag_first + dx))
        self._cmd("moveto", target)

    def _redraw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self._h_px
        if w < 48:
            return
        bw = self._btn_w
        tr = Image.new("RGB", (w, h), (224, 226, 231))
        td = ImageDraw.Draw(tr)
        for y in range(h):
            t = y / max(1, h - 1)
            col = _lerp((208, 212, 218), (238, 240, 244), min(1.0, t * 1.4))
            td.line([(0, y), (w, y)], fill=col)
        td.line([(0, 0), (w, 0)], fill=(184, 188, 196))
        td.line([(0, h - 1), (w, h - 1)], fill=(196, 200, 208))
        for bx0 in (0, w - bw):
            td.rectangle([bx0, 0, bx0 + bw - 1, h - 1], fill=(238, 240, 245), outline=(182, 187, 196))
        self._track_im = ImageTk.PhotoImage(tr)
        self.create_image(0, 0, anchor="nw", image=self._track_im)
        cy = h // 2
        self.create_polygon(4, cy, 9, cy - 3, 9, cy + 3, fill="#5D82A6", outline="")
        self.create_polygon(w - 5, cy, w - 10, cy - 3, w - 10, cy + 3, fill="#5D82A6", outline="")
        if (self._last - self._first) >= 0.999:
            return
        track_w = max(1, w - bw * 2)
        span = max(0.08, self._last - self._first)
        x0 = bw + int(self._first * track_w)
        x1 = min(w - bw - 1, max(x0 + 28, bw + int((self._first + span) * track_w)))
        tw = max(20, x1 - x0)
        th = h - 2
        th_im = Image.new("RGB", (tw, th), (242, 244, 248))
        thd = ImageDraw.Draw(th_im)
        c_t = (255, 255, 255) if not self._hover else (246, 251, 255)
        c_b = (214, 218, 225) if not self._hover else (196, 214, 234)
        for y in range(th):
            col = _lerp(c_t, c_b, y / max(1, th - 1))
            thd.line([(0, y), (tw, y)], fill=col)
        thd.rectangle([0, 0, tw - 1, th - 1], outline=((132, 162, 194) if self._hover else (172, 177, 186)))
        self._thumb_im = ImageTk.PhotoImage(th_im)
        self.create_image(x0, 1, anchor="nw", image=self._thumb_im)


class ClassicScrollbar(tk.Canvas):
    """1:1 复刻 经典 15px 金属沉槽垂直滚动条（上下钢蓝箭头帽 + 3D 圆柱瓷白滑块）。"""

    def __init__(self, parent: tk.Misc, command: Callable | None = None, width: int = 15, parent_bg: str = "#F3F3F3"):
        super().__init__(parent, width=width, bg="#E2E4E9", highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._w_px = max(14, width)
        self._btn_h = 15
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._drag_y: int | None = None
        self._drag_first = 0.0
        self._track_im: ImageTk.PhotoImage | None = None
        self._thumb_im: ImageTk.PhotoImage | None = None

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_motion)
        self.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_drag_y", None))

    def set(self, first: str | float, last: str | float):
        self._first = max(0.0, min(1.0, float(first)))
        self._last = max(self._first, min(1.0, float(last)))
        self._redraw()

    def _set_hover(self, state: bool):
        if self._hover == state:
            return
        self._hover = state
        self._redraw()

    def _on_press(self, event):
        h = max(1, self.winfo_height())
        if event.y <= self._btn_h:
            if self._cmd:
                self._cmd("scroll", -2, "units")
            return
        if event.y >= h - self._btn_h:
            if self._cmd:
                self._cmd("scroll", 2, "units")
            return
        track_h = max(1, h - self._btn_h * 2)
        span = max(0.08, self._last - self._first)
        y0 = self._btn_h + int(self._first * track_h)
        y1 = self._btn_h + int(min(track_h, (self._first + span) * track_h))
        if y0 <= event.y <= y1:
            self._drag_y = event.y
            self._drag_first = self._first
        else:
            frac = max(0.0, min(1.0 - span, (event.y - self._btn_h) / track_h - span / 2))
            if self._cmd:
                self._cmd("moveto", frac)

    def _on_motion(self, event):
        if self._drag_y is None or not self._cmd:
            return
        h = max(1, self.winfo_height())
        track_h = max(1, h - self._btn_h * 2)
        dy = (event.y - self._drag_y) / track_h
        span = max(0.08, self._last - self._first)
        target = max(0.0, min(1.0 - span, self._drag_first + dy))
        self._cmd("moveto", target)

    def _redraw(self):
        self.delete("all")
        h = self.winfo_height()
        w = self._w_px
        if h < 40:
            return
        bh = self._btn_h

        # 1. 金属沉孔背景槽（左深右浅横向柔和阴影）
        tr = Image.new("RGB", (w, h), (224, 226, 231))
        td = ImageDraw.Draw(tr)
        for x in range(w):
            t = x / max(1, w - 1)
            col = _lerp((206, 209, 216), (236, 238, 242), min(1.0, t * 1.4)) if t < 0.75 else _lerp((236, 238, 242), (218, 221, 227), (t - 0.75) / 0.25)
            td.line([(x, 0), (x, h)], fill=col)
        td.line([(0, 0), (0, h)], fill=(184, 188, 196))
        td.line([(w - 1, 0), (w - 1, h)], fill=(196, 200, 208))

        # 2. 上下 15×15 银白箭头帽按钮
        for by0 in (0, h - bh):
            for y in range(bh):
                col = _lerp((249, 250, 252), (222, 225, 231), y / max(1, bh - 1))
                td.line([(1, by0 + y), (w - 2, by0 + y)], fill=col)
            td.rectangle([0, by0, w - 1, by0 + bh - 1], outline=(182, 187, 196))

        self._track_im = ImageTk.PhotoImage(tr)
        self.create_image(0, 0, anchor="nw", image=self._track_im)

        # 上下钢蓝箭头（#5D82A6）
        cx = w // 2
        self.create_polygon(cx, 5, cx - 4, 10, cx + 4, 10, fill="#5D82A6", outline="")
        self.create_polygon(cx, h - 5, cx - 4, h - 10, cx + 4, h - 10, fill="#5D82A6", outline="")

        if (self._last - self._first) >= 0.999:
            return

        # 3. 3D 圆柱光泽瓷白滑块（左纯白高光 → 中亮银 → 右柔暗边）
        track_h = max(1, h - bh * 2)
        span = max(0.08, self._last - self._first)
        y0 = bh + int(self._first * track_h)
        y1 = min(h - bh - 1, max(y0 + 28, bh + int((self._first + span) * track_h)))
        th = max(20, y1 - y0)
        tw = w - 2
        th_im = Image.new("RGB", (tw, th), (242, 244, 248))
        thd = ImageDraw.Draw(th_im)
        c_l = (255, 255, 255) if not self._hover else (246, 251, 255)
        c_m = (244, 246, 249) if not self._hover else (228, 239, 250)
        c_r = (214, 218, 225) if not self._hover else (196, 214, 234)
        for x in range(tw):
            t = x / max(1, tw - 1)
            col = _lerp(c_l, c_m, t * 2) if t < 0.5 else _lerp(c_m, c_r, (t - 0.5) * 2)
            thd.line([(x, 0), (x, th)], fill=col)
        bd_c = (132, 162, 194) if self._hover else (172, 177, 186)
        thd.rectangle([0, 0, tw - 1, th - 1], outline=bd_c)
        thd.line([(1, 1), (tw - 2, 1)], fill=(255, 255, 255))
        self._thumb_im = ImageTk.PhotoImage(th_im)
        self.create_image(1, y0, anchor="nw", image=self._thumb_im)


def render_classic_slim_blue_bar(w: int, h: int = 19) -> ImageTk.PhotoImage:
    """1:1 复刻 经典 底部 19px 纤细钢蓝信息条（#5E90B9 → #497CA7）。"""
    im = Image.new("RGB", (max(400, w), h), (78, 128, 170))
    d = ImageDraw.Draw(im)
    for y in range(h):
        col = _lerp((96, 146, 186), (73, 124, 167), y / max(1, h - 1))
        d.line([(0, y), (im.width, y)], fill=col)
    d.line([(0, 0), (im.width, 0)], fill=(64, 108, 148))
    d.line([(0, 1), (im.width, 1)], fill=(124, 170, 206))
    d.line([(0, h - 1), (im.width, h - 1)], fill=(58, 100, 138))
    return ImageTk.PhotoImage(im)


def render_classic_search_lens(size: int = 15) -> ImageTk.PhotoImage:
    """2× 超采样绘制 经典 搜索框左侧标志性浅蓝玻璃放大镜图标。"""
    s = 2
    S = size * s
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # 手柄
    d.line([(S * 0.62, S * 0.62), (S - 3, S - 3)], fill=(42, 48, 56, 255), width=4)
    # 浅蓝渐变镜片
    d.ellipse([2, 2, int(S * 0.68), int(S * 0.68)], fill=(176, 224, 246, 255), outline=(88, 124, 152, 255), width=2)
    d.ellipse([5, 5, int(S * 0.42), int(S * 0.42)], fill=(238, 250, 255, 220))
    return ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS))


def render_classic_zoom_icon(size: int = 18) -> ImageTk.PhotoImage:
    """2× 超采样绘制 经典 底部缩放滑块左侧迷你风景画+放大镜图标。"""
    s = 2
    W, H = int(size * 1.25) * s, size * s
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # 蓝天雪山小缩略图
    d.rectangle([2, 4, W - 8, H - 4], fill=(116, 174, 232, 255), outline=(255, 255, 255, 255), width=2)
    d.polygon([(4, H - 6), (W // 3, H // 2), (W - 10, H - 6)], fill=(232, 240, 248, 255))
    # 右上角迷你放大镜
    d.line([(W - 10, H // 2 + 2), (W - 2, H - 2)], fill=(38, 44, 52, 255), width=3)
    d.ellipse([W - 18, 2, W - 6, 14], fill=(176, 226, 248, 240), outline=(72, 108, 138, 255), width=2)
    return ImageTk.PhotoImage(im.resize((int(size * 1.25), size), Image.Resampling.LANCZOS))


def render_classic_green_glyph(kind: str, size: int = 14, active: bool = False) -> ImageTk.PhotoImage:
    """1:1 复刻 经典 顶栏「过滤器」翡翠绿图标（星标 / GPS 图钉 / 胶片笔记 / 文件夹）。"""
    s = 2
    S = size * s
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    fg = (255, 255, 255, 255) if active else (79, 154, 88, 255)
    fg_dark = (224, 242, 226, 255) if active else (58, 126, 68, 255)
    c = S / 2.0

    if kind == "star":
        import math
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = S * 0.44 if i % 2 == 0 else S * 0.19
            pts.append((c + r * math.cos(ang), c + r * math.sin(ang)))
        d.polygon(pts, fill=fg, outline=fg_dark)
    elif kind == "gps":
        # 经典 Classic 绿色定位图钉
        d.ellipse([c - S * 0.28, S * 0.10, c + S * 0.28, S * 0.64], fill=fg, outline=fg_dark)
        d.polygon([(c - S * 0.20, S * 0.50), (c + S * 0.20, S * 0.50), (c, S * 0.92)], fill=fg)
        d.ellipse([c - S * 0.10, S * 0.28, c + S * 0.10, S * 0.46], fill=(255, 255, 255, 220) if not active else (112, 148, 178, 255))
    elif kind == "notes":
        # 经典 Classic 绿色胶片条图标
        d.rounded_rectangle([S * 0.14, S * 0.16, S * 0.86, S * 0.84], radius=3, fill=fg, outline=fg_dark)
        d.rectangle([S * 0.28, S * 0.30, S * 0.72, S * 0.70], fill=(244, 246, 248, 235) if not active else (130, 162, 190, 255))
        for sy in (0.22, 0.44, 0.66):
            d.rectangle([S * 0.18, S * sy, S * 0.24, S * (sy + 0.10)], fill=(255, 255, 255, 230))
            d.rectangle([S * 0.76, S * sy, S * 0.82, S * (sy + 0.10)], fill=(255, 255, 255, 230))
    else:
        # 经典绿色文件夹图标（已关联目录）
        d.polygon([(S * 0.12, S * 0.22), (S * 0.44, S * 0.22), (S * 0.52, S * 0.32), (S * 0.88, S * 0.32), (S * 0.88, S * 0.82), (S * 0.12, S * 0.82)], fill=fg, outline=fg_dark)

    return ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS))


def render_glossy_star_icon(size: int = 16, starred: bool = False) -> ImageTk.PhotoImage:
    """2× 超采样立体拟物五角星收藏图标（已收藏：暖金高光立体星；未收藏：拉丝银浮雕星）。"""
    import math
    s = max(12, int(size))
    hi = s * 2
    im = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    cx, cy = hi / 2.0, hi / 2.0 + 0.5
    r_out = hi * 0.44
    r_in = hi * 0.20
    pts: list[tuple[float, float]] = []
    for k in range(10):
        ang = -math.pi / 2.0 + k * math.pi / 5.0
        r = r_out if k % 2 == 0 else r_in
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    # 柔和底投影
    sh_pts = [(x, y + 1.4) for (x, y) in pts]
    dr.polygon(sh_pts, fill=(0, 0, 0, 55))
    if starred:
        dr.polygon(pts, fill=(245, 176, 30, 255), outline=(176, 108, 8, 255))
        # 上半高光星面（拟物玻璃质感）
        top_pts = [(cx + (x - cx) * 0.68, cy + (y - cy) * 0.68 - 1.2) for (x, y) in pts]
        dr.polygon(top_pts, fill=(255, 224, 102, 200))
    else:
        dr.polygon(pts, fill=(224, 230, 238, 255), outline=(136, 146, 160, 255))
        top_pts = [(cx + (x - cx) * 0.66, cy + (y - cy) * 0.66 - 1.0) for (x, y) in pts]
        dr.polygon(top_pts, fill=(250, 252, 255, 220))
    out = im.resize((s, s), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(out)


class ClassicFilterBar(tk.Frame):
    """常用快捷过滤器分段条：与左侧看图模式条完全等高，支持小/中/大界面缩放，清晰图标 + 简短标签一键直达。"""

    def __init__(
        self,
        parent: tk.Misc,
        items: list[tuple[str, str, bool, Callable[[], None]]],
        parent_bg: str = "#ECEEEF",
        height: int = 29,
        icon_size: int = 16,
        font: tuple = ("Microsoft YaHei UI", 8),
        short_labels: dict[str, str] | None = None,
    ):
        super().__init__(parent, bg=parent_bg)
        lbl_map = short_labels or {"star": "星标", "gps": "GPS", "notes": "笔记", "linked": "已关联"}
        seg_items = []
        self._glyph_refs: list[ImageTk.PhotoImage] = []
        for key, _tip, is_act, cb in items:
            gl = render_classic_green_glyph(key, max(12, int(icon_size)), active=is_act)
            self._glyph_refs.append(gl)
            seg_items.append((key, lbl_map.get(key, ""), gl, is_act, cb))

        self._bar = ClassicSegmentedBar(
            self,
            items=seg_items,
            height=height,
            radius=6,
            font=font,
            parent_bg=parent_bg,
        )
        self._bar.pack(anchor="center")


class ClassicSplitter(tk.Canvas):
    """1:1 复刻 经典 左右分栏 7px 银灰分隔条（居中 3 颗立体压纹圆点手柄，支持丝滑拖拽调宽）。"""

    def __init__(self, parent: tk.Misc, left_frame: tk.Frame, min_w: int = 180, max_w: int = 380):
        super().__init__(parent, width=7, bg="#E5E7EB", highlightthickness=0, bd=0, cursor="sb_h_double_arrow")
        self._left = left_frame
        self._min_w = min_w
        self._max_w = max_w
        self._drag_x0 = 0
        self._drag_w0 = 216
        self._hover = False

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)

    def _set_hover(self, st: bool):
        if self._hover == st:
            return
        self._hover = st
        self._redraw()

    def _on_press(self, event):
        self._drag_x0 = event.x_root
        self._drag_w0 = max(self._min_w, self._left.winfo_width())

    def _on_drag(self, event):
        new_w = max(self._min_w, min(self._max_w, self._drag_w0 + (event.x_root - self._drag_x0)))
        self._left.configure(width=new_w)

    def _redraw(self):
        self.delete("all")
        h = self.winfo_height()
        if h < 40:
            return
        cy = h // 2
        # 居中竖向立体小药丸手柄（5×36 + 3 颗压纹点）
        pill_fill = "#B8C4D2" if self._hover else "#C9CFD8"
        pill_bd = "#96A6B8" if self._hover else "#B4BAC4"
        self.create_rectangle(1, cy - 18, 5, cy + 18, fill=pill_fill, outline=pill_bd)
        for dy in (-7, 0, 7):
            self.create_rectangle(2, cy + dy, 4, cy + dy + 2, fill="#FFFFFF", outline="")
            self.create_rectangle(2, cy + dy + 1, 4, cy + dy + 2, fill="#8A94A2", outline="")


class ZoomPanCanvas(tk.Canvas):
    """
    Photoshop 风格平滑连续缩放 + 拖拽平移看图画布（零闪烁就地更新）：
    - 支持 Alt+滚轮 与 Ctrl+滚轮 围绕鼠标指针连续平滑缩放（15% ~ 400%，每格 1.18×）
    - 支持 Ctrl++ / Ctrl+- / Ctrl+0(适应) / Ctrl+1(100%) 外部快捷键调用
    - 放大超过画布时支持鼠标左键丝滑拖拽平移（仅裁剪可视视口区域重采样，400% 依然 <5ms）
    - 拖动/滚轮中用 BILINEAR 极速渲染，停止 90ms 后自动 LANCZOS 锐化
    """

    MIN_SCALE = 0.15
    MAX_SCALE = 4.0

    def __init__(
        self,
        parent: tk.Misc,
        bg: str = "#1C2026",
        on_zoom_change: Callable[[str], None] | None = None,
        on_double_click: Callable[[], None] | None = None,
        bare_wheel_zoom: bool = False,
        on_bare_wheel: Callable[[int], None] | None = None,
    ):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._bg = bg
        self._on_zoom_change = on_zoom_change
        self._on_double_click = on_double_click
        self._bare_wheel_zoom = bare_wheel_zoom
        self._on_bare_wheel = on_bare_wheel

        self._pil: Image.Image | None = None
        self._tk_im: ImageTk.PhotoImage | None = None
        self._img_id: int | None = None
        self._msg_id: int | None = None

        self._fit_mode: bool = True
        self._scale: float = 1.0
        self._cx: float = 0.0  # 当前视口中心对应的原图 X 坐标
        self._cy: float = 0.0  # 当前视口中心对应的原图 Y 坐标
        self._drag_last: tuple[int, int] | None = None
        self._hq_job: str | None = None
        self._cfg_job: str | None = None
        self._last_cfg_size: tuple[int, int] = (0, 0)
        self._last_zoom_txt: str = ""
        self._last_wheel_ts: float = 0.0
        self._cursor_override: str | None = None

    def set_cursor_override(self, cursor_spec: str | None):
        """锁定或解除工具光标（如吸管/重框），避免画面重绘或缩放时被覆盖回小手/四向箭头。"""
        self._cursor_override = cursor_spec
        if cursor_spec:
            try:
                self.configure(cursor=cursor_spec)
            except tk.TclError:
                self._cursor_override = "crosshair"
                self.configure(cursor="crosshair")
        else:
            if self._pil is not None:
                sc = self.current_scale()
                vw, vh = max(1, self.winfo_width()), max(1, self.winfo_height())
                pannable = (self._pil.width * sc > vw + 2) or (self._pil.height * sc > vh + 2)
                self.configure(cursor="fleur" if pannable else "hand2")
            else:
                self.configure(cursor="hand2")

        self.bind("<Configure>", self._on_configure)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Control-MouseWheel>", self._on_wheel)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Double-Button-1>", self._on_dbl)

    def set_backdrop(self, bg: str):
        self._bg = bg
        self.configure(bg=bg)

    def _fit_scale(self) -> float:
        if self._pil is None:
            return 1.0
        vw = max(64, self.winfo_width() - 16)
        vh = max(64, self.winfo_height() - 16)
        # 允许在 2K/4K 高分屏下等比撑满画布（不再被 1.0 锁死成中间一块小图）
        return min(vw / max(1, self._pil.width), vh / max(1, self._pil.height), 3.0)

    def current_scale(self) -> float:
        return self._fit_scale() if self._fit_mode else self._scale

    def zoom_label(self) -> str:
        if self._pil is None:
            return "—"
        pct = int(round(self.current_scale() * 100))
        return f"适应 ({pct}%)" if self._fit_mode else f"{pct}%"

    def set_image(self, pil_im: Image.Image | None, reset_view: bool = True, error_text: str = "无法加载预览图", fast: bool = False, schedule_hq: bool = True):
        self._pil = pil_im
        if pil_im is None:
            if self._img_id is not None:
                self.delete(self._img_id)
                self._img_id = None
            if self._msg_id is None:
                self._msg_id = self.create_text(
                    max(120, self.winfo_width() // 2), max(80, self.winfo_height() // 2),
                    text=error_text, fill="#8A929E", font=("Microsoft YaHei UI", 10),
                )
            else:
                self.itemconfig(self._msg_id, text=error_text)
            self._notify_zoom()
            return
        if self._msg_id is not None:
            self.delete(self._msg_id)
            self._msg_id = None
        if reset_view:
            self._fit_mode = True
            self._scale = self._fit_scale()
            self._cx = pil_im.width / 2.0
            self._cy = pil_im.height / 2.0
        else:
            self._cx = max(0.0, min(float(pil_im.width), self._cx))
            self._cy = max(0.0, min(float(pil_im.height), self._cy))
        self._render(fast=fast)
        # 暗房滑条预览时传 schedule_hq=False：由外层统一在松手后做一次 1200 精修，
        # 避免 set_image 自己 90ms 后又重绘产生「快 → 锐化 → 精修」闪烁。
        if fast and schedule_hq:
            self._schedule_hq()

    def set_fit(self):
        if self._pil is None:
            return
        self._fit_mode = True
        self._scale = self._fit_scale()
        self._cx = self._pil.width / 2.0
        self._cy = self._pil.height / 2.0
        self._render(fast=False)

    def set_zoom(self, scale: float, anchor_x: int | None = None, anchor_y: int | None = None, fast: bool = False):
        if self._pil is None:
            return
        old_scale = self.current_scale()
        new_scale = max(self.MIN_SCALE, min(self.MAX_SCALE, float(scale)))
        vw = max(64, self.winfo_width())
        vh = max(64, self.winfo_height())

        if anchor_x is not None and anchor_y is not None and old_scale > 0:
            # Photoshop 风格：围绕鼠标指针所在原图点缩放，画面不跑偏
            dx_view = anchor_x - vw / 2.0
            dy_view = anchor_y - vh / 2.0
            img_x = self._cx + dx_view / old_scale
            img_y = self._cy + dy_view / old_scale
            self._cx = img_x - dx_view / new_scale
            self._cy = img_y - dy_view / new_scale

        self._fit_mode = False
        self._scale = new_scale
        self._clamp_center()
        self._render(fast=fast)
        if fast:
            self._schedule_hq()

    def zoom_by(self, factor: float, anchor_x: int | None = None, anchor_y: int | None = None, fast: bool = True):
        if self._pil is None:
            return
        base = self.current_scale()
        target = base * factor
        # 缩小到接近适应窗口尺寸时自动轻吸附到“适应”
        fit_s = self._fit_scale()
        if factor < 1.0 and abs(target - fit_s) / max(0.01, fit_s) < 0.08:
            self.set_fit()
            return
        self.set_zoom(target, anchor_x=anchor_x, anchor_y=anchor_y, fast=fast)

    def _clamp_center(self):
        if self._pil is None:
            return
        vw = max(64, self.winfo_width())
        vh = max(64, self.winfo_height())
        sc = self.current_scale()
        half_w = (vw / 2.0) / max(0.01, sc)
        half_h = (vh / 2.0) / max(0.01, sc)
        iw, ih = float(self._pil.width), float(self._pil.height)
        if iw <= half_w * 2:
            self._cx = iw / 2.0
        else:
            self._cx = max(half_w, min(iw - half_w, self._cx))
        if ih <= half_h * 2:
            self._cy = ih / 2.0
        else:
            self._cy = max(half_h, min(ih - half_h, self._cy))

    def _schedule_hq(self):
        if self._hq_job is not None:
            try:
                self.after_cancel(self._hq_job)
            except Exception:
                pass
        self._hq_job = self.after(90, lambda: self._render(fast=False) if self.winfo_exists() else None)

    def _notify_zoom(self):
        if self._on_zoom_change:
            txt = self.zoom_label()
            if txt != self._last_zoom_txt:
                self._last_zoom_txt = txt
            # 每次 _render 都通知（平移时 label 不变，但裁切九宫格需要跟着移动）
            self._on_zoom_change(txt)

    def _render(self, fast: bool = False):
        if self._pil is None or not self.winfo_exists():
            return
        vw = self.winfo_width()
        vh = self.winfo_height()
        if vw < 32 or vh < 32:
            return
        sc = self._fit_scale() if self._fit_mode else self._scale
        self._clamp_center()
        iw, ih = self._pil.width, self._pil.height

        # 计算可视区域在原图中的精确裁剪框（floor/ceil 对齐消除拖动与缩放时的 1-2px 抖动）
        import math
        half_w = (vw / 2.0) / max(0.01, sc)
        half_h = (vh / 2.0) / max(0.01, sc)
        x0 = max(0, int(math.floor(self._cx - half_w)))
        y0 = max(0, int(math.floor(self._cy - half_h)))
        x1 = min(iw, int(math.ceil(self._cx + half_w)))
        y1 = min(ih, int(math.ceil(self._cy + half_h)))
        if x1 <= x0 or y1 <= y0:
            return

        crop = self._pil.crop((x0, y0, x1, y1))
        out_w = max(1, int(round((x1 - x0) * sc)))
        out_h = max(1, int(round((y1 - y0) * sc)))
        resamp = Image.Resampling.BILINEAR if fast else Image.Resampling.LANCZOS
        disp = crop.resize((out_w, out_h), resamp)
        self._tk_im = ImageTk.PhotoImage(disp)

        # 精确放置裁剪块使原图 (self._cx, self._cy) 对齐画布中心 (vw/2, vh/2)
        px = int(round(vw / 2.0 - (self._cx - x0) * sc))
        py = int(round(vh / 2.0 - (self._cy - y0) * sc))
        if self._img_id is None:
            self._img_id = self.create_image(px, py, anchor="nw", image=self._tk_im)
        else:
            self.itemconfig(self._img_id, image=self._tk_im)
            self.coords(self._img_id, px, py)

        pannable = (iw * sc > vw + 2) or (ih * sc > vh + 2)
        want_cur = self._cursor_override or ("fleur" if pannable else "hand2")
        if str(self.cget("cursor")) != want_cur:
            try:
                self.configure(cursor=want_cur)
            except tk.TclError:
                self._cursor_override = "crosshair"
                self.configure(cursor="crosshair")
        self._notify_zoom()

    def _on_configure(self, e):
        sz = (int(e.width), int(e.height))
        if sz == self._last_cfg_size:
            return
        self._last_cfg_size = sz
        if self._pil is None:
            return
        if self._cfg_job is not None:
            try:
                self.after_cancel(self._cfg_job)
            except Exception:
                pass
        self._cfg_job = self.after(30, lambda: self._render(fast=False) if self.winfo_exists() else None)

    def _on_wheel(self, event):
        if self._pil is None:
            return
        # Windows Tk: Ctrl=0x0004, Alt=0x20000（注意：0x0008 在 Windows 是 NumLock，绝对不能算修饰键！）
        has_mod = bool(event.state & (0x0004 | 0x20000))
        if has_mod or self._bare_wheel_zoom:
            steps = event.delta / 120.0
            factor = 1.18 ** steps
            self.zoom_by(factor, anchor_x=event.x, anchor_y=event.y, fast=True)
            return "break"
        if self._on_bare_wheel is not None:
            import time
            now = time.monotonic()
            if now - self._last_wheel_ts >= 0.075:
                self._last_wheel_ts = now
                self._on_bare_wheel(-1 if event.delta > 0 else 1)
            return "break"

    def _on_press(self, event):
        if self._pil is None or self._cursor_override is not None:
            return
        self._drag_last = (event.x, event.y)

    def _on_drag(self, event):
        if self._pil is None or self._drag_last is None or self._cursor_override is not None:
            return
        sc = self.current_scale()
        vw, vh = self.winfo_width(), self.winfo_height()
        if self._pil.width * sc <= vw + 2 and self._pil.height * sc <= vh + 2:
            return
        dx = event.x - self._drag_last[0]
        dy = event.y - self._drag_last[1]
        self._drag_last = (event.x, event.y)
        self._cx -= dx / max(0.01, sc)
        self._cy -= dy / max(0.01, sc)
        self._clamp_center()
        self._render(fast=True)

    def _on_release(self, _event):
        if self._drag_last is not None:
            self._drag_last = None
            if self._pil is not None and not self._fit_mode:
                self._schedule_hq()

    def _on_dbl(self, _event):
        if self._on_double_click:
            self._on_double_click()


def make_classic_card(parent: tk.Misc, skin: DesktopSkin = CLASSIC_SKIN, padx: int = 12, pady: int = 10) -> tuple[tk.Frame, tk.Frame]:
    """经典 经典 柔和浅灰描边 + 顶部微高光纯白卡片容器。"""
    outer = tk.Frame(parent, bg=skin.border, padx=1, pady=1)
    rim = tk.Frame(outer, bg=skin.specular, padx=1, pady=1)
    rim.pack(fill="both", expand=True)
    inner = tk.Frame(rim, bg=skin.surface, padx=padx, pady=pady)
    inner.pack(fill="both", expand=True)
    return outer, inner
