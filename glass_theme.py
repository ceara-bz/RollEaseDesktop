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
    bg="#EFEFEF",
    sidebar_bg="#F3F3F3",       # 官方 Picasa3 constants.ui: alist_bgcolor=0xFFF3F3F3
    chrome_bg="#ECEDF0",
    surface="#FFFFFF",
    surface_alt="#E5E7EB",
    border="#BDC3CC",
    specular="#FFFFFF",
    text="#22262C",
    muted="#646C78",
    accent="#25648B",           # 官方 Picasa3 constants.ui: alist_selcolor_win=0xFF25648B
    accent_text="#FFFFFF",
    accent_soft="#DCEAF9",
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


def apply_windows_glass(window: tk.Misc, dark_mode: bool = False, frosted: bool = False) -> None:
    """为 Windows 10/11 启用浅色原生标题栏与现代圆角。"""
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
    """2× 超采样抗锯齿渲染 Picasa 3 标志性圆润银白渐变压纹胶囊。"""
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
    return ImageTk.PhotoImage(out)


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
    """Picasa 3 左侧树状目录的标志性圆润金属银分组标题条（圆角 6px、立体高光渐变）。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        width: int = 204,
        height: int = 25,
        parent_bg: str = "#F5F5F5",
    ):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self._bg_im = _render_rounded_pill(
            width,
            height,
            radius=6,
            top_rgb=(246, 247, 249),
            bot_rgb=(212, 215, 221),
            border_rgb=(180, 185, 194),
            inner_rgb=(255, 255, 255),
            bg_hex=parent_bg,
        )
        self.create_image(0, 0, anchor="nw", image=self._bg_im)
        self.create_text(10, height // 2 + 1, anchor="w", text=text, font=("Microsoft YaHei UI", 9, "bold"), fill="#FFFFFF")
        self.create_text(10, height // 2, anchor="w", text=text, font=("Microsoft YaHei UI", 9, "bold"), fill="#333840")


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
