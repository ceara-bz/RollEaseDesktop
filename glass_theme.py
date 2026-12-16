# -*- coding: utf-8 -*-
"""
RollEase Desktop — 纯正 Google Picasa 3 经典圆润银白拟物控件引擎（V0.1.0）。
提供与 Picasa 3 1:1 对应的圆润银白渐变压纹控件：
  - PicasaPillButton   : 圆角 5px 银白渐变微立体按钮（支持图标 + 文字、悬停天蓝柔光）
  - PicasaSectionHeader: 左侧目录树圆润金属银分组标题栏（圆角 6px、上亮下暗柔和渐变）
  - PicasaZoomSlider   : Picasa 标志性沉孔圆槽 + 立体圆形银珠缩放滑块
  - make_picasa_card   : 经典柔和 1px 灰边 + 顶缘微高光白色卡片容器
"""
from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageDraw, ImageTk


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
    accent: str          # Picasa 天蓝强调 (#4A89DC)
    accent_text: str     # 强调字色 (#FFFFFF)
    accent_soft: str     # 选中态浅天蓝 (#DCEAF9)
    led: str             # 状态绿 (#37A854)


PICASA_SKIN = DesktopSkin(
    id="picasa_classic",
    title="Picasa 3 · 经典银白相册",
    is_dark=False,
    bg="#FFFFFF",               # 官方 Picasa3 实机库画布纯白底
    sidebar_bg="#F3F3F3",       # 官方 Picasa3 constants.ui: alist_bgcolor=0xFFF3F3F3
    chrome_bg="#ECEEEF",
    surface="#FFFFFF",
    surface_alt="#F4F5F7",
    border="#C4C9D1",
    specular="#FFFFFF",
    text="#22262C",
    muted="#646C78",
    accent="#25648B",           # 官方 Picasa3 constants.ui: alist_selcolor_win=0xFF25648B
    accent_text="#FFFFFF",
    accent_soft="#83A7BD",      # 官方 Picasa3 constants.ui: alist_hicolor_win=0xFF83A7BD
    led="#37A854",
)

DESKTOP_SKINS: dict[str, DesktopSkin] = {
    "picasa_classic": PICASA_SKIN,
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
    """2× 超采样抗锯齿渲染 Picasa 3 标志性圆润银白渐变压纹胶囊（带全局渲染缓存）。"""
    cache_key = (w, h, radius, top_rgb, bot_rgb, border_rgb, inner_rgb, bg_hex)
    cached = _PILL_IMAGE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    s = 2
    W, H, R = max(24, w * s), max(16, h * s), radius * s
    bg_rgb = tuple(int(bg_hex.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    base = Image.new("RGBA", (W, H), (*bg_rgb, 255))

    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    mid = H // 2
    for y in range(H):
        if y < mid:
            col = _lerp(top_rgb, _lerp(top_rgb, bot_rgb, 0.35), y / max(1, mid - 1))
        else:
            col = _lerp(_lerp(top_rgb, bot_rgb, 0.52), bot_rgb, (y - mid) / max(1, H - mid - 1))
        gd.line([(0, y), (W, y)], fill=(*col, 255))

    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([1, 1, W - 2, H - 2], radius=R, fill=255)
    base.paste(grad, (0, 0), mask)

    bd = ImageDraw.Draw(base)
    bd.rounded_rectangle([1, 1, W - 2, H - 2], radius=R, outline=(*border_rgb, 255), width=2)
    bd.rounded_rectangle([3, 3, W - 4, H - 4], radius=max(2, R - 2), outline=(*inner_rgb, 210), width=2)

    out = base.resize((w, h), Image.Resampling.LANCZOS).convert("RGB")
    tk_im = ImageTk.PhotoImage(out)
    if len(_PILL_IMAGE_CACHE) > 256:
        _PILL_IMAGE_CACHE.clear()
    _PILL_IMAGE_CACHE[cache_key] = tk_im
    return tk_im


class PicasaPillButton(tk.Canvas):
    """Picasa 3 标志性圆润银白渐变小方/胶囊按钮（支持 15px 图标 + 文字，悬停淡蓝高光）。"""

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
        f_family = font[0] if len(font) > 0 else "Microsoft YaHei UI"
        f_size = font[1] if len(font) > 1 else 9
        f_weight = font[2] if len(font) > 2 else "normal"
        f_obj = tkfont.Font(family=f_family, size=f_size, weight=f_weight)
        txt_w = f_obj.measure(text) if text else 0
        gap_px = 6 if (icon and text) else 0
        ic_w = icon.width() if icon else 0
        pad_x = 24
        calc_w = width if width is not None else max(38, txt_w + ic_w + gap_px + pad_x)
        calc_h = max(height, (icon.height() if icon else 0) + 12, f_obj.metrics("linespace") + 10)

        super().__init__(parent, width=calc_w, height=calc_h, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._icon_ref = icon

        if variant == "green":
            n_top, n_bot, n_bd = (130, 216, 122), (56, 162, 54), (44, 128, 44)
            h_top, h_bot, h_bd = (152, 232, 144), (68, 180, 66), (36, 118, 38)
            fg = "#FFFFFF"
        elif variant == "blue" or active:
            n_top, n_bot, n_bd = (232, 243, 255), (194, 218, 246), (120, 162, 210)
            h_top, h_bot, h_bd = (240, 248, 255), (206, 228, 252), (96, 148, 206)
            fg = "#1A3B66"
        else:
            n_top, n_bot, n_bd = (252, 253, 254), (225, 228, 233), (176, 182, 191)
            h_top, h_bot, h_bd = (244, 249, 255), (212, 228, 246), (126, 168, 214)
            fg = "#22262C"

        p_top, p_bot, p_bd = (212, 220, 230), (232, 236, 242), (138, 152, 170)

        self._im_norm = _render_rounded_pill(calc_w, calc_h, radius, n_top, n_bot, n_bd, bg_hex=bg)
        self._im_hov = _render_rounded_pill(calc_w, calc_h, radius, h_top, h_bot, h_bd, bg_hex=bg)
        self._im_prs = _render_rounded_pill(calc_w, calc_h, radius, p_top, p_bot, p_bd, bg_hex=bg)

        self._bg_id = self.create_image(0, 0, anchor="nw", image=self._im_norm)
        cx = calc_w // 2
        cy = calc_h // 2
        if icon and text:
            total_w = ic_w + gap_px + txt_w
            x0 = max(10, (calc_w - total_w) // 2)
            self.create_image(x0, cy, anchor="w", image=icon)
            self.create_text(x0 + ic_w + gap_px, cy, anchor="w", text=text, fill=fg, font=font)
        elif icon:
            self.create_image(cx, cy, anchor="center", image=icon)
        else:
            self.create_text(cx, cy, anchor="center", text=text, fill=fg, font=font)

        self.bind("<Enter>", lambda _e: self.itemconfig(self._bg_id, image=self._im_hov))
        self.bind("<Leave>", lambda _e: self.itemconfig(self._bg_id, image=self._im_norm))
        self.bind("<ButtonPress-1>", lambda _e: self.itemconfig(self._bg_id, image=self._im_prs))
        self.bind("<ButtonRelease-1>", self._on_release)

    def _on_release(self, _e):
        self.itemconfig(self._bg_id, image=self._im_hov)
        if self._cmd:
            self._cmd()


class PicasaSectionHeader(tk.Canvas):
    """
    1:1 复刻 Google Picasa 3 左侧全宽相连折叠标题栏：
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

        # 轻量级 Picasa 3 左侧小圆纽 + 翡翠绿三角
        cx, cy = 13, h // 2
        r = 6
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#F7F8FA", outline="#B5BAC3", width=1)
        if self._collapsed:
            self.create_polygon(cx - 2, cy - 3, cx + 3, cy, cx - 2, cy + 3, fill="#458B3B", outline="")
        else:
            self.create_polygon(cx - 3, cy - 2, cx + 3, cy - 2, cx, cy + 3, fill="#458B3B", outline="")

        self.create_text(25, cy, anchor="w", text=self._text, font=("Microsoft YaHei UI", 9, "bold"), fill="#3A4048")


class PicasaSegmentedBar(tk.Canvas):
    """
    1:1 复刻 Picasa 3 顶部相连分段按钮组（外侧圆角 6px，内部共享 1px 细分割线，选中态沉孔淡天蓝）。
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

        # 计算每一段的精确 DPI 宽度
        self._segs: list[tuple[int, int]] = []
        cur_x = 0
        max_ic_h = 0
        for _, label, ic, _, _ in items:
            tw = f_obj.measure(label) if label else 0
            iw = ic.width() if ic else 0
            if ic:
                max_ic_h = max(max_ic_h, ic.height())
            gap = 5 if (ic and label) else 0
            sw = max(34, tw + iw + gap + 20)
            self._segs.append((cur_x, cur_x + sw))
            cur_x += sw

        self._w_px = max(40, cur_x)
        self._h_px = max(height, max_ic_h + 12, f_obj.metrics("linespace") + 10)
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
            if active:
                t_col, b_col = (188, 212, 236), (214, 230, 246)
            elif hovered:
                t_col, b_col = (246, 250, 255), (218, 232, 248)
            else:
                t_col, b_col = (252, 253, 254), (225, 228, 234)
            sx0, sx1 = x0 * s, x1 * s
            for y in range(H):
                col = _lerp(t_col, b_col, y / max(1, H - 1))
                gd.line([(sx0, y), (sx1, y)], fill=(*col, 255))
            if i > 0:
                gd.line([(sx0, 2), (sx0, H - 3)], fill=(176, 182, 192, 255), width=2)

        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).rounded_rectangle([1, 1, W - 2, H - 2], radius=R, fill=255)
        base.paste(grad, (0, 0), mask)

        bd = ImageDraw.Draw(base)
        bd.rounded_rectangle([1, 1, W - 2, H - 2], radius=R, outline=(168, 174, 184, 255), width=2)
        bd.rounded_rectangle([3, 3, W - 4, H - 4], radius=max(2, R - 2), outline=(255, 255, 255, 195), width=2)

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
            fg = "#1A3D66" if active else "#242930"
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


def make_picasa_sunken_pane(parent: tk.Misc, inner_bg: str = "#F3F3F3") -> tuple[tk.Frame, tk.Frame]:
    """
    Picasa 3 经典沉孔立体面板框架（外层 1px 柔和灰框 + 内层 1px 顶部/左侧微妙内阴影 + 纯净内底）。
    返回 (outer_frame, inner_frame)。
    """
    outer = tk.Frame(parent, bg="#AEB3BC", padx=1, pady=1)
    shadow = tk.Frame(outer, bg="#DFE2E7", padx=1, pady=1)
    shadow.pack(fill="both", expand=True)
    inner = tk.Frame(shadow, bg=inner_bg)
    inner.pack(fill="both", expand=True)
    return outer, inner


class PicasaZoomSlider(tk.Canvas):
    """Picasa 3 标志性圆润沉孔滑槽 + 3D 立体圆珠玻璃缩放滑块。"""

    def __init__(
        self,
        parent: tk.Misc,
        variable: tk.IntVar,
        min_val: int = 116,
        max_val: int = 224,
        width: int = 132,
        height: int = 22,
        command: Callable[[int], None] | None = None,
        parent_bg: str = "#ECEDF0",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._var = variable
        self._min = min_val
        self._max = max_val
        self._w_px = width
        self._h_px = height
        self._cmd = command
        self._hover = False
        self._pad = 10

        self._redraw()
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._on_drag)
        self.bind("<B1-Motion>", self._on_drag)

    def _set_hover(self, state: bool):
        self._hover = state
        self._redraw()

    def _on_drag(self, event):
        x = max(self._pad, min(self._w_px - self._pad, event.x))
        ratio = (x - self._pad) / max(1, (self._w_px - 2 * self._pad))
        val = int(round(self._min + ratio * (self._max - self._min)))
        if val != self._var.get():
            self._var.set(val)
            self._redraw()
            if self._cmd:
                self._cmd(val)

    def _redraw(self):
        self.delete("all")
        w, h = self._w_px, self._h_px
        cy = h // 2
        x0, x1 = self._pad, w - self._pad

        # 沉孔圆润滑槽（上暗阴影 + 中槽 + 下亮高光）
        self.create_line(x0, cy, x1, cy, fill="#B2B8C2", width=5, capstyle="round")
        self.create_line(x0, cy + 1, x1, cy + 1, fill="#FFFFFF", width=1, capstyle="round")
        self.create_line(x0, cy, x1, cy, fill="#D6DBE2", width=3, capstyle="round")

        val = max(self._min, min(self._max, int(self._var.get())))
        ratio = (val - self._min) / max(1, (self._max - self._min))
        tx = int(x0 + ratio * (x1 - x0))

        # 左侧已滑过天蓝柔光轨
        if tx > x0 + 2:
            self.create_line(x0, cy, tx, cy, fill="#7AAEE6", width=3, capstyle="round")

        # Picasa 3 经典 3D 圆润玻璃珠滑块（14×14 圆形立体银珠）
        r = 7
        bd_col = "#4E8BD4" if self._hover else "#8E96A2"
        fill_col = "#E8F3FF" if self._hover else "#F2F4F8"
        # 柔和投影
        self.create_oval(tx - r, cy - r + 1, tx + r, cy + r + 1, fill="#BFC5CE", outline="")
        # 珠体
        self.create_oval(tx - r, cy - r, tx + r, cy + r, fill=fill_col, outline=bd_col, width=1)
        # 顶部纯白玻璃高光点
        self.create_oval(tx - 3, cy - 5, tx + 3, cy - 1, fill="#FFFFFF", outline="")


class PicasaScrollbar(tk.Canvas):
    """Picasa 3 风格圆润细胶囊垂直滚动条（取代发灰直角的 Win98 滚动条）。"""

    def __init__(self, parent: tk.Misc, command: Callable | None = None, width: int = 12, parent_bg: str = "#F5F5F5"):
        super().__init__(parent, width=width, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._w_px = width
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._drag_y: int | None = None
        self._drag_first = 0.0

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
        self._hover = state
        self._redraw()

    def _on_press(self, event):
        h = max(1, self.winfo_height())
        span = max(0.08, self._last - self._first)
        y0 = int(self._first * h)
        y1 = int(min(h, (self._first + span) * h))
        if y0 <= event.y <= y1:
            self._drag_y = event.y
            self._drag_first = self._first
        else:
            frac = max(0.0, min(1.0 - span, event.y / h - span / 2))
            if self._cmd:
                self._cmd("moveto", frac)

    def _on_motion(self, event):
        if self._drag_y is None or not self._cmd:
            return
        h = max(1, self.winfo_height())
        dy = (event.y - self._drag_y) / h
        span = max(0.08, self._last - self._first)
        target = max(0.0, min(1.0 - span, self._drag_first + dy))
        self._cmd("moveto", target)

    def _redraw(self):
        self.delete("all")
        h = self.winfo_height()
        w = self._w_px
        if h < 16 or (self._last - self._first) >= 0.999:
            return
        pad = 3
        track_h = max(1, h - pad * 2)
        span = max(0.08, self._last - self._first)
        y0 = pad + int(self._first * track_h)
        y1 = min(h - pad, max(y0 + 26, pad + int((self._first + span) * track_h)))
        cx = w // 2
        col = "#93A2B6" if self._hover else "#C1C7D0"
        self.create_line(cx, y0 + 4, cx, y1 - 4, fill=col, width=max(5, w - 5), capstyle="round")


def make_picasa_card(parent: tk.Misc, skin: DesktopSkin = PICASA_SKIN, padx: int = 12, pady: int = 10) -> tuple[tk.Frame, tk.Frame]:
    """经典 Picasa 3 柔和浅灰描边 + 顶部微高光纯白卡片容器。"""
    outer = tk.Frame(parent, bg=skin.border, padx=1, pady=1)
    rim = tk.Frame(outer, bg=skin.specular, padx=1, pady=1)
    rim.pack(fill="both", expand=True)
    inner = tk.Frame(rim, bg=skin.surface, padx=padx, pady=pady)
    inner.pack(fill="both", expand=True)
    return outer, inner
