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
    """2× 超采样抗锯齿渲染 Picasa 3 瓷白→缎银两段式光泽按钮（带底部柔和投影与全局缓存）。"""
    cache_key = (w, h, radius, top_rgb, bot_rgb, border_rgb, inner_rgb, bg_hex)
    cached = _PILL_IMAGE_CACHE.get(cache_key)
    if cached is not None:
        return cached
    s = 2
    W, H, R = max(24, w * s), max(16, h * s), radius * s
    bg_rgb = tuple(int(bg_hex.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    base = Image.new("RGBA", (W, H), (*bg_rgb, 255))

    # 底部 1px 柔和投影（Picasa 3 标志性悬浮微立体）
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
            n_top, n_bot, n_bd = (118, 206, 86), (48, 154, 34), (40, 124, 30)
            h_top, h_bot, h_bd = (138, 222, 104), (60, 172, 44), (34, 114, 26)
            fg = "#FFFFFF"
        elif variant == "blue" or active:
            n_top, n_bot, n_bd = (162, 188, 210), (192, 212, 228), (118, 146, 172)
            h_top, h_bot, h_bd = (176, 200, 220), (202, 220, 236), (104, 136, 166)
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
            sx0, sx1 = x0 * s, x1 * s
            if active:
                # 1:1 Picasa 3 沉孔钢蓝按下态（带顶部内阴影）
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
    """1:1 复刻 Picasa 3 冰蓝沉孔滑槽 + 3D 竖椭圆瓷白压纹滑块（带居中刻槽与柔和投影）。"""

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

        # 2. Picasa 3 经典竖椭圆瓷白滑块（13×21，带柔和底阴影 + 居中竖刻槽）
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


class PicasaScrollbar(tk.Canvas):
    """1:1 复刻 Picasa 3 15px 金属沉槽垂直滚动条（上下钢蓝箭头帽 + 3D 圆柱瓷白滑块）。"""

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


def render_picasa_slim_blue_bar(w: int, h: int = 19) -> ImageTk.PhotoImage:
    """1:1 复刻 Picasa 3 底部 19px 纤细钢蓝信息条（#5E90B9 → #497CA7）。"""
    im = Image.new("RGB", (max(400, w), h), (78, 128, 170))
    d = ImageDraw.Draw(im)
    for y in range(h):
        col = _lerp((96, 146, 186), (73, 124, 167), y / max(1, h - 1))
        d.line([(0, y), (im.width, y)], fill=col)
    d.line([(0, 0), (im.width, 0)], fill=(64, 108, 148))
    d.line([(0, 1), (im.width, 1)], fill=(124, 170, 206))
    d.line([(0, h - 1), (im.width, h - 1)], fill=(58, 100, 138))
    return ImageTk.PhotoImage(im)


def render_picasa_search_lens(size: int = 15) -> ImageTk.PhotoImage:
    """2× 超采样绘制 Picasa 3 搜索框左侧标志性浅蓝玻璃放大镜图标。"""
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


def render_picasa_zoom_icon(size: int = 18) -> ImageTk.PhotoImage:
    """2× 超采样绘制 Picasa 3 底部缩放滑块左侧迷你风景画+放大镜图标。"""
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


def render_picasa_green_glyph(kind: str, size: int = 14, active: bool = False) -> ImageTk.PhotoImage:
    """1:1 复刻 Picasa 3 顶栏「过滤器」翡翠绿图标（星标 / GPS 图钉 / 胶片笔记 / 文件夹）。"""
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
        # 经典 Picasa 绿色定位图钉
        d.ellipse([c - S * 0.28, S * 0.10, c + S * 0.28, S * 0.64], fill=fg, outline=fg_dark)
        d.polygon([(c - S * 0.20, S * 0.50), (c + S * 0.20, S * 0.50), (c, S * 0.92)], fill=fg)
        d.ellipse([c - S * 0.10, S * 0.28, c + S * 0.10, S * 0.46], fill=(255, 255, 255, 220) if not active else (112, 148, 178, 255))
    elif kind == "notes":
        # 经典 Picasa 绿色胶片条图标
        d.rounded_rectangle([S * 0.14, S * 0.16, S * 0.86, S * 0.84], radius=3, fill=fg, outline=fg_dark)
        d.rectangle([S * 0.28, S * 0.30, S * 0.72, S * 0.70], fill=(244, 246, 248, 235) if not active else (130, 162, 190, 255))
        for sy in (0.22, 0.44, 0.66):
            d.rectangle([S * 0.18, S * sy, S * 0.24, S * (sy + 0.10)], fill=(255, 255, 255, 230))
            d.rectangle([S * 0.76, S * sy, S * 0.82, S * (sy + 0.10)], fill=(255, 255, 255, 230))
    else:
        # 经典绿色文件夹图标（已关联目录）
        d.polygon([(S * 0.12, S * 0.22), (S * 0.44, S * 0.22), (S * 0.52, S * 0.32), (S * 0.88, S * 0.32), (S * 0.88, S * 0.82), (S * 0.12, S * 0.82)], fill=fg, outline=fg_dark)

    return ImageTk.PhotoImage(im.resize((size, size), Image.Resampling.LANCZOS))


class PicasaFilterBar(tk.Frame):
    """1:1 复刻 Picasa 3 顶栏「过滤器」：上方小灰字标题 + 下方 22px 翡翠绿图标分段条（带防抖悬停提示）。"""

    def __init__(
        self,
        parent: tk.Misc,
        items: list[tuple[str, str, bool, Callable[[], None]]],
        parent_bg: str = "#ECEEEF",
    ):
        super().__init__(parent, bg=parent_bg)
        self._tip_lbl = tk.Label(self, text="过滤器", font=("Microsoft YaHei UI", 8), bg=parent_bg, fg="#808892")
        self._tip_lbl.pack(anchor="w", padx=2, pady=(0, 1))

        seg_items = []
        self._tooltips: list[str] = []
        self._glyph_refs: list[ImageTk.PhotoImage] = []
        for key, tip, is_act, cb in items:
            gl = render_picasa_green_glyph(key, 13, active=is_act)
            self._glyph_refs.append(gl)
            self._tooltips.append(tip)
            seg_items.append((key, "", gl, is_act, cb))

        self._bar = PicasaSegmentedBar(self, items=seg_items, height=22, radius=3, font=("Microsoft YaHei UI", 8), parent_bg=parent_bg)
        self._bar.pack(anchor="w")
        self._bar.bind("<Motion>", self._on_bar_motion, add="+")
        self._bar.bind("<Leave>", lambda _e: self._tip_lbl.config(text="过滤器", fg="#808892"), add="+")

    def _on_bar_motion(self, event):
        idx = self._bar._hit_index(event.x)
        if 0 <= idx < len(self._tooltips):
            self._tip_lbl.config(text=f"过滤：{self._tooltips[idx]}", fg="#3A6B42")
        else:
            self._tip_lbl.config(text="过滤器", fg="#808892")


class PicasaSplitter(tk.Canvas):
    """1:1 复刻 Picasa 3 左右分栏 7px 银灰分隔条（居中 3 颗立体压纹圆点手柄，支持丝滑拖拽调宽）。"""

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


def make_picasa_card(parent: tk.Misc, skin: DesktopSkin = PICASA_SKIN, padx: int = 12, pady: int = 10) -> tuple[tk.Frame, tk.Frame]:
    """经典 Picasa 3 柔和浅灰描边 + 顶部微高光纯白卡片容器。"""
    outer = tk.Frame(parent, bg=skin.border, padx=1, pady=1)
    rim = tk.Frame(outer, bg=skin.specular, padx=1, pady=1)
    rim.pack(fill="both", expand=True)
    inner = tk.Frame(rim, bg=skin.surface, padx=padx, pady=pady)
    inner.pack(fill="both", expand=True)
    return outer, inner
