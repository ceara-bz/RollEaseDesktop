# -*- coding: utf-8 -*-
"""
RollEase Desktop（不胶虑桌面端 · 经典银白胶片相册）
专注单一 经典 经典风格（无多余换肤干扰）：
  1. 顶部原生菜单栏 + 40px 银白工具条（圆角银白胶囊按钮 + 筛选开关 + 宽白搜索框）
  2. 左侧 224px Classic 折叠目录树（圆润金属银分组标题条 + 按年份分组的黄文件夹胶卷 + 暗房工具）
  3. 右侧 #EFEFEF 经典中性灰相册画布（大号黄文件夹胶卷抬头 + 圆润小方按钮条 + 右上同步开关 + 干净缩略图）
  4. 底部标志性 Classic 蓝色渐变信息条（#6B9BD2 → #4675B0）
  5. 底部 78px 白色照片托盘 + 7 枚 34×34 2010 光泽拟物大图标 + 圆润立体圆珠缩放滑块
"""
from __future__ import annotations

import datetime
import json
import os
import queue
import re
import subprocess
import threading
import tkinter as tk
import urllib.request
import webbrowser
from collections import OrderedDict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from glass_theme import (
    CLASSIC_SKIN,
    ClassicFilterBar,
    ClassicPillButton,
    ClassicScrollbar,
    ClassicSectionHeader,
    ClassicSegmentedBar,
    ClassicSplitter,
    ClassicZoomSlider,
    ZoomPanCanvas,
    apply_windows_glass,
    enable_windows_dpi_awareness,
    make_classic_card,
    make_classic_sunken_pane,
    render_classic_search_lens,
    render_classic_slim_blue_bar,
    render_classic_zoom_icon,
)
from contact_sheet_matcher import (
    ORDER_FILE_NAME,
    SheetMatchItem,
    clear_album_frame_order,
    match_photos_to_sheet,
    save_album_frame_order,
    slice_contact_sheet,
)
from film_darkroom import (
    DARKROOM_PRESETS,
    DarkroomParams,
    batch_develop_photos,
    develop_image,
    load_scan_image,
    sample_film_base_from_point,
)
from lan_sync import LanSyncServer
from sync_store import (
    APP_VERSION,
    DB_PATH,
    DesktopStore,
    FILM_ICON_DIR,
    classify_roll_bucket,
    export_roll_gpx,
    extract_frame_shooting_specs,
    import_exif_csv_for_record,
    import_gpx_for_record,
    list_roll_photos,
    parse_gps_text,
    parse_notes_by_frame,
    preview_roll_exif_mapping,
    protect_secret,
    unprotect_secret,
    write_roll_exif,
)

CLASSIC_ICON_DIR = Path(__file__).resolve().parent / "assets" / "classic"


def fmt_date(ms: int | None) -> str:
    if not ms:
        return "—"
    # 不用 strftime 的中文格式：Windows 非中文 locale 下会 UnicodeEncodeError
    d = datetime.datetime.fromtimestamp(ms / 1000)
    return f"{d.year}年{d.month}月{d.day}日"


def fmt_year(ms: int | None) -> str:
    if not ms:
        return "未归档年份"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y")


def render_classic_blue_bar(width: int, height: int = 24) -> ImageTk.PhotoImage:
    """经典 标志性底部蓝色渐变信息条（#6B9BD2 → #4675B0）。"""
    w = max(200, int(width))
    h = max(20, int(height))
    im = Image.new("RGB", (w, h), (78, 125, 184))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(112 + (66 - 112) * t)
        g = int(158 + (114 - 158) * t)
        b = int(212 + (174 - 212) * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
    d.line([(0, 0), (w, 0)], fill=(142, 182, 228))
    d.line([(0, h - 1), (w, h - 1)], fill=(52, 92, 144))
    return ImageTk.PhotoImage(im)


class AssetCache:
    """加载 经典 光泽拟物桌面图标 + Android 矢量胶卷图标 + 相机 LOGO。"""

    def __init__(self):
        self._film_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._cam_logos: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._classic_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._name_to_key: dict[str, str] = self._parse_film_catalog()

    def _parse_film_catalog(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        local_json = Path(__file__).resolve().parent / "assets" / "film_catalog.json"
        if local_json.exists():
            try:
                return dict(json.loads(local_json.read_text(encoding="utf-8")))
            except Exception:
                pass
        kt = Path(__file__).resolve().parent.parent / "FilmStock" / "app" / "src" / "main" / "java" / "com" / "filmstock" / "data" / "FilmCatalog.kt"
        if kt.exists():
            txt = kt.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'CatalogFilm\("([^"]+)",\s*"[^"]*",\s*"([^"]+)"', txt):
                mapping[m.group(1)] = m.group(2)
        return mapping

    def get_classic_icon(self, name: str, size: int = 34) -> ImageTk.PhotoImage | None:
        ck = (name, size)
        if ck in self._classic_icons:
            return self._classic_icons[ck]
        p = CLASSIC_ICON_DIR / f"{name}.png"
        if not p.exists():
            return None
        im = Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        self._classic_icons[ck] = tk_im
        return tk_im

    def get_cam_logo(self, logo_key: str | None, height: int = 20) -> ImageTk.PhotoImage | None:
        if not logo_key:
            return None
        ck = (logo_key.lower(), height)
        if ck in self._cam_logos:
            return self._cam_logos[ck]
        p = FILM_ICON_DIR / f"cam_{logo_key.lower()}.webp"
        if not p.exists():
            return None
        im = Image.open(p).convert("RGBA")
        w = max(1, int(im.width * (height / im.height)))
        im = im.resize((w, height), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        self._cam_logos[ck] = tk_im
        return tk_im


class RollEaseDesktopApp(tk.Tk):
    def __init__(self):
        enable_windows_dpi_awareness()
        super().__init__()
        self.title(f"RollEase Desktop {APP_VERSION} · 不胶虑胶片相册")
        self.geometry("1360x860")
        self.minsize(1060, 680)

        self.skin = CLASSIC_SKIN
        self.store = DesktopStore()
        self.assets = AssetCache()
        # 界面字号与尺寸模式（小 / 中 / 大）：首次在 4K/2.5K 屏自动选用「大」模式，可随时在视图菜单或顶栏切换
        saved_scale = self.store.get_setting("ui_scale", "")
        if saved_scale not in ("small", "medium", "large"):
            sw = self.winfo_screenwidth()
            saved_scale = "large" if sw >= 2560 else ("medium" if sw >= 1920 else "small")
        self.ui_scale: str = saved_scale
        self._apply_ui_scale_tokens()
        self.current_tab = "albums"
        self.selected_roll_id: str | None = None
        self.selected_frame_no: int | None = None
        self.selected_frames: set[int] = set()
        self._selection_anchor: int | None = None
        self.selected_photo_path: Path | None = None
        self._full_side_collapsed: bool = False
        self.view_mode: str = "grid"  # 默认全宽白底网格 ("grid") | "split"（分栏预览）| "full"（看图/幻灯片）
        self._last_non_full_mode: str = "grid"
        self._full_dark_backdrop: bool = False
        self._thumb_refs: list[ImageTk.PhotoImage] = []
        self._tray_thumb_ref: ImageTk.PhotoImage | None = None
        self._right_preview_ref: ImageTk.PhotoImage | None = None
        self._full_preview_ref: ImageTk.PhotoImage | None = None
        self._ui_refs: list[ImageTk.PhotoImage] = []
        self._zoom_refresh_job: str | None = None
        self._search_debounce_job: str | None = None
        self._grid_reflow_job: str | None = None
        self._lan_logs: list[str] = []
        self._search_var = tk.StringVar(value="")
        self._thumb_size_var = tk.IntVar(value=10)  # 0..100 自适应缩放（默认 10 ≈ 经典 经典 7~9 列密度，拉满撑全宽）
        self._filter_only_gps = False
        self._filter_only_linked = False
        self._filter_only_starred = False
        self._filter_only_notes = False
        self._full_zoom: float = 0.0  # 0.0 = 适应窗口；>0 = 实际倍率（1.0 / 1.5 / 2.0）
        self._filmstrip_refs: list[ImageTk.PhotoImage] = []
        self._collapsed_sections: set[str] = set()
        self._preview_pil_cache: OrderedDict[tuple[str, int, int], Image.Image] = OrderedDict()
        self._thumb_cache: OrderedDict[tuple[str, int, int, int, int], ImageTk.PhotoImage] = OrderedDict()
        self._active_grid_resize_cb = None
        self._active_refresh_single_cb = None
        self._active_zoom_canvas: ZoomPanCanvas | None = None
        self._full_viewer_ui: dict | None = None
        self._darkroom_params = DarkroomParams()
        self._darkroom_custom_path: Path | None = None
        self._darkroom_render_job: str | None = None
        self._lan_event_queue: queue.Queue = queue.Queue()
        self._lan_log_lbl: tk.Label | None = None
        self._active_wheel_canvas: tk.Canvas | None = None
        self._left_row_registry: list[tuple[str, str, tk.Frame, tk.Label, tk.Label | None, tk.Label | None]] = []

        self.lan_server = LanSyncServer(
            db_path=DB_PATH,
            on_log=lambda msg: self._lan_event_queue.put(("log", msg)),
            on_merged=lambda summary: self._lan_event_queue.put(("merged", summary)),
        )

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Left>", lambda _e: self._step_selected_photo(-1))
        self.bind("<Right>", lambda _e: self._step_selected_photo(1))
        self.bind("<Escape>", lambda _e: self._exit_fullscreen_mode())
        self.bind("<KeyPress-s>", lambda _e: self._shortcut_star_selected())
        self.bind("<KeyPress-S>", lambda _e: self._shortcut_star_selected())
        self.bind("<KeyPress-r>", lambda _e: self._shortcut_rotate_selected(90))
        self.bind("<KeyPress-R>", lambda _e: self._shortcut_rotate_selected(90))
        self.bind("<F11>", lambda _e: self._toggle_dark_slideshow())
        self.bind("<Control-plus>", lambda _e: self._shortcut_zoom_canvas("in"))
        self.bind("<Control-equal>", lambda _e: self._shortcut_zoom_canvas("in"))
        self.bind("<Control-KP_Add>", lambda _e: self._shortcut_zoom_canvas("in"))
        self.bind("<Control-minus>", lambda _e: self._shortcut_zoom_canvas("out"))
        self.bind("<Control-KP_Subtract>", lambda _e: self._shortcut_zoom_canvas("out"))
        self.bind("<Control-0>", lambda _e: self._shortcut_zoom_canvas("fit"))
        self.bind("<Control-KP_0>", lambda _e: self._shortcut_zoom_canvas("fit"))
        self.bind("<Control-1>", lambda _e: self._shortcut_zoom_canvas("100"))
        self.bind("<Control-KP_1>", lambda _e: self._shortcut_zoom_canvas("100"))
        self.bind("<MouseWheel>", self._dispatch_mousewheel)
        self._search_var.trace_add("write", lambda *_a: self._on_search_changed())
        self._apply_theme_root()
        self._build_menu()
        self._build_layout()
        self._switch_tab("albums")
        self.after(150, self._poll_lan_events)

    def _on_close(self):
        self.lan_server.stop()
        try:
            self.store.conn.close()
        except Exception:
            pass
        self.destroy()

    def _apply_ui_scale_tokens(self):
        presets = {
            "small": (0, 1.00),
            "medium": (2, 1.14),
            "large": (4, 1.28),
        }
        self._font_delta, self._dim_scale = presets.get(self.ui_scale, (0, 1.00))

    def _pt(self, base: int) -> int:
        return max(8, base + self._font_delta)

    def _px(self, base: int) -> int:
        return max(1, int(round(base * self._dim_scale)))

    def _font(self, base: int, weight: str = "", family: str = "Microsoft YaHei UI") -> tuple:
        return (family, self._pt(base), weight) if weight else (family, self._pt(base))

    def _set_ui_scale(self, mode: str):
        if mode not in ("small", "medium", "large") or mode == self.ui_scale:
            return
        self.ui_scale = mode
        self.store.set_setting("ui_scale", mode)
        self._apply_ui_scale_tokens()
        self._rebuild_all()

    def _apply_theme_root(self):
        s = self.skin
        self.configure(bg=s.bg)
        apply_windows_glass(self, dark_mode=False)
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "RollEase.Treeview",
            background=s.surface,
            foreground=s.text,
            fieldbackground=s.surface,
            bordercolor=s.border,
            rowheight=self._px(27),
            font=self._font(9),
        )
        style.configure(
            "RollEase.Treeview.Heading",
            background=s.surface_alt,
            foreground=s.text,
            relief="flat",
            font=self._font(9, "bold"),
        )
        style.map(
            "RollEase.Treeview",
            background=[("selected", s.accent_soft)],
            foreground=[("selected", s.text)],
        )

    def _build_menu(self):
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="导入本地照片文件夹...", command=self._import_local_photo_folder)
        m_file.add_command(label="关联当前卷本地文件夹...", command=self._action_link_current_roll)
        m_file.add_separator()
        m_file.add_command(label="导入手机拍摄信息 (JSON)...", command=self._import_json_file)
        m_file.add_command(label="导出 Sync v4 JSON...", command=self._export_json_file)
        m_file.add_separator()
        m_file.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件(F)", menu=m_file)

        m_edit = tk.Menu(menubar, tearoff=0)
        m_edit.add_command(label="全选当前卷照片 (Ctrl+A)", command=self._select_all_current_photos)
        m_edit.add_command(label="仅选中当前帧", command=self._clear_multi_selection)
        m_edit.add_separator()
        m_edit.add_command(label="星标 / 取消星标 (S)", command=self._shortcut_star_selected)
        m_edit.add_command(label="顺时针旋转 90° (R)", command=lambda: self._shortcut_rotate_selected(90))
        m_edit.add_command(label="逆时针旋转 90°", command=lambda: self._shortcut_rotate_selected(-90))
        menubar.add_cascade(label="编辑(E)", menu=m_edit)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="大图平铺（默认）", command=lambda: self._set_view_mode("grid"))
        m_view.add_command(label="分栏预览", command=lambda: self._set_view_mode("split"))
        m_view.add_command(label="单图看图", command=lambda: self._set_view_mode("full"))
        m_view.add_command(label="切换暗房背景 (F11)", command=self._toggle_dark_slideshow)
        m_view.add_command(label="展开 / 折叠看图参数栏", command=self._toggle_full_side_panel)
        m_view.add_separator()
        m_scale = tk.Menu(m_view, tearoff=0)
        m_scale.add_command(label="小 · 紧凑 (1080p)", command=lambda: self._set_ui_scale("small"))
        m_scale.add_command(label="中 · 舒适 (2K)", command=lambda: self._set_ui_scale("medium"))
        m_scale.add_command(label="大 · 清晰 (4K 推荐)", command=lambda: self._set_ui_scale("large"))
        m_view.add_cascade(label="界面字号大小", menu=m_scale)
        m_view.add_separator()
        m_view.add_command(label="胶卷相册库", command=lambda: self._switch_tab("albums"))
        m_view.add_command(label="翻拍冲扫暗房", command=lambda: self._switch_tab("darkroom"))
        m_view.add_command(label="GPS 坐标台", command=lambda: self._switch_tab("gps"))
        m_view.add_command(label="胶卷库存", command=lambda: self._switch_tab("stock"))
        m_view.add_command(label="我的相机库", command=lambda: self._switch_tab("cameras"))
        m_view.add_command(label="局域网扫码同步", command=lambda: self._switch_tab("sync"))
        menubar.add_cascade(label="视图(V)", menu=m_view)

        m_folder = tk.Menu(menubar, tearoff=0)
        m_folder.add_command(label="导入本地照片文件夹...", command=self._import_local_photo_folder)
        m_folder.add_command(label="关联当前卷本地文件夹...", command=self._action_link_current_roll)
        m_folder.add_command(label="编辑当前卷信息...", command=self._action_edit_current_roll_meta)
        m_folder.add_command(label="在资源管理器中打开当前卷目录", command=self._action_open_current_folder)
        menubar.add_cascade(label="文件夹(O)", menu=m_folder)

        m_photo = tk.Menu(menubar, tearoff=0)
        m_photo.add_command(label="适应窗口 (Ctrl+0)", command=lambda: self._shortcut_zoom_canvas("fit"))
        m_photo.add_command(label="100% 原始像素 (Ctrl+1)", command=lambda: self._shortcut_zoom_canvas("100"))
        m_photo.add_separator()
        m_photo.add_command(label="编辑本帧 GPS...", command=self._edit_selected_tray_gps)
        m_photo.add_command(label="在地图中查看 GPS", command=self._open_selected_tray_map)
        menubar.add_cascade(label="图片(P)", menu=m_photo)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="手动写入当前卷 EXIF + GPS", command=self._action_write_current_exif)
        m_tools.add_command(label="批量设置整卷 / 区间 GPS...", command=self._action_batch_gps_current)
        m_tools.add_separator()
        m_tools.add_command(label="导入 GPX 轨迹...", command=self._action_import_gpx_current)
        m_tools.add_command(label="导入手机 CSV...", command=self._action_import_csv_current)
        m_tools.add_command(label="导出 Lightroom GPX...", command=self._action_export_gpx_current)
        menubar.add_cascade(label="工具(T)", menu=m_tools)

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label="快捷键速查...", command=self._show_shortcuts_help)
        m_help.add_command(label=f"关于 RollEase Desktop ({APP_VERSION})...", command=self._show_about_dialog)
        menubar.add_cascade(label="帮助(H)", menu=m_help)

        self.config(menu=menubar)
        self.bind("<Control-a>", lambda _e: self._select_all_current_photos() if not isinstance(self.focus_get(), tk.Entry) else None)

    def _action_edit_current_roll_meta(self):
        rec = self._current_record()
        if rec:
            self._edit_roll_meta_dialog(rec)

    def _action_open_current_folder(self):
        rec = self._current_record()
        if not rec:
            return
        d = self.store.resolve_album_dir(rec.get("albumRelPath"))
        if d:
            os.startfile(str(d))
        else:
            messagebox.showinfo("提示", "当前卷尚未关联本地冲扫成片目录。")

    def _select_all_current_photos(self):
        if self.current_tab == "albums" and hasattr(self, "_active_select_all_cb") and self._active_select_all_cb:
            self._active_select_all_cb()

    def _clear_multi_selection(self):
        if self.selected_frame_no and self.selected_photo_path and hasattr(self, "_active_select_cb") and self._active_select_cb:
            self.selected_frames = {self.selected_frame_no}
            self._active_select_cb(self.selected_frame_no, self.selected_photo_path, None)

    def _toggle_full_side_panel(self):
        self._full_side_collapsed = not self._full_side_collapsed
        ui = self._full_viewer_ui
        if ui is None or not ui["zoom_cv"].winfo_exists():
            return
        side = ui.get("side_frame")
        if side is None or not side.winfo_exists():
            return
        if self._full_side_collapsed:
            side.pack_forget()
        else:
            side.pack(side="right", fill="y", padx=(0, 8), pady=6)
        ui["zoom_cv"]._render(fast=False)

    def _show_shortcuts_help(self):
        messagebox.showinfo(
            "快捷键速查",
            "← / →：上一张 / 下一张\n"
            "S：标星 / 取消标星\n"
            "R：顺时针旋转 90°（仅预览，不改原图）\n"
            "Ctrl + 点击 / Shift + 点击：多选 / 连选缩略图\n"
            "Ctrl + A：全选当前卷照片\n"
            "Alt + 滚轮 / Ctrl + 滚轮：平滑连续缩放（15% ~ 400%）\n"
            "Ctrl + 0 / Ctrl + 1：适应窗口 / 100% 原始像素\n"
            "F11：单图看图切换暗房背景\n"
            "Esc：退出单图看图返回相册",
        )

    def _show_about_dialog(self):
        s = self.skin
        dlg = tk.Toplevel(self)
        dlg.title(f"关于 RollEase Desktop {APP_VERSION}")
        dlg.configure(bg=s.bg)
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=20, pady=16)
        outer.pack(fill="both", expand=True, padx=14, pady=14)

        tk.Label(card, text="不胶虑 · 桌面端", font=self._font(15, "bold"), bg=s.surface, fg=s.text).pack(anchor="w")
        tk.Label(card, text=f"RollEase Desktop {APP_VERSION}", font=self._font(10), bg=s.surface, fg=s.text).pack(anchor="w", pady=(2, 0))
        tk.Label(card, text="纯本地免账号胶片整理与 EXIF/GPS 归档工作台", font=self._font(9),
                 bg=s.surface, fg=s.muted).pack(anchor="w", pady=(8, 0))

        def add_link(text: str, url: str):
            lbl = tk.Label(card, text=text, font=self._font(9), bg=s.surface, fg=s.accent, cursor="hand2")
            lbl.pack(anchor="w", pady=(7, 0))
            lbl.bind("<Button-1>", lambda _e: webbrowser.open(url))
            return lbl

        add_link("GitHub：github.com/ceara-bz/RollEaseDesktop", "https://github.com/ceara-bz/RollEaseDesktop")
        add_link("反馈与问题：github.com/ceara-bz/RollEaseDesktop/issues",
                 "https://github.com/ceara-bz/RollEaseDesktop/issues")

        update_lbl = tk.Label(card, text="", font=self._font(9), bg=s.surface, fg=s.muted)
        update_lbl.pack(anchor="w", pady=(12, 0))

        def _ui(fn):
            try:
                dlg.after(0, fn)
            except Exception:
                pass

        def _fetch_latest():
            try:
                req = urllib.request.Request(
                    "https://api.github.com/repos/ceara-bz/RollEaseDesktop/releases/latest",
                    headers={"Accept": "application/vnd.github+json", "User-Agent": "RollEaseDesktop"},
                )
                with urllib.request.urlopen(req, timeout=8) as r:
                    data = json.loads(r.read().decode("utf-8"))
                tag = (data.get("tag_name") or "").strip()
                date_s = (data.get("published_at") or "")[:10]
                if not tag:
                    raise ValueError("no tag_name")
                latest = tag.lstrip("Vv")
                cur = APP_VERSION.lstrip("Vv")
                suffix = " · 已是最新版本" if latest == cur else " · 有新版本，可点上方 GitHub 或到 Release 下载"
                text = f"GitHub 最新版本 {tag} · 更新日期 {date_s}{suffix}"
                _ui(lambda: update_lbl.config(text=text) if dlg.winfo_exists() else None)
            except Exception:
                _ui(lambda: update_lbl.config(text="检查更新失败（网络或 GitHub API 受限，可点上方 GitHub 地址查看）")
                    if dlg.winfo_exists() else None)

        def check_update():
            update_lbl.config(text="正在检查 GitHub 最新版本…")
            threading.Thread(target=_fetch_latest, daemon=True).start()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(14, 0))
        ClassicPillButton(row, text="检查更新", height=30, radius=7, font=self._font(9, "bold"),
                          parent_bg=s.surface, command=check_update).pack(side="left")
        ClassicPillButton(row, text="关闭", height=30, radius=7, font=self._font(9),
                          parent_bg=s.surface, command=dlg.destroy).pack(side="right")

        check_update()

    def _rebuild_all(self):
        for w in self.winfo_children():
            if not isinstance(w, tk.Menu):
                w.destroy()
        self._apply_theme_root()
        self._build_layout()
        self._switch_tab(self.current_tab)

    def _current_record(self) -> dict | None:
        records = self.store.get_load_records()
        if not records:
            return None
        if self.selected_roll_id:
            found = next((r for r in records if r["syncId"] == self.selected_roll_id), None)
            if found:
                return found
        self.selected_roll_id = records[0]["syncId"]
        return records[0]

    def _action_link_current_roll(self):
        rec = self._current_record()
        if rec:
            self._link_folder_for_roll(rec)

    def _action_write_current_exif(self):
        rec = self._current_record()
        if rec:
            self._run_write_exif(rec, self.store.get_frame_exif_for_record(rec))

    def _action_batch_gps_current(self):
        rec = self._current_record()
        if rec:
            self._batch_set_gps_dialog(rec)

    def _action_import_gpx_current(self):
        rec = self._current_record()
        if rec:
            self._import_gpx_for_roll(rec)

    def _action_import_csv_current(self):
        rec = self._current_record()
        if rec:
            self._import_csv_for_roll(rec)

    def _action_export_gpx_current(self):
        rec = self._current_record()
        if rec:
            self._export_gpx_for_roll(rec, self.store.get_frame_exif_for_record(rec))

    # =========================================================================
    # 纯正 经典 经典整体架构（全圆润银白微立体胶囊控件）
    # =========================================================================
    def _build_layout(self):
        s = self.skin
        self._ui_refs.clear()

        # 1. 顶部 经典 动作工具栏（自适应高度，绝不在高 DPI 下纵向裁切过滤器）
        self.top_bar = tk.Frame(self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1, padx=10, pady=4)
        self.top_bar.pack(side="top", fill="x")
        self._populate_top_bar()

        # 2. 先打包底部固定底栏与 19px 纤细钢蓝信息条，最后打包中部 expand 区域，
        #    彻底根治 1060×680 最小窗口下底栏被挤出裁切的问题（P1-C）！
        self.dock = tk.Frame(self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1, height=max(60, self._px(60)), padx=10, pady=4)
        self.dock.pack(side="bottom", fill="x")
        self.dock.pack_propagate(False)
        dock = self.dock

        bar_h = self._px(19)
        self.slim_blue_cv = tk.Canvas(self, height=bar_h, bg="#497CA7", highlightthickness=0, bd=0)
        self.slim_blue_cv.pack(side="bottom", fill="x")
        self._slim_blue_ref = render_classic_slim_blue_bar(2600, bar_h)
        self.slim_blue_cv.create_image(0, 0, anchor="nw", image=self._slim_blue_ref)
        self.slim_blue_text_id = self.slim_blue_cv.create_text(
            14, bar_h // 2, anchor="w",
            text=f"RollEase Desktop {APP_VERSION} · 单击缩略图按文件名顺序预览拍摄参数（不自动改写原图 EXIF）",
            font=self._font(8), fill="#FFFFFF",
        )

        # 3. 中部左右双沉孔立体框架 + 经典 标志性 7px 三点压纹分隔栏（最后 pack 占满剩余空间）
        mid_shell = tk.Frame(self, bg="#E5E7EB", padx=4, pady=4)
        mid_shell.pack(side="top", fill="both", expand=True)

        left_frame_outer, self.left_host = make_classic_sunken_pane(mid_shell, inner_bg=s.sidebar_bg)
        left_frame_outer.configure(width=self._px(216))
        left_frame_outer.pack_propagate(False)
        left_frame_outer.pack(side="left", fill="y")

        ClassicSplitter(mid_shell, left_frame_outer, min_w=self._px(176), max_w=self._px(400)).pack(side="left", fill="y")

        right_frame_outer, self.stage_host = make_classic_sunken_pane(mid_shell, inner_bg=s.bg)
        right_frame_outer.pack(side="left", fill="both", expand=True)

        # 左：白色沉孔「照片托盘 Photo Tray」
        tray_box = tk.Frame(dock, bg="#FFFFFF", highlightbackground="#B4BAC4", highlightthickness=1, width=self._px(236), height=self._px(48), padx=6, pady=2)
        tray_box.pack(side="left")
        tray_box.pack_propagate(False)

        thumb_holder = tk.Frame(tray_box, bg="#F0F2F5", width=self._px(50), height=self._px(38), highlightbackground="#C8CDD6", highlightthickness=1)
        thumb_holder.pack(side="left", padx=(0, 8))
        thumb_holder.pack_propagate(False)
        self.tray_thumb_lbl = tk.Label(thumb_holder, bg="#F0F2F5", text="—", font=self._font(8), fg="#9AA2AE")
        self.tray_thumb_lbl.pack(fill="both", expand=True)

        self.tray_info_lbl = tk.Label(
            tray_box, text="照片托盘\n单击缩略图预览", font=self._font(8),
            bg="#FFFFFF", fg=s.muted, justify="left", anchor="w",
        )
        self.tray_info_lbl.pack(side="left", fill="both", expand=True)

        # 中：1 个 Classic 经典翠绿主按钮（写入 EXIF+GPS）+ 2 个轻银次级动作
        act_dock = tk.Frame(dock, bg=s.chrome_bg)
        act_dock.pack(side="left", padx=(14, 10))

        ClassicPillButton(
            act_dock, text="写入 EXIF+GPS", icon=self.assets.get_classic_icon("exif", 16),
            variant="green", command=self._action_write_current_exif, height=self._px(30), radius=6,
            font=self._font(9, "bold"), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, 6))
        ClassicPillButton(
            act_dock, text="设 GPS", icon=self.assets.get_classic_icon("gps", 15),
            command=self._edit_selected_tray_gps, height=self._px(28), radius=5,
            font=self._font(8), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=3)
        ClassicPillButton(
            act_dock, text="导入 GPX", icon=self.assets.get_classic_icon("import_gpx", 15),
            command=self._action_import_gpx_current, height=self._px(28), radius=5,
            font=self._font(8), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=3)

        # 右：经典 冰蓝沉孔竖椭圆缩放滑块 + 右下角 4 格相连工具图标条
        right_dock = tk.Frame(dock, bg=s.chrome_bg)
        right_dock.pack(side="right")

        zoom_ic = render_classic_zoom_icon(18)
        self._ui_refs.append(zoom_ic)
        tk.Label(right_dock, image=zoom_ic, bg=s.chrome_bg).pack(side="left", padx=(0, 4))
        ClassicZoomSlider(
            right_dock, variable=self._thumb_size_var, min_val=0, max_val=100, width=146, height=26,
            command=self._on_zoom_changed, on_release=self._on_zoom_released, parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, 12))

        ClassicSegmentedBar(
            right_dock,
            items=[
                ("gps_tab", "", self.assets.get_classic_icon("gps", 16), False, lambda: self._switch_tab("gps")),
                ("map_open", "", self.assets.get_classic_icon("export_gpx", 16), False, self._open_selected_tray_map),
                ("stock_tab", "", self.assets.get_classic_icon("film_stock", 16), False, lambda: self._switch_tab("stock")),
                ("cam_tab", "", self.assets.get_classic_icon("camera", 16), False, lambda: self._switch_tab("cameras")),
            ],
            height=28,
            radius=5,
            parent_bg=s.chrome_bg,
        ).pack(side="left")

        self._build_classic_left_tree()

    def _populate_top_bar(self):
        """1:1 经典 顶栏：左为瓷白导入/同步/三态看图；右为翡翠绿图标「过滤器」+ 蓝框放大镜实时搜索框。"""
        s = self.skin
        for w in self.top_bar.winfo_children():
            w.destroy()

        ClassicPillButton(
            self.top_bar, text="导入照片", icon=self.assets.get_classic_icon("roll_folder", 18),
            variant="silver", command=self._import_local_photo_folder, height=self._px(29), radius=6,
            font=self._font(9, "bold"), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, 4), pady=3)

        ClassicPillButton(
            self.top_bar, text="扫码同步", icon=self.assets.get_classic_icon("sync", 18),
            variant="blue" if self.current_tab == "sync" else "silver",
            command=lambda: self._switch_tab("sync"), height=self._px(29), radius=6,
            font=self._font(9), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, 6), pady=3)

        tk.Frame(self.top_bar, bg=s.border, width=1, height=22).pack(side="left", padx=(0, 6), pady=6)

        ClassicSegmentedBar(
            self.top_bar,
            items=[
                ("grid", "大图平铺", None, self.current_tab == "albums" and self.view_mode == "grid", lambda: (self._set_view_mode("grid"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
                ("split", "分栏预览", None, self.current_tab == "albums" and self.view_mode == "split", lambda: (self._set_view_mode("split"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
                ("full", "单图看图", None, self.current_tab == "albums" and self.view_mode == "full", lambda: (self._set_view_mode("full"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
            ],
            height=self._px(29),
            radius=6,
            font=self._font(9),
            parent_bg=s.chrome_bg,
        ).pack(side="left", pady=3)

        ClassicSegmentedBar(
            self.top_bar,
            items=[
                ("small", "小", None, self.ui_scale == "small", lambda: self._set_ui_scale("small")),
                ("medium", "中", None, self.ui_scale == "medium", lambda: self._set_ui_scale("medium")),
                ("large", "大", None, self.ui_scale == "large", lambda: self._set_ui_scale("large")),
            ],
            height=self._px(27),
            radius=5,
            font=self._font(8),
            parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(6, 0), pady=3)

        # 右侧最右：经典 蓝框（#7BA3C7）实时搜索框 + 2× 浅蓝玻璃放大镜
        search_box = tk.Frame(self.top_bar, bg="#FFFFFF", highlightbackground="#7BA3C7", highlightthickness=1, padx=5, pady=3)
        search_box.pack(side="right", padx=(6, 0), pady=4)
        lens_ic = render_classic_search_lens(15)
        self._ui_refs.append(lens_ic)
        tk.Label(search_box, image=lens_ic, bg="#FFFFFF").pack(side="left", padx=(0, 4))
        ent = tk.Entry(search_box, textvariable=self._search_var, width=14, font=self._font(9), bg="#FFFFFF", fg=s.text, relief="flat")
        ent.pack(side="left")
        ent.bind("<Return>", lambda _e: self._apply_search_filter())
        self._search_entry = ent

        # 紧邻搜索框左侧：1:1 经典「过滤器」翡翠绿图标分段条（星标 / GPS / 笔记 / 已关联）
        ClassicFilterBar(
            self.top_bar,
            items=[
                ("star", "仅看星标照片", self._filter_only_starred, self._toggle_filter_starred),
                ("gps", "仅看含 GPS 坐标", self._filter_only_gps, self._toggle_filter_gps),
                ("notes", "仅看含拍摄笔记", self._filter_only_notes, self._toggle_filter_notes),
                ("linked", "仅看已关联目录", self._filter_only_linked, self._toggle_filter_linked),
            ],
            parent_bg=s.chrome_bg,
        ).pack(side="right", padx=(4, 2))

    def _on_search_changed(self):
        if self._search_debounce_job is not None:
            try:
                self.after_cancel(self._search_debounce_job)
            except Exception:
                pass
        # 只过滤左侧目录树，绝不重建顶栏，彻底根治打字 200ms 后搜索框焦点丢失（P1-E）！
        self._search_debounce_job = self.after(200, self._apply_search_filter)

    def _apply_search_filter(self):
        self._build_classic_left_tree()
        self._update_left_selection_styles()

    def _toggle_dark_slideshow(self):
        self._full_dark_backdrop = not self._full_dark_backdrop
        if self.current_tab == "albums" and self.view_mode == "full":
            self._render_classic_album_wall()

    def _toggle_filter_gps(self):
        self._filter_only_gps = not self._filter_only_gps
        self._populate_top_bar()
        self._refresh_view()

    def _toggle_filter_linked(self):
        self._filter_only_linked = not self._filter_only_linked
        self._populate_top_bar()
        self._refresh_view()

    def _toggle_filter_starred(self):
        self._filter_only_starred = not self._filter_only_starred
        self._populate_top_bar()
        self._refresh_view()

    def _toggle_filter_notes(self):
        self._filter_only_notes = not self._filter_only_notes
        self._populate_top_bar()
        self._refresh_view()

    @staticmethod
    def _record_remote_id(rec: dict) -> int | None:
        """统一获取 load_records 的帧级 EXIF 关联键（remoteId，向下兼容旧 dict 的 id）。"""
        rid = rec.get("remoteId")
        if rid is not None:
            return int(rid)
        rid2 = rec.get("id")
        return int(rid2) if rid2 is not None else None

    def _poll_lan_events(self):
        """主线程安全消费局域网后台线程事件（绝不跨线程调用 Tk，也不重建整页）。"""
        need_refresh = False
        while True:
            try:
                kind, payload = self._lan_event_queue.get_nowait()
            except queue.Empty:
                break
            if kind == "log":
                ts = datetime.datetime.now().strftime("%H:%M:%S")
                self._lan_logs.append(f"[{ts}] {payload}")
                self._lan_logs = self._lan_logs[-20:]
                if self._lan_log_lbl is not None and self._lan_log_lbl.winfo_exists():
                    self._lan_log_lbl.config(text="\n".join(self._lan_logs[-4:]))
            elif kind == "merged":
                need_refresh = True
        if need_refresh:
            self._refresh_view()
        if self.winfo_exists():
            self.after(150, self._poll_lan_events)

    def _dispatch_mousewheel(self, event):
        if isinstance(event.widget, ZoomPanCanvas):
            return
        cv = self._active_wheel_canvas
        if cv is not None and cv.winfo_exists():
            cv.yview_scroll(-1 * (event.delta // 120), "units")

    def _shortcut_zoom_canvas(self, action: str):
        if isinstance(self.focus_get(), tk.Entry):
            return
        zc = self._active_zoom_canvas
        if zc is None or not zc.winfo_exists():
            return
        if action == "in":
            zc.zoom_by(1.18, fast=False)
        elif action == "out":
            zc.zoom_by(1.0 / 1.18, fast=False)
        elif action == "fit":
            zc.set_fit()
        elif action == "100":
            zc.set_zoom(1.0, fast=False)

    def _bind_canvas_wheel(self, cv: tk.Canvas):
        cv.bind("<Enter>", lambda _e, c=cv: setattr(self, "_active_wheel_canvas", c))
        cv.bind("<Leave>", lambda _e, c=cv: setattr(self, "_active_wheel_canvas", None) if self._active_wheel_canvas is c else None)

    def _load_preview_pil(self, path: Path) -> Image.Image:
        """应用 EXIF 方向校正 + 非破坏性旋转缓存，加载后立即释放原图文件句柄。"""
        with Image.open(path) as raw:
            im = ImageOps.exif_transpose(raw).copy()
        deg = self.store.get_photo_rotations().get(str(path.resolve()).lower(), 0)
        if deg:
            im = im.rotate(-deg, expand=True)
        return im

    def _get_base_preview_pil(self, path: Path) -> Image.Image:
        """缓存单张 640px 内存预览图，拖动缩放滑块时零磁盘 I/O、毫秒级响应。"""
        key_str = str(path.resolve()).lower()
        mtime_ns = path.stat().st_mtime_ns
        rot = self.store.get_photo_rotations().get(key_str, 0)
        ck = (key_str, mtime_ns, rot)
        cached = self._preview_pil_cache.get(ck)
        if cached is not None:
            self._preview_pil_cache.move_to_end(ck)
            return cached
        im = self._load_preview_pil(path)
        if max(im.width, im.height) > 640:
            im.thumbnail((640, 640), Image.LANCZOS)
        self._preview_pil_cache[ck] = im
        while len(self._preview_pil_cache) > 160:
            self._preview_pil_cache.popitem(last=False)
        return im

    def _get_cached_thumb(self, path: Path, thumb_w: int, thumb_h: int, fast: bool = False) -> ImageTk.PhotoImage:
        key_str = str(path.resolve()).lower()
        mtime_ns = path.stat().st_mtime_ns
        rot = self.store.get_photo_rotations().get(key_str, 0)
        # 量化尺寸到 4px 步进，提高缓存命中率
        qw = max(32, (thumb_w // 4) * 4)
        qh = max(24, (thumb_h // 4) * 4)
        ck = (key_str, mtime_ns, qw, qh, rot)
        if not fast:
            cached = self._thumb_cache.get(ck)
            if cached is not None:
                self._thumb_cache.move_to_end(ck)
                return cached
        base = self._get_base_preview_pil(path)
        im = base.copy()
        resamp = Image.Resampling.BILINEAR if fast else Image.Resampling.LANCZOS
        im.thumbnail((thumb_w, thumb_h), resamp)
        tk_im = ImageTk.PhotoImage(im)
        if not fast:
            self._thumb_cache[ck] = tk_im
            while len(self._thumb_cache) > 600:
                self._thumb_cache.popitem(last=False)
        return tk_im

    def _shortcut_star_selected(self):
        if isinstance(self.focus_get(), tk.Entry) or not self.selected_photo_path:
            return
        self.store.toggle_photo_star(self.selected_photo_path)
        if self.current_tab == "albums":
            if self.view_mode == "full" and self._full_viewer_ui is not None and self.selected_frame_no:
                self._update_full_viewer_inplace(self.selected_frame_no, reset_zoom=False)
            elif not self._filter_only_starred and self._active_refresh_single_cb and self.selected_frame_no:
                self._active_refresh_single_cb(self.selected_frame_no, self.selected_photo_path)
            else:
                self._render_classic_album_wall()

    def _shortcut_rotate_selected(self, delta_deg: int):
        if isinstance(self.focus_get(), tk.Entry) or not self.selected_photo_path:
            return
        self.store.rotate_photo_preview(self.selected_photo_path, delta_deg)
        if self.current_tab == "albums":
            if self.view_mode == "full" and self._full_viewer_ui is not None and self.selected_frame_no:
                self._update_full_viewer_inplace(self.selected_frame_no, reset_zoom=True)
            elif self._active_refresh_single_cb and self.selected_frame_no:
                self._active_refresh_single_cb(self.selected_frame_no, self.selected_photo_path)
            else:
                self._render_classic_album_wall()

    def _show_roll_context_menu(self, event, rec: dict):
        bucket = classify_roll_bucket(rec)
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        menu = tk.Menu(self, tearoff=0)
        if album_dir:
            menu.add_command(label="在资源管理器中打开文件夹", command=lambda d=album_dir: os.startfile(str(d)))
        if bucket == "unsynced_album":
            menu.add_command(label="匹配手机拍摄信息 -> 归入胶卷相册", command=lambda r=rec: self._match_phone_roll_dialog(r))
        elif bucket == "unsynced_info":
            menu.add_command(label="匹配本地相册 -> 归入胶卷相册", command=lambda r=rec: self._match_local_album_dialog(r))
        elif bucket == "matched":
            menu.add_command(label="手动写入 EXIF + GPS", command=lambda r=rec: self._run_write_exif(r, self.store.get_frame_exif_for_record(r)))
            menu.add_command(label="解除相册与手机信息绑定", command=lambda r=rec: self._confirm_unbind_roll(r))
        menu.add_command(label="编辑卷信息...", command=lambda r=rec: self._edit_roll_meta_dialog(r))
        menu.add_separator()
        menu.add_command(label="从相册库移除（不删硬盘原图）", command=lambda r=rec: self._confirm_delete_roll(r))
        menu.tk_popup(event.x_root, event.y_root)

    def _confirm_unbind_roll(self, rec: dict):
        if not messagebox.askyesno("解除绑定", f"确定解除「{rec['filmName']}」与本地文件夹的绑定？\n\n记录会退回「未同步信息」，硬盘原图不受任何影响。"):
            return
        self.store.unbind_roll_folder(rec["syncId"])
        self._refresh_view()

    def _confirm_delete_roll(self, rec: dict):
        if not messagebox.askyesno("从相册库移除", f"确定从桌面端相册库移除「{rec['filmName']}」？\n\n（仅移除软件内的记录，绝不会删除你硬盘上的任何照片文件）"):
            return
        self.store.delete_roll_record(rec["syncId"])
        if self.selected_roll_id == rec["syncId"]:
            self.selected_roll_id = None
            self.selected_frame_no = None
            self.selected_photo_path = None
        self._refresh_view()

    def _show_photo_context_menu(self, event, rec: dict, frame_no: int, path: Path, fmeta: dict | None):
        starred = str(path.resolve()).lower() in self.store.get_starred_photos()
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="单图看图", command=lambda: (setattr(self, "selected_frame_no", frame_no), setattr(self, "selected_photo_path", path), self._set_view_mode("full")))
        menu.add_command(label=("取消星标 (S)" if starred else "标星精选 (S)"), command=lambda p=path, f=frame_no: (self.store.toggle_photo_star(p), self._active_refresh_single_cb(f, p) if (not self._filter_only_starred and self._active_refresh_single_cb) else self._render_classic_album_wall()))
        menu.add_separator()
        menu.add_command(label="左转 90°（仅预览）", command=lambda p=path, f=frame_no: (self.store.rotate_photo_preview(p, -90), self._active_refresh_single_cb(f, p) if self._active_refresh_single_cb else self._render_classic_album_wall()))
        menu.add_command(label="右转 90°（仅预览 · R）", command=lambda p=path, f=frame_no: (self.store.rotate_photo_preview(p, 90), self._active_refresh_single_cb(f, p) if self._active_refresh_single_cb else self._render_classic_album_wall()))
        menu.add_separator()
        menu.add_command(label="编辑本帧 GPS...", command=lambda: self._edit_single_frame_gps_dialog(rec, frame_no, fmeta))
        if fmeta and fmeta.get("latitude") is not None and fmeta.get("longitude") is not None:
            menu.add_command(label="在地图中查看", command=lambda: self._open_gps_in_map(float(fmeta["latitude"]), float(fmeta["longitude"])))
        menu.add_command(label="在资源管理器中定位此照片", command=lambda p=path: subprocess.run(["explorer", "/select,", str(p)], check=False))
        menu.tk_popup(event.x_root, event.y_root)

    def _on_zoom_changed(self, _val=None):
        if self.current_tab != "albums":
            return
        if self._zoom_refresh_job is not None:
            try:
                self.after_cancel(self._zoom_refresh_job)
            except Exception:
                pass
        if self._active_grid_resize_cb is not None:
            # 拖动过程中 28ms 极速就地缩放（不销毁页面、零磁盘 I/O）
            self._zoom_refresh_job = self.after(28, lambda: self._active_grid_resize_cb(True) if self._active_grid_resize_cb else None)
        else:
            self._zoom_refresh_job = self.after(80, self._render_classic_album_wall)

    def _on_zoom_released(self, _val=None):
        if self.current_tab != "albums":
            return
        if self._zoom_refresh_job is not None:
            try:
                self.after_cancel(self._zoom_refresh_job)
            except Exception:
                pass
            self._zoom_refresh_job = None
        if self._active_grid_resize_cb is not None:
            # 松手后用 LANCZOS 做一次最终高清重采样
            self._active_grid_resize_cb(False)

    # =========================================================================
    # 左侧 经典 目录树（纯净只放照片文件夹分类，工具全在顶栏/底栏；支持右键菜单）
    # =========================================================================
    def _build_classic_left_tree(self):
        s = self.skin
        sel_bg = s.accent  # 官方 经典 #25648B 深海青蓝选中条
        hov_bg = s.accent_soft  # 官方 经典 #83A7BD 悬停青蓝

        self._left_row_registry.clear()
        for w in self.left_host.winfo_children():
            w.destroy()

        cv = tk.Canvas(self.left_host, bg=s.sidebar_bg, highlightthickness=0)
        sb = ClassicScrollbar(self.left_host, command=cv.yview, width=15, parent_bg=s.sidebar_bg)
        inner = tk.Frame(cv, bg=s.sidebar_bg)
        win_id = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(win_id, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(cv)

        def _is_row_selected(kind: str, key: str) -> bool:
            if kind == "roll":
                return self.current_tab == "albums" and self.selected_roll_id == key
            return self.current_tab == key

        def _paint_row(row_w: tk.Frame, lbl_w: tk.Label, cnt_w: tk.Label | None, ic_w: tk.Label | None, state: str):
            if not row_w.winfo_exists():
                return
            if state == "selected":
                bg, fg, cfg = sel_bg, "#FFFFFF", "#E6F0F7"
            elif state == "hover":
                bg, fg, cfg = hov_bg, "#FFFFFF", "#EEF6FA"
            else:
                bg, fg, cfg = s.sidebar_bg, s.text, s.muted
            row_w.config(bg=bg)
            lbl_w.config(bg=bg, fg=fg)
            if cnt_w is not None:
                cnt_w.config(bg=bg, fg=cfg)
            if ic_w is not None:
                ic_w.config(bg=bg)

        hovered_entry: list = [None]  # 单一悬停态追踪器：行内移动零 Tk 重绘，切行原子切换，彻底根治任何 DPI 下的悬停抖动！

        def _set_hovered(entry):
            if hovered_entry[0] is entry:
                return
            prev = hovered_entry[0]
            hovered_entry[0] = entry
            if prev is not None:
                pk, pkey, prw, plb, pcl, pic = prev
                if not _is_row_selected(pk, pkey):
                    _paint_row(prw, plb, pcl, pic, "normal")
            if entry is not None:
                nk, nkey, nrw, nlb, ncl, nic = entry
                if not _is_row_selected(nk, nkey):
                    _paint_row(nrw, nlb, ncl, nic, "hover")

        def _on_tree_leave(e):
            if not cv.winfo_exists():
                return
            rx, ry = cv.winfo_rootx(), cv.winfo_rooty()
            if rx <= e.x_root < rx + cv.winfo_width() and ry <= e.y_root < ry + cv.winfo_height():
                return
            _set_hovered(None)

        cv.bind("<Leave>", _on_tree_leave, add="+")

        def _bind_row_hover(kind: str, key: str, row_w: tk.Frame, lbl_w: tk.Label, cnt_w: tk.Label | None, ic_w: tk.Label | None):
            entry = (kind, key, row_w, lbl_w, cnt_w, ic_w)
            for w in [w for w in (row_w, lbl_w, cnt_w, ic_w) if w is not None]:
                w.bind("<Enter>", lambda _e, ent=entry: _set_hovered(ent))
            self._left_row_registry.append(entry)

        records = self.store.get_load_records()
        q = self._search_var.get().strip().lower()
        matched_list: list[tuple[dict, int]] = []
        unsynced_albums: list[tuple[dict, int]] = []
        unsynced_infos: list[tuple[dict, int]] = []

        for r in records:
            exifs = self.store.get_frame_exif_for_record(r)
            g_cnt = sum(1 for e in exifs if e.get("latitude") is not None and e.get("longitude") is not None)
            if self._filter_only_gps and g_cnt == 0:
                continue
            if self._filter_only_notes and not (r.get("shootNote") or "").strip():
                continue
            if self._filter_only_linked and not r.get("albumRelPath"):
                continue
            if q and q not in r["filmName"].lower() and q not in r["camera"].lower() and q not in (r.get("shootNote") or "").lower():
                continue
            bucket = classify_roll_bucket(r)
            if bucket == "matched":
                matched_list.append((r, g_cnt))
            elif bucket == "unsynced_album":
                unsynced_albums.append((r, g_cnt))
            else:
                unsynced_infos.append((r, g_cnt))

        def _toggle_sec(sec_key: str):
            if sec_key in self._collapsed_sections:
                self._collapsed_sections.remove(sec_key)
            else:
                self._collapsed_sections.add(sec_key)
            self._build_classic_left_tree()

        def _add_sidebar_row(
            kind: str,
            key: str,
            label_text: str,
            icon_name: str,
            badge_text: str = "",
            on_click=None,
            on_right_click=None,
        ):
            """左侧导航栏所有条目（快捷访问 / 胶卷相册 / 暗房工具）统一构建入口，100% 复用同一套零抖动悬停逻辑。"""
            is_sel = _is_row_selected(kind, key)
            row_bg = sel_bg if is_sel else s.sidebar_bg
            row_fg = "#FFFFFF" if is_sel else s.text
            cnt_fg = "#E6F0F7" if is_sel else s.muted
            row = tk.Frame(inner, bg=row_bg, padx=12, pady=2, height=self._px(22), cursor="hand2")
            row.pack(fill="x")
            ic = self.assets.get_classic_icon(icon_name, 16)
            ic_lbl = tk.Label(row, image=ic, bg=row_bg) if ic else None
            if ic_lbl:
                ic_lbl.pack(side="left", padx=(0, 6))
            lbl = tk.Label(row, text=label_text, font=self._font(9), bg=row_bg, fg=row_fg, anchor="w")
            lbl.pack(side="left", fill="x", expand=True)
            cnt_lbl = tk.Label(row, text=badge_text, font=self._font(8), bg=row_bg, fg=cnt_fg) if badge_text else None
            if cnt_lbl:
                cnt_lbl.pack(side="right")
            targets = [w for w in (row, lbl, cnt_lbl, ic_lbl) if w is not None]
            for w in targets:
                if on_click is not None:
                    w.bind("<Button-1>", on_click)
                if on_right_click is not None:
                    w.bind("<Button-3>", on_right_click)
            _bind_row_hover(kind, key, row, lbl, cnt_lbl, ic_lbl)

        def _add_section_header(sec_key: str, title: str):
            is_col = sec_key in self._collapsed_sections
            hdr_w = ClassicSectionHeader(
                inner,
                text=title,
                collapsed=is_col,
                on_toggle=lambda k=sec_key: _toggle_sec(k),
                height=self._px(25),
            )
            hdr_w.pack(fill="x")
            hdr_w.bind("<Enter>", lambda _e: _set_hovered(None), add="+")
            return is_col

        def _render_roll_rows(items: list[tuple[dict, int]], icon_name: str, group_by_year: bool = False):
            last_year = None
            for r, _g_cnt in items:
                if group_by_year:
                    yr = fmt_year(r.get("loadedDateMillis"))
                    if yr != last_year:
                        last_year = yr
                        yr_row = tk.Frame(inner, bg=s.sidebar_bg, padx=8, pady=2)
                        yr_row.pack(fill="x")
                        yr_row.bind("<Enter>", lambda _e: _set_hovered(None))
                        tk.Label(yr_row, text=yr, font=("Segoe UI", self._pt(8)), bg=s.sidebar_bg, fg="#858C96").pack(side="left", padx=(0, 6))
                        tk.Frame(yr_row, bg="#D4D7DD", height=1).pack(side="left", fill="x", expand=True, pady=5)
                disp_name = r["filmName"] if len(r["filmName"]) <= 13 else (r["filmName"][:12] + "…")

                def _pick(_e=None, sid=r["syncId"]):
                    self.selected_roll_id = sid
                    self.selected_frame_no = None
                    self.selected_photo_path = None
                    self._full_zoom = 0.0
                    self._switch_tab("albums")

                _add_sidebar_row(
                    "roll",
                    r["syncId"],
                    disp_name,
                    icon_name,
                    badge_text=f"({r.get('shotCount', 0)})",
                    on_click=_pick,
                    on_right_click=lambda e, rec_item=r: self._show_roll_context_menu(e, rec_item),
                )

        # 左侧顶部：经典 经典「快捷访问」（与胶卷相册共用 100% 同一套 _add_sidebar_row 实现）
        if not _add_section_header("quick", "快捷访问"):
            starred_total = len(self.store.get_starred_photos())
            linked_recs = [r for r in records if r.get("albumRelPath")]

            def _open_recent(_e=None):
                self._filter_only_starred = False
                if linked_recs:
                    self.selected_roll_id = linked_recs[0]["syncId"]
                self._populate_top_bar()
                self._switch_tab("albums")

            def _open_starred(_e=None):
                self._filter_only_starred = True
                starred_set_all = self.store.get_starred_photos()
                for r in linked_recs:
                    d = self.store.resolve_album_dir(r.get("albumRelPath"))
                    if d and any(str(p.resolve()).lower() in starred_set_all for p in list_roll_photos(d)):
                        self.selected_roll_id = r["syncId"]
                        break
                self._populate_top_bar()
                self._switch_tab("albums")

            _add_sidebar_row("quick", "quick_recent", "最近更新", "roll_folder", badge_text=f"({len(linked_recs)})", on_click=_open_recent)
            _add_sidebar_row("quick", "quick_star", "星标精选", "exif", badge_text=f"({starred_total})", on_click=_open_starred)

        # 左侧相片文件夹分类（胶卷相册 / 未同步相册 / 未同步信息）
        for sec_key, sec_title, sec_items, sec_ic, by_year in [
            ("matched", f"胶卷相册 ({len(matched_list)})", matched_list, "roll_folder", True),
            ("unsynced_album", f"未同步相册 ({len(unsynced_albums)})", unsynced_albums, "roll_folder", False),
            ("unsynced_info", f"未同步信息 ({len(unsynced_infos)})", unsynced_infos, "sync", False),
        ]:
            if not _add_section_header(sec_key, sec_title):
                _render_roll_rows(sec_items, sec_ic, group_by_year=by_year)

        # 左侧下方：暗房工具与同步（与胶卷相册共用 100% 同一套 _add_sidebar_row 实现）
        if not _add_section_header("tools", "暗房工具与同步"):
            stock_cnt = len(self.store.get_films(in_stock_only=True))
            cam_cnt = len(self.store.get_cameras())
            for tab_id, label_txt, ic_name, badge in [
                ("darkroom", "翻拍冲扫暗房", "exif", ""),
                ("gps", "GPS 坐标台", "gps", ""),
                ("stock", "胶卷库存", "film_stock", f"({stock_cnt})"),
                ("cameras", "我的相机库", "camera", f"({cam_cnt})"),
                ("sync", "局域网扫码同步", "sync", ""),
            ]:
                _add_sidebar_row("tab", tab_id, label_txt, ic_name, badge_text=badge, on_click=lambda _e, tid=tab_id: self._switch_tab(tid))

    def _update_left_selection_styles(self):
        """就地更新左侧导航栏选中高亮，不销毁重建任何控件，彻底消除切页闪白与滚动条回弹。"""
        s = self.skin
        sel_bg = s.accent
        for kind, key, row_w, lbl_w, cnt_w, ic_w in self._left_row_registry:
            if not row_w.winfo_exists():
                continue
            is_sel = (self.current_tab == "albums" and self.selected_roll_id == key) if kind == "roll" else (self.current_tab == key)
            bg = sel_bg if is_sel else s.sidebar_bg
            fg = "#FFFFFF" if is_sel else s.text
            cfg = "#E6F0F7" if is_sel else s.muted
            row_w.config(bg=bg)
            lbl_w.config(bg=bg, fg=fg)
            if cnt_w is not None:
                cnt_w.config(bg=bg, fg=cfg)
            if ic_w is not None:
                ic_w.config(bg=bg)

    def _refresh_view(self):
        self._build_classic_left_tree()
        self._switch_tab(self.current_tab)

    def _switch_tab(self, tab_id: str):
        self.current_tab = tab_id
        if hasattr(self, "top_bar"):
            self._populate_top_bar()
        for w in self.stage_host.winfo_children():
            w.destroy()
        self._thumb_refs.clear()
        if not self._left_row_registry:
            self._build_classic_left_tree()

        if tab_id == "albums":
            self._render_classic_album_wall()
        elif tab_id == "darkroom":
            self._render_darkroom_tab()
        elif tab_id == "gps":
            self._render_gps_tab()
        elif tab_id == "stock":
            self._render_stock_tab()
        elif tab_id == "cameras":
            self._render_cameras_tab()
        elif tab_id == "sync":
            self._render_sync_tab()

        self._update_left_selection_styles()

    # =========================================================================
    # 1. 经典右侧相册墙
    # =========================================================================
    def _update_blue_bar_and_tray(self, rec: dict | None, frame_no: int | None, path: Path | None, fmeta: dict | None, notes: list[str]):
        s = self.skin
        res_txt = ""
        if path and path.exists():
            try:
                # 只读文件头获取分辨率 + 复用 640px 缓存生成托盘缩略图，避免单次点击对大 TIFF 重复整图解码（P2-H）
                with Image.open(path) as raw_hdr:
                    res_txt = f"{raw_hdr.width}×{raw_hdr.height}"
                self._tray_thumb_ref = self._get_cached_thumb(path, 50, 38, fast=False)
                self.tray_thumb_lbl.config(image=self._tray_thumb_ref, text="", bg="#FFFFFF")
            except Exception:
                self.tray_thumb_lbl.config(image="", text="—", bg="#F0F2F5")
        else:
            self.tray_thumb_lbl.config(image="", text="—", bg="#F0F2F5")

        if rec and frame_no:
            specs = extract_frame_shooting_specs(notes, fmeta)
            spec_bits = [b for b in (specs["lens"], specs["aperture"], specs["shutter"], specs["iso"]) if b]
            spec_str = " · ".join(spec_bits)
            gps_txt = f"GPS {specs['gps']}" if specs["gps"] else "无 GPS"
            name_txt = path.name if path else f"第 #{frame_no:02d} 帧"
            bar_parts = [f"#{frame_no:02d} {name_txt}"]
            if spec_str:
                bar_parts.append(spec_str)
            if res_txt:
                bar_parts.append(res_txt)
            bar_parts.append(gps_txt)
            bar_parts.append("预览匹配 · 未写EXIF")
            self.slim_blue_cv.itemconfig(self.slim_blue_text_id, text="   |   ".join(bar_parts))

            second_raw = spec_str or (specs["note"][:18] if specs["note"] else gps_txt)
            second_line = second_raw if len(second_raw) <= 15 else (second_raw[:14] + "…")
            short_n = name_txt if len(name_txt) <= 11 else (name_txt[:10] + "…")
            if len(self.selected_frames) > 1:
                self.tray_info_lbl.config(text=f"已选 {len(self.selected_frames)} 张 (#{frame_no:02d})\n{second_line}", fg=s.text)
            else:
                self.tray_info_lbl.config(text=f"#{frame_no:02d} · {short_n}\n{second_line}", fg=s.text)
        else:
            self.slim_blue_cv.itemconfig(self.slim_blue_text_id, text=f"RollEase Desktop {APP_VERSION} · 单击缩略图按文件名顺序预览拍摄参数（不自动改写原图 EXIF）")
            self.tray_info_lbl.config(text="照片托盘\n单击缩略图预览", fg=s.muted)

    def _edit_selected_tray_gps(self):
        rec = self._current_record()
        if not rec:
            return
        fno = self.selected_frame_no or 1
        exifs = {int(e["frame"]): e for e in self.store.get_frame_exif_for_record(rec)}
        self._edit_single_frame_gps_dialog(rec, fno, exifs.get(fno))

    def _open_selected_tray_map(self):
        rec = self._current_record()
        if not rec or not self.selected_frame_no:
            messagebox.showinfo("提示", "请先单击选中一张照片。")
            return
        exifs = {int(e["frame"]): e for e in self.store.get_frame_exif_for_record(rec)}
        fm = exifs.get(self.selected_frame_no)
        if not fm or fm.get("latitude") is None or fm.get("longitude") is None:
            messagebox.showinfo("暂无 GPS", f"第 #{self.selected_frame_no:02d} 帧暂无 GPS，请先点击底部「设 GPS」或「导入 GPX」。")
            return
        self._open_gps_in_map(float(fm["latitude"]), float(fm["longitude"]))

    def _set_view_mode(self, mode: str):
        if mode not in ("split", "grid", "full"):
            return
        if mode != "full":
            self._last_non_full_mode = mode
        self.view_mode = mode
        if hasattr(self, "top_bar"):
            self._populate_top_bar()
        if self.current_tab == "albums":
            self._render_classic_album_wall()

    def _exit_fullscreen_mode(self):
        if self.current_tab == "albums" and self.view_mode == "full":
            self._set_view_mode(self._last_non_full_mode)

    def _step_selected_photo(self, delta: int):
        if self.current_tab != "albums":
            return
        # 避免在输入框打字时触发左右翻页
        if isinstance(self.focus_get(), tk.Entry):
            return
        rec = self._current_record()
        if not rec:
            return
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        photos = list_roll_photos(album_dir) if album_dir else []
        if not photos:
            return
        cur = self.selected_frame_no or 1
        nxt = max(1, min(len(photos), cur + delta))
        if nxt != cur:
            self.selected_frame_no = nxt
            self.selected_photo_path = photos[nxt - 1]
            if self.view_mode == "full":
                if self._full_viewer_ui is not None:
                    self._update_full_viewer_inplace(nxt, reset_zoom=True)
                else:
                    self._render_classic_album_wall()
            elif hasattr(self, "_active_select_cb") and self._active_select_cb:
                self._active_select_cb(nxt, photos[nxt - 1])

    def _render_classic_album_wall(self):
        s = self.skin
        self._active_select_cb = None
        self._active_select_all_cb = None
        self._active_grid_resize_cb = None
        self._active_refresh_single_cb = None
        self._active_zoom_canvas = None
        self._full_viewer_ui = None
        for w in self.stage_host.winfo_children():
            w.destroy()
        self._thumb_refs.clear()

        rec = self._current_record()
        if not rec:
            self._update_blue_bar_and_tray(None, None, None, None, [])
            empty = tk.Frame(self.stage_host, bg=s.bg)
            empty.pack(expand=True)
            tk.Label(
                empty,
                text="像 Classic 一样，先导入电脑里存放冲洗好胶片照片的文件夹吧！\n\n支持选择单卷照片目录，或直接选择整个「胶片成片总目录」（自动识别所有子卷）。\n导入后，随时可通过「扫码同步」或「导入手机拍摄信息」把相机、胶卷型号、笔记与 GPS 匹配写入 EXIF。",
                font=("Microsoft YaHei UI", 10),
                bg=s.bg,
                fg=s.muted,
                justify="center",
            ).pack(pady=(0, 16))
            btn_bar = tk.Frame(empty, bg=s.bg)
            btn_bar.pack()
            ClassicPillButton(
                btn_bar, text="导入本地照片文件夹", icon=self.assets.get_classic_icon("roll_folder", 20),
                variant="green", height=38, radius=9, font=("Microsoft YaHei UI", 10, "bold"), parent_bg=s.bg,
                command=self._import_local_photo_folder,
            ).pack(side="left", padx=6)
            ClassicPillButton(
                btn_bar, text="局域网扫码导入手机信息", icon=self.assets.get_classic_icon("sync", 20),
                variant="blue", height=38, radius=9, font=("Microsoft YaHei UI", 10), parent_bg=s.bg,
                command=lambda: self._switch_tab("sync"),
            ).pack(side="left", padx=6)
            return

        frame_exif = self.store.get_frame_exif_for_record(rec)
        exif_by_frame = {int(e["frame"]): e for e in frame_exif}
        gps_count = sum(1 for e in frame_exif if e.get("latitude") is not None and e.get("longitude") is not None)
        frame_map, roll_notes = parse_notes_by_frame(rec.get("shootNote"))
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        photos = list_roll_photos(album_dir) if album_dir else []

        # 模式 3：内嵌全屏看图模式（无弹出窗口！）
        if self.view_mode == "full" and photos:
            fno = self.selected_frame_no if (self.selected_frame_no and self.selected_frame_no <= len(photos)) else 1
            self.selected_frame_no = fno
            self.selected_photo_path = photos[fno - 1]
            self._render_inline_fullscreen_viewer(rec, photos, fno, frame_map, exif_by_frame)
            return

        hdr = tk.Frame(self.stage_host, bg=s.bg, padx=22, pady=10)
        hdr.pack(fill="x")

        # 第 1 行（grid）：左为 Georgia 标题，右为主操作按钮（绿按钮），永不与次级链接抢宽度
        top_row = tk.Frame(hdr, bg=s.bg)
        top_row.pack(fill="x")
        top_row.columnconfigure(0, weight=1)

        # 官方 经典 constants.ui: alayout_titleFont=Georgia, alayout_titleSize=20, alayout_titleColor=#634B45
        tk.Label(top_row, text=rec["filmName"], font=self._font(20, family="Georgia"), bg=s.bg, fg="#634B45", anchor="w").grid(row=0, column=0, sticky="ew", padx=(0, 10))

        bucket = classify_roll_bucket(rec)
        if bucket == "unsynced_album":
            ClassicPillButton(top_row, text="匹配手机信息 → 归入胶卷相册", icon=self.assets.get_classic_icon("sync", 15), variant="green", command=lambda: self._match_phone_roll_dialog(rec), height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg).grid(row=0, column=1, sticky="e")
        elif bucket == "unsynced_info":
            ClassicPillButton(top_row, text="匹配本地相册 → 归入胶卷相册", icon=self.assets.get_classic_icon("roll_folder", 15), variant="green", command=lambda: self._match_local_album_dialog(rec), height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg).grid(row=0, column=1, sticky="e")

        # 第 2 行（grid）：左为拍摄日期/相机/张数/GPS 副标题，右为 4 个紧凑操作链接，任何窗口宽度零裁切
        sub_row = tk.Frame(hdr, bg=s.bg)
        sub_row.pack(fill="x", pady=(3, 0))
        sub_row.columnconfigure(0, weight=1)
        sub_txt = f"{fmt_date(rec.get('loadedDateMillis'))}  ·  {rec['camera']}  ·  {len(photos) if photos else rec.get('shotCount', 0)} 张  ·  GPS {gps_count} 帧"
        tk.Label(sub_row, text=sub_txt, font=self._font(9), bg=s.bg, fg=s.muted, anchor="w").grid(row=0, column=0, sticky="ew", padx=(0, 10))

        link_box = tk.Frame(sub_row, bg=s.bg)
        link_box.grid(row=0, column=1, sticky="e")
        for link_txt, link_cmd in [
            ("编辑卷信息", lambda: self._edit_roll_meta_dialog(rec)),
            ("批量设GPS", lambda: self._batch_set_gps_dialog(rec)),
            ("导入GPX", lambda: self._import_gpx_for_roll(rec)),
        ]:
            lnk = tk.Label(link_box, text=link_txt, font=self._font(9), bg=s.bg, fg="#25648B", cursor="hand2")
            lnk.pack(side="left", padx=6)
            lnk.bind("<Button-1>", lambda _e, fn=link_cmd: fn())
        if album_dir:
            if photos:
                lnk_align = tk.Label(link_box, text="底片页对齐", font=self._font(9, "bold"), bg=s.bg, fg="#1B6E41", cursor="hand2")
                lnk_align.pack(side="left", padx=6)
                lnk_align.bind("<Button-1>", lambda _e, r=rec, d=album_dir, ps=photos: self._contact_sheet_align_dialog(r, d, ps))
            lnk_dir = tk.Label(link_box, text="打开目录", font=self._font(9), bg=s.bg, fg="#25648B", cursor="hand2")
            lnk_dir.pack(side="left", padx=(6, 0))
            lnk_dir.bind("<Button-1>", lambda _e, d=album_dir: os.startfile(str(d)))

        if roll_notes:
            tk.Label(hdr, text="  |  ".join(roll_notes), font=("Microsoft YaHei UI", 8), bg=s.bg, fg=s.muted, anchor="w").pack(fill="x", pady=(4, 0))
        tk.Frame(self.stage_host, bg="#E6E8EC", height=1).pack(fill="x", padx=24)

        if not album_dir or not photos:
            self._update_blue_bar_and_tray(rec, None, None, None, [])
            empty = tk.Frame(self.stage_host, bg=s.bg)
            empty.pack(expand=True)
            tk.Label(
                empty,
                text="这一卷还没有关联本地冲扫成片文件夹\n\n点击上方「匹配本地相册 → 归入胶卷相册」即可按文件名顺序自动匹配逐帧快门、镜头、笔记与 GPS。",
                font=("Microsoft YaHei UI", 10),
                bg=s.bg,
                fg=s.muted,
                justify="center",
            ).pack(pady=14)
            return

        if self.view_mode == "split":
            # 分栏预览模式（左自适应网格，拉满缩放时单张放大至分栏全宽竖排 + 右侧大预览）
            split_pane = tk.PanedWindow(self.stage_host, orient="horizontal", bg=s.border, sashwidth=5, relief="flat")
            split_pane.pack(fill="both", expand=True, padx=10, pady=(6, 6))

            left_grid_wrap = tk.Frame(split_pane, bg=s.bg)
            split_pane.add(left_grid_wrap, minsize=340, width=480)

            right_preview_wrap = tk.Frame(split_pane, bg=s.surface, highlightbackground=s.border, highlightthickness=1)
            split_pane.add(right_preview_wrap, minsize=400)

            self._build_photo_grid_into(
                left_grid_wrap, rec, photos, exif_by_frame, frame_map,
                right_preview_host=right_preview_wrap,
            )
        else:
            # 默认模式：经典 纯白全宽自适应平铺（整卷胶片自适应铺满整个屏幕宽度）
            self._build_photo_grid_into(
                self.stage_host, rec, photos, exif_by_frame, frame_map,
                right_preview_host=None,
            )

    def _build_photo_grid_into(
        self,
        parent: tk.Misc,
        rec: dict,
        photos: list[Path],
        exif_by_frame: dict[int, dict],
        frame_map: dict[int, list[str]],
        right_preview_host: tk.Frame | None = None,
    ):
        s = self.skin
        is_split = right_preview_host is not None

        scroll_cv = tk.Canvas(parent, bg=s.bg, highlightthickness=0)
        vsb = ClassicScrollbar(parent, command=scroll_cv.yview, width=15, parent_bg=s.bg)
        grid_host = tk.Frame(scroll_cv, bg=s.bg, padx=14, pady=10)
        grid_win_id = scroll_cv.create_window((0, 0), window=grid_host, anchor="nw")
        grid_host.bind("<Configure>", lambda _e: scroll_cv.configure(scrollregion=scroll_cv.bbox("all")))
        scroll_cv.configure(yscrollcommand=vsb.set)
        scroll_cv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self._bind_canvas_wheel(scroll_cv)

        starred_set = self.store.get_starred_photos()
        display_items = [
            (idx, p)
            for idx, p in enumerate(photos, start=1)
            if not self._filter_only_starred or str(p.resolve()).lower() in starred_set
        ]
        if not display_items:
            tk.Label(grid_host, text="本卷暂无星标照片（选中照片按 S 或右键标星）。", font=("Microsoft YaHei UI", 10), bg=s.bg, fg=s.muted, pady=30).pack()
            return

        cell_frames: dict[int, tk.Frame] = {}
        card_entries: list[tuple[int, Path, tk.Frame, tk.Frame, tk.Label]] = []
        card_by_fno: dict[int, tuple[Path, tk.Frame, tk.Frame, tk.Label]] = {}
        card_img_refs: dict[int, ImageTk.PhotoImage] = {}

        def _apply_selection_highlights():
            for k, cf in cell_frames.items():
                is_sel = k in self.selected_frames
                cf.config(highlightbackground="#009EFF" if is_sel else "#E2E5EA", highlightthickness=2 if is_sel else 1)

        def _select_photo(fno: int, path: Path, event=None):
            state_bits = getattr(event, "state", 0) if event is not None else 0
            is_ctrl = bool(state_bits & 0x0004)
            is_shift = bool(state_bits & 0x0001)
            if is_shift and self._selection_anchor is not None:
                lo_f, hi_f = sorted((self._selection_anchor, fno))
                self.selected_frames = {idx_i for idx_i, _ in display_items if lo_f <= idx_i <= hi_f}
            elif is_ctrl:
                if fno in self.selected_frames and len(self.selected_frames) > 1:
                    self.selected_frames.remove(fno)
                else:
                    self.selected_frames.add(fno)
                self._selection_anchor = fno
            else:
                self.selected_frames = {fno}
                self._selection_anchor = fno

            self.selected_frame_no = fno
            self.selected_photo_path = path
            _apply_selection_highlights()
            fm = exif_by_frame.get(fno)
            notes = frame_map.get(fno, [])
            self._update_blue_bar_and_tray(rec, fno, path, fm, notes)
            if right_preview_host is not None and right_preview_host.winfo_exists():
                self._render_right_preview_panel(right_preview_host, rec, photos, fno, path, fm, notes)

        def _select_all():
            self.selected_frames = {idx_i for idx_i, _ in display_items}
            _apply_selection_highlights()
            if self.selected_frame_no and self.selected_photo_path:
                self._update_blue_bar_and_tray(
                    rec, self.selected_frame_no, self.selected_photo_path,
                    exif_by_frame.get(self.selected_frame_no), frame_map.get(self.selected_frame_no, []),
                )

        self._active_select_cb = _select_photo
        self._active_select_all_cb = _select_all

        def _bind_card_hover(cf: tk.Frame, fno: int, children: tuple):
            def _enter(_e):
                if fno not in self.selected_frames and cf.winfo_exists():
                    cf.config(highlightbackground="#83A7BD")

            def _leave(e):
                if not cf.winfo_exists():
                    return
                rx, ry = cf.winfo_rootx(), cf.winfo_rooty()
                if rx <= e.x_root < rx + cf.winfo_width() and ry <= e.y_root < ry + cf.winfo_height():
                    return
                if fno not in self.selected_frames:
                    cf.config(highlightbackground="#E2E5EA")

            for w in children:
                w.bind("<Enter>", _enter)
                w.bind("<Leave>", _leave)

        for idx, p in display_items:
            outer = tk.Frame(grid_host, bg="#FFFFFF", highlightbackground="#E2E5EA", highlightthickness=1, padx=2, pady=2, cursor="hand2")
            inner_matte = tk.Frame(outer, bg="#FFFFFF", width=120, height=96)
            inner_matte.pack()
            inner_matte.pack_propagate(False)
            img_lbl = tk.Label(inner_matte, bg="#FFFFFF")
            img_lbl.pack(expand=True)
            cell_frames[idx] = outer
            card_entries.append((idx, p, outer, inner_matte, img_lbl))
            card_by_fno[idx] = (p, outer, inner_matte, img_lbl)

            fm = exif_by_frame.get(idx)
            for w in (outer, inner_matte, img_lbl):
                w.bind("<Button-1>", lambda e, fno=idx, path=p: _select_photo(fno, path, e))
                w.bind("<Double-Button-1>", lambda _e, fno=idx, path=p: (_select_photo(fno, path, None), self._set_view_mode("full")))
                w.bind("<Button-3>", lambda e, fno=idx, path=p, fmeta=fm: (_select_photo(fno, path, None), self._show_photo_context_menu(e, rec, fno, path, fmeta)))
            _bind_card_hover(outer, idx, (outer, inner_matte, img_lbl))

        cur_canvas_w = [0]
        last_layout_sig = [(-1, -1, -1, True)]

        def _compute_grid_metrics(canvas_w: int) -> tuple[int, int, int]:
            """根据当前可视宽度 + 0..100 缩放值计算 (cols, thumb_w, thumb_h)，铺满整屏不留大片空隙。"""
            zoom = max(0, min(100, int(self._thumb_size_var.get())))
            t = (zoom / 100.0) ** 1.30
            usable = max(180, canvas_w - 28)
            gutter = 20  # 卡片外框+内白边+左右间距

            if is_split:
                # 分栏模式：拉到最大时单张铺满整个分栏宽度，竖排成胶片条！
                max_w = max(180, usable - gutter)
                min_w = 88
                if zoom >= 92:
                    cols = 1
                    tw = max_w
                else:
                    raw_w = int(min_w + t * max(40, max_w - min_w))
                    cols = max(1, usable // (raw_w + gutter))
                    tw = max(min_w, min(max_w, usable // cols - gutter))
                th = int(tw * 0.76)
                return cols, tw, th

            # 大图平铺模式：自适应铺满整个屏幕宽度，最大可拉到接近半屏/全屏大图
            max_w = min(640, max(280, usable - gutter))
            min_w = 96
            raw_w = int(min_w + t * max(80, max_w - min_w))
            cols = max(1, usable // (raw_w + gutter))
            # 当照片数不少于列数时，把每张图微调撑满整行宽度，绝不留 1/3 尴尬右侧空白
            if len(card_entries) >= cols:
                tw = max(min_w, min(max_w, usable // cols - gutter))
            else:
                tw = max(min_w, min(max_w, raw_w))
            th = int(tw * 0.78)
            return cols, tw, th

        def _apply_layout(fast: bool = False):
            if not grid_host.winfo_exists() or not scroll_cv.winfo_exists():
                return
            cw = cur_canvas_w[0]
            if cw < 120:
                cw = scroll_cv.winfo_width()
            if cw < 120:
                cw = 460 if is_split else max(920, self.winfo_width() - 250)
            cols, tw, th = _compute_grid_metrics(cw)
            sig = (cols, tw, th, fast)
            if sig == last_layout_sig[0]:
                return
            last_layout_sig[0] = sig

            for pos, (fno_i, p, outer, inner_matte, img_lbl) in enumerate(card_entries):
                inner_matte.config(width=tw, height=th)
                try:
                    tk_im = self._get_cached_thumb(p, tw, th, fast=fast)
                    card_img_refs[fno_i] = tk_im
                    img_lbl.config(image=tk_im, text="")
                except Exception:
                    img_lbl.config(image="", text="无法预览", bg="#F4F5F7", fg="#8A929E")
                outer.grid(row=pos // cols, column=pos % cols, padx=6, pady=9, sticky="n")
            self._thumb_refs = list(card_img_refs.values())
            scroll_cv.configure(scrollregion=scroll_cv.bbox("all"))

        def _refresh_single_photo(fno: int, path: Path):
            """旋转或标星时仅就地刷新单张缩略图 + 右侧预览图 + 托盘，零整页重建、零闪烁！"""
            entry = card_by_fno.get(fno)
            if entry is not None:
                p_cur, _outer, inner_m, img_l = entry
                if img_l.winfo_exists():
                    _, tw, th, _ = last_layout_sig[0]
                    tw = tw if tw > 0 else 120
                    th = th if th > 0 else 96
                    try:
                        tk_im = self._get_cached_thumb(p_cur, tw, th, fast=False)
                        card_img_refs[fno] = tk_im
                        self._thumb_refs = list(card_img_refs.values())
                        img_l.config(image=tk_im, text="")
                    except Exception:
                        pass
            fm = exif_by_frame.get(fno)
            notes = frame_map.get(fno, [])
            self._update_blue_bar_and_tray(rec, fno, path, fm, notes)
            if right_preview_host is not None and right_preview_host.winfo_exists():
                self._render_right_preview_panel(right_preview_host, rec, photos, fno, path, fm, notes)

        self._active_grid_resize_cb = _apply_layout
        self._active_refresh_single_cb = _refresh_single_photo

        def _on_cv_configure(e):
            if e.width < 120:
                return
            cur_canvas_w[0] = e.width
            scroll_cv.itemconfig(grid_win_id, width=e.width)
            if self._grid_reflow_job is not None:
                try:
                    self.after_cancel(self._grid_reflow_job)
                except Exception:
                    pass
            self._grid_reflow_job = self.after(35, lambda: _apply_layout(False))

        scroll_cv.bind("<Configure>", _on_cv_configure)
        scroll_cv.update_idletasks()
        cur_canvas_w[0] = scroll_cv.winfo_width()
        _apply_layout(False)

        valid_ids = [idx for idx, _ in display_items]
        init_fno = self.selected_frame_no if (self.selected_frame_no in valid_ids) else valid_ids[0]
        _select_photo(init_fno, photos[init_fno - 1])

    def _ensure_right_preview_panel(self, host: tk.Frame) -> dict:
        """首次构建分栏模式右侧预览面板的持久控件骨架；grid 顶条 + bottom 优先打包信息卡，彻底杜绝任何尺寸下按钮或底部裁切！"""
        ui = getattr(host, "_preview_ui", None)
        if ui is not None and ui["zoom_cv"].winfo_exists():
            return ui

        s = self.skin
        for w in host.winfo_children():
            w.destroy()

        state: dict = {"rec": None, "frame_no": 1, "path": None, "fmeta": None}

        # 1. 顶栏使用 grid：第 0 列标题自适应截断（weight=1），右侧紧凑按钮组永不被裁切（P0-A）
        bar = tk.Frame(host, bg=s.chrome_bg, padx=8, pady=5)
        bar.pack(side="top", fill="x")
        bar.columnconfigure(0, weight=1)

        title_lbl = tk.Label(bar, text="", font=("Microsoft YaHei UI", 9, "bold"), bg=s.chrome_bg, fg=s.text, anchor="w")
        title_lbl.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        btn_box = tk.Frame(bar, bg=s.chrome_bg)
        btn_box.grid(row=0, column=1, sticky="e")

        star_lbl = tk.Label(
            btn_box, text="☆", font=("Microsoft YaHei UI", 9, "bold"), bg="#FFFFFF", fg=s.text,
            highlightbackground="#B4B9C2", highlightthickness=1, padx=6, pady=2, cursor="hand2",
        )
        star_lbl.pack(side="left", padx=2)
        star_lbl.bind("<Button-1>", lambda _e: self._shortcut_star_selected())
        ClassicPillButton(btn_box, text="↺", height=24, radius=5, width=28, font=("Microsoft YaHei UI", 9), parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(-90)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="↻", height=24, radius=5, width=28, font=("Microsoft YaHei UI", 9), parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(90)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="‹", height=24, radius=5, width=28, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(-1)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="›", height=24, radius=5, width=28, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(1)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="单图", variant="blue", height=24, radius=5, font=("Microsoft YaHei UI", 8, "bold"), parent_bg=s.chrome_bg, command=lambda: self._set_view_mode("full")).pack(side="left", padx=(3, 0))

        # 2. 先打包底部信息区（side="bottom"），再打包中间画布（expand=True），保证任何高度下按钮与参数永不被纵向裁切（P0-B）！
        info = tk.Frame(host, bg=s.surface, padx=12, pady=8)
        info.pack(side="bottom", fill="x")
        specs_lbl = tk.Label(info, text="", font=("Microsoft YaHei UI", 9, "bold"), bg=s.surface, fg=s.text, anchor="w", justify="left")
        specs_lbl.pack(fill="x")
        gps_note_lbl = tk.Label(info, text="", font=("Microsoft YaHei UI", 8), bg=s.surface, fg=s.muted, anchor="w", justify="left")
        gps_note_lbl.pack(fill="x", pady=(3, 5))

        def _on_info_resize(e):
            wl = max(180, e.width - 26)
            specs_lbl.config(wraplength=wl)
            gps_note_lbl.config(wraplength=wl)

        info.bind("<Configure>", _on_info_resize)

        act = tk.Frame(info, bg=s.surface)
        act.pack(fill="x")
        act.columnconfigure(0, weight=1)
        act_left = tk.Frame(act, bg=s.surface)
        act_left.grid(row=0, column=0, sticky="w")
        act_right = tk.Frame(act, bg=s.surface)
        act_right.grid(row=0, column=1, sticky="e")

        ClassicPillButton(
            act_left, text="设GPS", icon=self.assets.get_classic_icon("gps", 14), height=25, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=s.surface,
            command=lambda: self._edit_single_frame_gps_dialog(state["rec"], state["frame_no"], state["fmeta"]) if state["rec"] else None,
        ).pack(side="left")
        map_btn = ClassicPillButton(
            act_left, text="地图", variant="blue", height=25, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=s.surface,
            command=lambda: self._open_gps_in_map(float(state["fmeta"]["latitude"]), float(state["fmeta"]["longitude"])) if (state["fmeta"] and state["fmeta"].get("latitude") is not None) else None,
        )
        zoom_lbl = tk.Label(act_right, text="适应", font=("Consolas", 8), bg=s.surface, fg="#25648B", padx=3)
        zoom_lbl.pack(side="right", padx=(2, 0))
        ClassicPillButton(act_right, text="100%", height=24, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=s.surface, command=lambda: zoom_cv.set_zoom(1.0, fast=False)).pack(side="right", padx=1)
        ClassicPillButton(act_right, text="适应", height=24, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=s.surface, command=lambda: zoom_cv.set_fit()).pack(side="right", padx=1)

        # 3. 最后打包中间大图区（自动吃满剩余高度，绝不挤掉底部信息卡）
        img_wrap = tk.Frame(host, bg="#1C2026")
        img_wrap.pack(side="top", fill="both", expand=True, padx=8, pady=6)
        zoom_cv = ZoomPanCanvas(
            img_wrap,
            bg="#1C2026",
            on_zoom_change=lambda txt: zoom_lbl.config(text=txt) if zoom_lbl.winfo_exists() else None,
            on_double_click=lambda: self._set_view_mode("full"),
            bare_wheel_zoom=False,
        )
        zoom_cv.pack(fill="both", expand=True)

        ui = {
            "state": state,
            "bar": bar,
            "btn_box": btn_box,
            "info": info,
            "title_lbl": title_lbl,
            "star_lbl": star_lbl,
            "zoom_lbl": zoom_lbl,
            "zoom_cv": zoom_cv,
            "specs_lbl": specs_lbl,
            "gps_note_lbl": gps_note_lbl,
            "map_btn": map_btn,
            "map_shown": False,
        }
        host._preview_ui = ui
        return ui

    def _render_right_preview_panel(
        self,
        host: tk.Frame,
        rec: dict,
        photos: list[Path],
        frame_no: int,
        path: Path,
        fmeta: dict | None,
        notes: list[str],
    ):
        """分栏模式右侧实时大预览窗：全部控件持久复用，切图/旋转/标星/PS缩放零销毁、零闪烁。"""
        s = self.skin
        ui = self._ensure_right_preview_panel(host)
        self._active_zoom_canvas = ui["zoom_cv"]
        ui["state"].update({"rec": rec, "frame_no": frame_no, "path": path, "fmeta": fmeta})

        is_star = str(path.resolve()).lower() in self.store.get_starred_photos()
        short_name = path.name if len(path.name) <= 13 else (path.name[:11] + "…")
        ui["title_lbl"].config(text=f"#{frame_no:02d}/{len(photos)} · {short_name}")
        ui["star_lbl"].config(
            text=("★" if is_star else "☆"),
            bg=("#25648B" if is_star else "#FFFFFF"),
            fg=("#FFFFFF" if is_star else s.text),
        )

        res_str = ""
        try:
            im = self._load_preview_pil(path)
            res_str = f"{im.width}×{im.height}"
            ui["zoom_cv"].set_image(im, reset_view=True)
        except Exception:
            ui["zoom_cv"].set_image(None, error_text="无法加载预览图")

        specs = extract_frame_shooting_specs(notes, fmeta)
        spec_items = [rec["filmName"], rec["camera"]]
        if specs["lens"]:
            spec_items.append(f"镜头 {specs['lens']}")
        if specs["aperture"]:
            spec_items.append(f"光圈 {specs['aperture']}")
        if specs["shutter"]:
            spec_items.append(f"快门 {specs['shutter']}")
        if specs["iso"]:
            spec_items.append(specs["iso"])
        if res_str:
            spec_items.append(res_str)
        ui["specs_lbl"].config(text="   ·   ".join(spec_items))

        gps_str = f"GPS：{specs['gps']}" if specs["gps"] else "暂无 GPS 坐标"
        note_str = f"   |   笔记：{specs['note']}" if specs["note"] else ""
        ui["gps_note_lbl"].config(text=f"{gps_str}{note_str}")

        has_gps = bool(specs["gps"] and fmeta and fmeta.get("latitude") is not None)
        if has_gps and not ui["map_shown"]:
            ui["map_btn"].pack(side="left", padx=(3, 0))
            ui["map_shown"] = True
        elif not has_gps and ui["map_shown"]:
            ui["map_btn"].pack_forget()
            ui["map_shown"] = False

    def _render_inline_fullscreen_viewer(
        self,
        rec: dict,
        photos: list[Path],
        frame_no: int,
        frame_map: dict[int, list[str]],
        exif_by_frame: dict[int, dict],
    ):
        """单图看图视图：持久复用骨架（切图/旋转/标星/PS平滑缩放零闪烁）；按 F11 切换黑底幻灯片。"""
        s = self.skin
        is_dark = self._full_dark_backdrop
        bg_main = "#15181D" if is_dark else "#F5F6F8"
        bg_bar = "#20242B" if is_dark else s.chrome_bg
        bg_strip = "#1B1F26" if is_dark else "#ECEEEF"
        fg_main = "#F0F3F8" if is_dark else s.text

        root_box = tk.Frame(self.stage_host, bg=bg_main)
        root_box.pack(fill="both", expand=True)

        state: dict = {
            "rec": rec,
            "photos": photos,
            "frame_map": frame_map,
            "exif_by_frame": exif_by_frame,
            "frame_no": frame_no,
            "path": photos[frame_no - 1],
            "fmeta": exif_by_frame.get(frame_no),
            "is_dark": is_dark,
        }

        # 顶部控制条使用 grid：第 1 列标题自适应（weight=1），右侧紧凑工具组在 1060 宽下也 100% 完整可见（P0-A）
        top = tk.Frame(root_box, bg=bg_bar, padx=10, pady=5)
        top.pack(side="top", fill="x")
        top.columnconfigure(1, weight=1)

        ClassicPillButton(top, text="← 返回", height=25, radius=5, font=("Microsoft YaHei UI", 8, "bold"), parent_bg=bg_bar, command=self._exit_fullscreen_mode).grid(row=0, column=0, sticky="w", padx=(0, 8))
        title_lbl = tk.Label(top, text="", font=("Microsoft YaHei UI", 9, "bold"), bg=bg_bar, fg=fg_main, anchor="w")
        title_lbl.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        btn_grp = tk.Frame(top, bg=bg_bar)
        btn_grp.grid(row=0, column=2, sticky="e")

        zoom_lbl = tk.Label(btn_grp, text="适应", font=("Consolas", 8, "bold"), bg=bg_bar, fg="#74B4EE" if is_dark else "#25648B", padx=4)
        zoom_lbl.pack(side="left", padx=(0, 3))
        ClassicPillButton(btn_grp, text="适应", height=24, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=bg_bar, command=lambda: zoom_cv.set_fit()).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="100%", height=24, radius=5, font=("Microsoft YaHei UI", 8), parent_bg=bg_bar, command=lambda: zoom_cv.set_zoom(1.0, fast=False)).pack(side="left", padx=1)
        star_lbl = tk.Label(
            btn_grp, text="☆", font=("Microsoft YaHei UI", 9, "bold"), bg="#FFFFFF" if not is_dark else "#2B313B", fg=fg_main,
            highlightbackground="#8A94A2", highlightthickness=1, padx=6, pady=2, cursor="hand2",
        )
        star_lbl.pack(side="left", padx=3)
        star_lbl.bind("<Button-1>", lambda _e: self._shortcut_star_selected())
        ClassicPillButton(btn_grp, text="↺", height=24, radius=5, width=28, font=self._font(9), parent_bg=bg_bar, command=lambda: self._shortcut_rotate_selected(-90)).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="↻", height=24, radius=5, width=28, font=self._font(9), parent_bg=bg_bar, command=lambda: self._shortcut_rotate_selected(90)).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="参数", height=24, radius=5, font=self._font(8), parent_bg=bg_bar, command=self._toggle_full_side_panel).pack(side="left", padx=2)
        ClassicPillButton(btn_grp, text=("浅色(F11)" if is_dark else "暗房(F11)"), active=is_dark, height=24, radius=5, font=self._font(8), parent_bg=bg_bar, command=self._toggle_dark_slideshow).pack(side="left", padx=2)
        ClassicPillButton(btn_grp, text="‹", height=24, radius=5, width=28, font=self._font(9, "bold"), parent_bg=bg_bar, command=lambda: self._step_selected_photo(-1)).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="›", height=24, radius=5, width=28, font=self._font(9, "bold"), parent_bg=bg_bar, command=lambda: self._step_selected_photo(1)).pack(side="left", padx=1)

        # 先打包底部 11 槽胶片条与暗房参数 HUD 条，再打包中部主体，保证任何模式下都有拍摄参数预览
        strip = tk.Frame(root_box, bg=bg_strip, height=60, pady=4)
        strip.pack(side="bottom", fill="x")
        strip.pack_propagate(False)
        strip_inner = tk.Frame(strip, bg=bg_strip)
        strip_inner.pack(anchor="center")

        hud_lbl: tk.Label | None = None
        if is_dark:
            hud_bar = tk.Frame(root_box, bg="#1E222A", padx=14, pady=5)
            hud_bar.pack(side="bottom", fill="x")
            hud_lbl = tk.Label(hud_bar, text="", font=self._font(9), bg="#1E222A", fg="#DCE3EC", anchor="w")
            hud_lbl.pack(fill="x")

        # 中部：左 Photoshop 平滑缩放平移画布 + 右侧动态换行参数面板（浅色/暗房双模式均支持！）
        body = tk.Frame(root_box, bg=bg_main)
        body.pack(side="top", fill="both", expand=True)

        img_box = tk.Frame(body, bg=bg_main)
        img_box.pack(side="left", fill="both", expand=True, padx=10, pady=6)
        zoom_cv = ZoomPanCanvas(
            img_box,
            bg=bg_main,
            on_zoom_change=lambda txt: zoom_lbl.config(text=txt) if zoom_lbl.winfo_exists() else None,
            on_double_click=lambda: zoom_cv.set_fit() if not zoom_cv._fit_mode else zoom_cv.set_zoom(1.0, fast=False),
            bare_wheel_zoom=True,
        )
        zoom_cv.pack(fill="both", expand=True)
        self._active_zoom_canvas = zoom_cv

        side_bg = "#1D2129" if is_dark else "#FFFFFF"
        side_bd = "#2F3642" if is_dark else s.border
        side_fg = "#E6EBF2" if is_dark else s.text
        side_muted = "#9AA5B5" if is_dark else s.muted
        side_title_fg = "#D8C5B8" if is_dark else "#634B45"

        side_vals: dict[str, tk.Label] = {}
        side = tk.Frame(body, bg=side_bg, width=self._px(286), highlightbackground=side_bd, highlightthickness=1, padx=10, pady=8)
        side_frame = side
        if not self._full_side_collapsed:
            side.pack(side="right", fill="y", padx=(0, 8), pady=6)
        side.pack_propagate(False)
        tk.Label(side, text="拍摄参数与 EXIF 预览", font=self._font(10, "bold"), bg=side_bg, fg=side_title_fg).pack(side="top", anchor="w", pady=(0, 6))

        # 先打包底部固定操作区，确保「编辑本帧 GPS」「在地图中查看」在任何字号和窗口高度下永不溢出裁切！
        side_footer = tk.Frame(side, bg=side_bg)
        side_footer.pack(side="bottom", fill="x")
        tk.Frame(side_footer, bg=side_bd, height=1).pack(fill="x", pady=(4, 6))
        ClassicPillButton(
            side_footer, text="编辑本帧 GPS", icon=self.assets.get_classic_icon("gps", 15), height=self._px(27), radius=6, font=self._font(9), parent_bg=side_bg,
            command=lambda: self._edit_single_frame_gps_dialog(state["rec"], state["frame_no"], state["fmeta"]),
        ).pack(fill="x", pady=2)
        side_map_slot = tk.Frame(side_footer, bg=side_bg)
        side_map_slot.pack(fill="x")
        side_map_btn = ClassicPillButton(
            side_map_slot, text="在地图中查看", variant="blue", height=self._px(27), radius=6, font=self._font(9), parent_bg=side_bg,
            command=lambda: self._open_gps_in_map(float(state["fmeta"]["latitude"]), float(state["fmeta"]["longitude"])) if (state["fmeta"] and state["fmeta"].get("latitude") is not None) else None,
        )
        tk.Label(side_footer, text="滚轮缩放 · 拖拽平移 · Ctrl+0 适应", font=self._font(8), bg=side_bg, fg=side_muted, justify="left").pack(anchor="w", pady=(6, 0))

        # 中部参数表使用可滚动 Canvas，大字号或长笔记时丝滑滚动、绝不顶掉底部按钮
        meta_wrap = tk.Frame(side, bg=side_bg)
        meta_wrap.pack(side="top", fill="both", expand=True)
        meta_cv = tk.Canvas(meta_wrap, bg=side_bg, highlightthickness=0)
        meta_sb = ClassicScrollbar(meta_wrap, command=meta_cv.yview, width=12, parent_bg=side_bg)
        grid_meta = tk.Frame(meta_cv, bg=side_bg)
        meta_win = meta_cv.create_window((0, 0), window=grid_meta, anchor="nw")
        grid_meta.bind("<Configure>", lambda _e: meta_cv.configure(scrollregion=meta_cv.bbox("all")))
        meta_cv.configure(yscrollcommand=meta_sb.set)
        meta_cv.pack(side="left", fill="both", expand=True)
        meta_sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(meta_cv)

        grid_meta.columnconfigure(1, weight=1)
        for row_i, (key_k, k_lbl) in enumerate([
            ("film", "胶卷"), ("camera", "相机"), ("lens", "镜头"), ("exp", "光圈/快门"),
            ("iso", "ISO"), ("res", "分辨率"), ("gps", "GPS"), ("note", "笔记"),
        ]):
            tk.Label(grid_meta, text=k_lbl, anchor="nw", font=self._font(8), bg=side_bg, fg=side_muted).grid(row=row_i, column=0, sticky="nw", padx=(0, 8), pady=2)
            v_l = tk.Label(grid_meta, text="—", anchor="nw", justify="left", font=self._font(9), bg=side_bg, fg=side_fg)
            v_l.grid(row=row_i, column=1, sticky="ew", pady=2)
            side_vals[key_k] = v_l

        def _on_meta_resize(e):
            meta_cv.itemconfig(meta_win, width=e.width)
            wl = max(100, e.width - self._px(96))
            for lbl_v in side_vals.values():
                lbl_v.config(wraplength=wl)

        meta_cv.bind("<Configure>", _on_meta_resize)

        slot_widgets: list[tuple[tk.Frame, tk.Label, list]] = []
        for _ in range(min(11, len(photos))):
            holder = tk.Frame(strip_inner, bg="#303642" if is_dark else "#D0D5DC", padx=1, pady=1, cursor="hand2")
            holder.pack(side="left", padx=3)
            tl = tk.Label(holder, bg="#101216" if is_dark else "#FFFFFF", width=68, height=46)
            tl.pack()
            slot_fno = [1]
            tl.bind("<Button-1>", lambda _e, sf=slot_fno: self._update_full_viewer_inplace(sf[0], reset_zoom=True))
            slot_widgets.append((holder, tl, slot_fno))

        self._full_viewer_ui = {
            "state": state,
            "root_box": root_box,
            "top": top,
            "btn_grp": btn_grp,
            "title_lbl": title_lbl,
            "star_lbl": star_lbl,
            "zoom_lbl": zoom_lbl,
            "zoom_cv": zoom_cv,
            "hud_lbl": hud_lbl,
            "side_frame": side_frame,
            "side_vals": side_vals,
            "side_map_btn": side_map_btn,
            "side_map_shown": False,
            "slot_widgets": slot_widgets,
            "bg_bar": bg_bar,
            "fg_main": fg_main,
            "is_dark": is_dark,
        }
        self._update_full_viewer_inplace(frame_no, reset_zoom=True)

    def _update_full_viewer_inplace(self, frame_no: int, reset_zoom: bool = True):
        """单图看图模式零闪烁就地更新：切图/旋转/标星不销毁任何控件。"""
        ui = self._full_viewer_ui
        if ui is None or not ui["zoom_cv"].winfo_exists():
            return
        st = ui["state"]
        photos: list[Path] = st["photos"]
        if not photos:
            return
        frame_no = max(1, min(len(photos), frame_no))
        path = photos[frame_no - 1]
        rec = st["rec"]
        fmeta = st["exif_by_frame"].get(frame_no)
        notes = st["frame_map"].get(frame_no, [])
        st["frame_no"] = frame_no
        st["path"] = path
        st["fmeta"] = fmeta
        self.selected_frame_no = frame_no
        self.selected_photo_path = path
        self._update_blue_bar_and_tray(rec, frame_no, path, fmeta, notes)

        is_star = str(path.resolve()).lower() in self.store.get_starred_photos()
        is_dark = ui["is_dark"]
        short_name = path.name if len(path.name) <= 24 else (path.name[:22] + "…")
        ui["title_lbl"].config(text=f"#{frame_no:02d}/{len(photos)} · {short_name}")
        ui["star_lbl"].config(
            text=("★" if is_star else "☆"),
            bg=("#25648B" if is_star else ("#2B313B" if is_dark else "#FFFFFF")),
            fg=("#FFFFFF" if is_star else ui["fg_main"]),
        )

        res_str = ""
        try:
            im = self._load_preview_pil(path)
            res_str = f"{im.width} × {im.height}"
            ui["zoom_cv"].set_image(im, reset_view=reset_zoom)
        except Exception:
            ui["zoom_cv"].set_image(None, error_text="无法加载照片")

        specs = extract_frame_shooting_specs(notes, fmeta)
        hud_lbl = ui.get("hud_lbl")
        if hud_lbl is not None and hud_lbl.winfo_exists():
            hud_parts = [f"#{frame_no:02d}", rec["filmName"], rec["camera"]]
            for k_s, pre in [("lens", "镜头 "), ("aperture", "光圈 "), ("shutter", "快门 "), ("iso", "")]:
                if specs[k_s]:
                    hud_parts.append(f"{pre}{specs[k_s]}")
            if res_str:
                hud_parts.append(res_str)
            if specs["gps"]:
                hud_parts.append(f"GPS {specs['gps']}")
            if specs["note"]:
                hud_parts.append(f"笔记：{specs['note']}")
            hud_lbl.config(text="   ·   ".join(hud_parts))
        sv = ui["side_vals"]
        if sv:
            sv["film"].config(text=rec["filmName"])
            sv["camera"].config(text=rec["camera"])
            sv["lens"].config(text=specs["lens"] or "—")
            sv["exp"].config(text="  ".join(x for x in (specs["aperture"], specs["shutter"]) if x) or "—")
            sv["iso"].config(text=specs["iso"] or "—")
            sv["res"].config(text=res_str or "—")
            sv["gps"].config(text=specs["gps"] or "暂无坐标")
            sv["note"].config(text=specs["note"] or "—")
            mb = ui["side_map_btn"]
            has_gps = bool(specs["gps"] and fmeta and fmeta.get("latitude") is not None)
            if mb is not None:
                if has_gps and not ui["side_map_shown"]:
                    mb.pack(fill="x", pady=3)
                    ui["side_map_shown"] = True
                elif not has_gps and ui["side_map_shown"]:
                    mb.pack_forget()
                    ui["side_map_shown"] = False

        # 就地刷新底部 11 槽胶片条
        lo = max(1, frame_no - 5)
        hi = min(len(photos), lo + len(ui["slot_widgets"]) - 1)
        lo = max(1, hi - len(ui["slot_widgets"]) + 1)
        new_refs: list[ImageTk.PhotoImage] = []
        for offset, (holder, tl, slot_fno) in enumerate(ui["slot_widgets"]):
            idx = lo + offset
            slot_fno[0] = idx
            p = photos[idx - 1]
            is_cur = idx == frame_no
            holder.config(bg="#009EFF" if is_cur else ("#303642" if is_dark else "#D0D5DC"), padx=2 if is_cur else 1, pady=2 if is_cur else 1)
            try:
                tk_ti = self._get_cached_thumb(p, 68, 46, fast=False)
                new_refs.append(tk_ti)
                tl.config(image=tk_ti, text="")
            except Exception:
                tl.config(image="", text=f"#{idx}")
        self._filmstrip_refs = new_refs

    def _import_local_photo_folder(self):
        chosen = filedialog.askdirectory(title="选择存放冲洗好胶片照片的文件夹（支持单卷或整个成片总目录）")
        if not chosen:
            return
        rolls, photos = self.store.import_local_photo_folders(Path(chosen))
        if rolls == 0:
            messagebox.showinfo("未找到照片", f"在所选目录下（含两层子目录）未找到 JPG/PNG/WEBP/TIFF 照片：\n{chosen}")
            return
        self.selected_roll_id = None
        self.selected_frame_no = None
        self.selected_photo_path = None
        messagebox.showinfo(
            "本地照片文件夹导入成功",
            f"已导入 {rolls} 卷胶片相册（共 {photos} 张成片）！\n\n"
            "现在可以直接浏览照片，之后随时点击「匹配手机信息」或「扫码同步」把手机上的相机、胶卷、笔记与 GPS 写入 EXIF。",
        )
        self._switch_tab("albums")

    def _edit_roll_meta_dialog(self, rec: dict):
        s = self.skin
        dlg = tk.Toplevel(self)
        dlg.title(f"编辑卷信息 — {rec['filmName']}")
        dlg.geometry("460x320")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=16, pady=14)
        outer.pack(fill="both", expand=True, padx=14, pady=14)

        fields = [
            ("胶卷型号", rec.get("filmName") or ""),
            ("拍摄相机", rec.get("camera") or ""),
            ("冲扫店", rec.get("labName") or ""),
            ("整卷备注", rec.get("shootNote") or ""),
        ]
        vars_list: list[tk.StringVar] = []
        for lbl, init in fields:
            tk.Label(card, text=lbl, font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(anchor="w", pady=(4, 2))
            v = tk.StringVar(value=init)
            tk.Entry(card, textvariable=v, font=("Microsoft YaHei UI", 10), bg=s.surface_alt, fg=s.text).pack(fill="x", ipady=3)
            vars_list.append(v)

        def _save():
            self.store.update_roll_metadata(
                rec["syncId"],
                vars_list[0].get(),
                vars_list[1].get(),
                vars_list[2].get(),
                vars_list[3].get(),
            )
            dlg.destroy()
            self._refresh_view()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(14, 0))
        ClassicPillButton(row, text="保存卷信息", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_save).pack(side="left")
        ClassicPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

    def _match_local_album_dialog(self, phone_rec: dict):
        """从「未同步信息」主动选择一个「未同步相册」（或直接浏览新文件夹）完成匹配，归入「胶卷相册」。"""
        s = self.skin
        all_recs = self.store.get_load_records()
        local_candidates = [r for r in all_recs if classify_roll_bucket(r) == "unsynced_album"]
        if not local_candidates:
            self._link_folder_for_roll(phone_rec)
            return

        dlg = tk.Toplevel(self)
        dlg.title(f"为「{phone_rec['filmName']}」匹配本地照片文件夹")
        dlg.geometry("540x400")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=14, pady=12)
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            card,
            text=f"从「未同步相册」中选择与「{phone_rec['filmName']} · {phone_rec['camera']}」对应的本地文件夹（匹配后自动按文件名顺序对应每帧参数，不修改原图 EXIF）：",
            font=("Microsoft YaHei UI", 9),
            bg=s.surface,
            fg=s.text,
            wraplength=470,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        cols = ("folder", "shots", "path")
        tree = ttk.Treeview(card, columns=cols, show="headings", style="RollEase.Treeview", height=9)
        for cid, cname, cw in [("folder", "文件夹名", 160), ("shots", "张数", 60), ("path", "本地路径", 250)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=cw, anchor="center" if cid == "shots" else "w")
        for r in local_candidates:
            tree.insert("", "end", iid=r["syncId"], values=(r["filmName"], r.get("shotCount", 0), r.get("albumRelPath") or ""))
        tree.pack(fill="both", expand=True)

        def _bind():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo("提示", "请先选中一个未同步相册。", parent=dlg)
                return
            local_sid = sel[0]
            new_sid = self.store.bind_phone_roll_to_local_folder(local_sid, phone_rec["syncId"])
            self.selected_roll_id = new_sid
            dlg.destroy()
            messagebox.showinfo("匹配成功", "已归入「胶卷相册」并按文件名顺序自动匹配逐帧快门/镜头/笔记/GPS（原图 EXIF 未改动，需手动点击写入）。")
            self._refresh_view()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(12, 0))
        ClassicPillButton(row, text="确认归入胶卷相册", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        ClassicPillButton(row, text="直接浏览其他文件夹...", variant="blue", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._link_folder_for_roll(phone_rec))).pack(side="left", padx=8)
        ClassicPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

    def _match_phone_roll_dialog(self, local_rec: dict):
        s = self.skin
        all_recs = self.store.get_load_records()
        phone_candidates = [r for r in all_recs if classify_roll_bucket(r) == "unsynced_info"]
        if not phone_candidates:
            ok = messagebox.askyesno(
                "尚未导入手机拍摄记录",
                "当前还没有来自手机「不胶虑」的拍摄记录。\n\n是否先打开「局域网扫码同步」把手机上的胶卷、相机、笔记与 GPS 同步过来？",
            )
            if ok:
                self._switch_tab("sync")
            return

        dlg = tk.Toplevel(self)
        dlg.title(f"为「{local_rec['filmName']}」匹配手机拍摄信息")
        dlg.geometry("540x400")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=14, pady=12)
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            card,
            text=f"选择要绑定到本地文件夹「{local_rec['filmName']}」的手机拍摄记录（将自动同步胶卷名、相机、冲扫店、逐帧笔记与 GPS）：",
            font=("Microsoft YaHei UI", 9),
            bg=s.surface,
            fg=s.text,
            wraplength=470,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        cols = ("film", "cam", "date", "shots")
        tree = ttk.Treeview(card, columns=cols, show="headings", style="RollEase.Treeview", height=9)
        for cid, cname, cw in [("film", "胶卷型号", 170), ("cam", "相机", 120), ("date", "装卷日期", 110), ("shots", "张数", 60)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=cw, anchor="center" if cid in ("date", "shots") else "w")
        for r in phone_candidates:
            tree.insert("", "end", iid=r["syncId"], values=(r["filmName"], r["camera"], fmt_date(r.get("loadedDateMillis")), f"{r.get('shotCount', 0)}/{r.get('totalFrames', 36)}"))
        tree.pack(fill="both", expand=True)

        def _bind():
            sel = tree.selection()
            if not sel:
                messagebox.showinfo("提示", "请先选中一条手机拍摄记录。", parent=dlg)
                return
            phone_sid = sel[0]
            new_sid = self.store.bind_phone_roll_to_local_folder(local_rec["syncId"], phone_sid)
            self.selected_roll_id = new_sid
            dlg.destroy()
            messagebox.showinfo("匹配成功", "已将手机拍摄信息（相机、胶卷、笔记与帧级 GPS）绑定到该本地照片文件夹！")
            self._refresh_view()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(12, 0))
        ClassicPillButton(row, text="确认绑定到此文件夹", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        ClassicPillButton(row, text="去扫码同步新记录", variant="blue", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._switch_tab("sync"))).pack(side="left", padx=8)
        ClassicPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

    def _link_folder_for_roll(self, rec: dict):
        chosen = filedialog.askdirectory(title=f"为「{rec['filmName']}」选择本地冲扫成片文件夹")
        if not chosen:
            return
        root = self.store.get_setting("album_root", "")
        rel_val = chosen
        if root:
            try:
                rel_val = str(Path(chosen).resolve().relative_to(Path(root).resolve()))
            except Exception:
                rel_val = chosen
        self.store.set_record_album_path(rec["syncId"], rel_val)
        self._refresh_view()

    def _run_write_exif(self, rec: dict, frame_exif: list[dict]):
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        if not album_dir:
            messagebox.showinfo("提示", "请先为这一卷关联本地冲扫成片文件夹。")
            return
        preview = preview_roll_exif_mapping(album_dir, frame_exif)
        if preview["jpg_count"] == 0:
            messagebox.showinfo("提示", "当前目录下未找到可写入 EXIF 的 JPG 文件。")
            return
        allow_partial = False
        if preview["mismatch"]:
            if preview["max_frame"] > preview["jpg_count"]:
                messagebox.showwarning(
                    "帧数不匹配 · 已中止写入",
                    f"当前目录共有 {preview['jpg_count']} 张 JPG，但记录的最大帧号为 #{preview['max_frame']}（共 {preview['exif_entry_count']} 帧）。\n\n"
                    "为防止 GPS 坐标与拍摄时间错标到错误照片，系统已拒绝自动写入。",
                )
                return
            allow_partial = True
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None)
        sample_pairs = preview.get("sample") or []
        sample_txt = "，".join(f"#{fno:02d} → {fname}" for fno, fname in sample_pairs) if sample_pairs else "（无）"
        partial_hint = f"\n（提示：仅前 {preview['exif_entry_count']} 帧含独立拍摄/GPS 记录，其余照片仅写入卷级相机与胶卷型号）" if allow_partial else ""
        ok = messagebox.askyesno(
            "写入前预览 · 确认批量写入 EXIF + GPS？",
            f"目标目录：{album_dir}\n将原子替换写入：{preview['jpg_count']} 张 JPG（含 GPS {gps_cnt} 帧）\n示例映射：{sample_txt}{partial_hint}\n\n是否继续？",
        )
        if not ok:
            return
        written, gps_written, skipped, failed = write_roll_exif(album_dir, rec, frame_exif, allow_mismatch=allow_partial)
        messagebox.showinfo("EXIF / GPS 写入完成", f"成功写入 {written} 张 JPG（含 GPS {gps_written} 帧），跳过 {skipped} 张，失败 {failed} 张。")

    def _import_csv_for_roll(self, rec: dict):
        p = filedialog.askopenfilename(title="选择手机端导出的 ExifTool CSV 文件", filetypes=[("CSV 文件", "*.csv")])
        if not p:
            return
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法导入", "该卷缺少有效的记录编号，无法绑定帧级 EXIF。")
            return
        try:
            entries = import_exif_csv_for_record(Path(p), rid)
            count = self.store.upsert_frame_exif_entries(entries)
            messagebox.showinfo("导入成功", f"已为本卷导入 {count} 帧 EXIF / GPS 元数据。")
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("导入失败", str(e))

    def _export_gpx_for_roll(self, rec: dict, frame_exif: list[dict]):
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None)
        if gps_cnt == 0:
            messagebox.showinfo("暂无 GPS 坐标", "本卷暂无帧级 GPS 坐标，请先扫码同步、导入 GPX 或手动设置 GPS。")
            return
        p = filedialog.asksaveasfilename(title="导出 Lightroom GPX 轨迹", defaultextension=".gpx", initialfile=f"RollEase_{rec['filmName'].replace(' ', '_')}.gpx", filetypes=[("GPX 轨迹文件", "*.gpx")])
        if not p:
            return
        Path(p).write_text(export_roll_gpx(rec, frame_exif), encoding="utf-8")
        messagebox.showinfo("导出成功", f"已导出 {gps_cnt} 个 GPS 航点至：\n{p}")

    def _open_gps_in_map(self, lat: float, lon: float):
        webbrowser.open(f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}")

    def _import_gpx_for_roll(self, rec: dict):
        p = filedialog.askopenfilename(title="选择 GPX 轨迹/航点文件", filetypes=[("GPX 轨迹文件", "*.gpx"), ("所有文件", "*.*")])
        if not p:
            return
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法导入", "该卷缺少有效的记录编号，无法绑定 GPX 轨迹。")
            return
        try:
            entries = import_gpx_for_record(Path(p), rid, total_frames=int(rec.get("totalFrames") or 36), camera=str(rec.get("camera") or ""))
            count = self.store.upsert_frame_exif_entries(entries)
            messagebox.showinfo("导入成功", f"已从 GPX 为「{rec['filmName']}」导入 {count} 帧 GPS 坐标！")
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("GPX 导入失败", str(e))

    def _edit_single_frame_gps_dialog(self, rec: dict, frame_no: int, fmeta: dict | None, on_saved=None):
        s = self.skin
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法编辑", "该卷缺少有效的记录编号，无法保存单帧 GPS。")
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"编辑第 #{frame_no:02d} 帧 GPS — {rec['filmName']}")
        dlg.geometry("460x260")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        card_outer, card = make_classic_card(dlg, s, padx=16, pady=14)
        card_outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(card, text=f"第 #{frame_no:02d} 帧 GPS 坐标（支持直接粘贴经纬度或 Google 地图链接）", font=("Microsoft YaHei UI", 9, "bold"), bg=s.surface, fg=s.text, wraplength=390, justify="left").pack(anchor="w")

        init_val = f"{float(fmeta['latitude']):.6f}, {float(fmeta['longitude']):.6f}" if (fmeta and fmeta.get("latitude") is not None and fmeta.get("longitude") is not None) else ""
        coord_var = tk.StringVar(value=init_val)
        ent = tk.Entry(card, textvariable=coord_var, font=("Consolas", 11), bg=s.surface_alt, fg=s.text)
        ent.pack(fill="x", pady=(10, 4), ipady=5)
        ent.focus_set()
        tk.Label(card, text="示例：35.6762, 139.6503  或  https://maps.google.com/@35.6762,139.6503,16z", font=("Microsoft YaHei UI", 8), bg=s.surface, fg=s.muted).pack(anchor="w")

        def _do_save():
            try:
                lat, lon = parse_gps_text(coord_var.get())
            except ValueError as err:
                messagebox.showwarning("坐标格式错误", str(err), parent=dlg)
                return
            self.store.set_frame_gps(int(rid), frame_no, lat, lon, camera=str(rec.get("camera") or ""))
            dlg.destroy()
            if on_saved:
                on_saved()
            self._refresh_view()

        def _do_clear():
            self.store.clear_frame_gps(int(rid), frame_no)
            dlg.destroy()
            if on_saved:
                on_saved()
            self._refresh_view()

        btn_row = tk.Frame(card, bg=s.surface)
        btn_row.pack(fill="x", pady=(16, 0))
        ClassicPillButton(btn_row, text="保存 GPS", variant="green", height=28, radius=7, parent_bg=s.surface, command=_do_save).pack(side="left")
        ClassicPillButton(btn_row, text="清除本帧 GPS", height=28, radius=7, parent_bg=s.surface, command=_do_clear).pack(side="left", padx=8)
        ClassicPillButton(btn_row, text="取消", height=28, radius=7, parent_bg=s.surface, command=dlg.destroy).pack(side="right")

    def _batch_set_gps_dialog(self, rec: dict):
        s = self.skin
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法设置", "该卷缺少有效的记录编号，无法批量写入 GPS。")
            return
        total = int(rec.get("totalFrames") or 36)
        dlg = tk.Toplevel(self)
        dlg.title(f"批量设置 GPS — {rec['filmName']}")
        dlg.geometry("480x290")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        card_outer, card = make_classic_card(dlg, s, padx=16, pady=14)
        card_outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(card, text="为整卷或指定帧区间批量写入 GPS 坐标", font=("Microsoft YaHei UI", 10, "bold"), bg=s.surface, fg=s.text).pack(anchor="w")

        range_row = tk.Frame(card, bg=s.surface)
        range_row.pack(fill="x", pady=(10, 6))
        tk.Label(range_row, text="起始帧 #", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(side="left")
        start_var = tk.StringVar(value="1")
        tk.Entry(range_row, textvariable=start_var, width=6, font=("Consolas", 10), bg=s.surface_alt, fg=s.text).pack(side="left", padx=(4, 14))
        tk.Label(range_row, text="结束帧 #", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(side="left")
        end_var = tk.StringVar(value=str(total))
        tk.Entry(range_row, textvariable=end_var, width=6, font=("Consolas", 10), bg=s.surface_alt, fg=s.text).pack(side="left", padx=4)

        tk.Label(card, text="GPS 坐标（纬度, 经度 或粘贴地图链接）：", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(anchor="w", pady=(6, 4))
        coord_var = tk.StringVar(value="")
        ent = tk.Entry(card, textvariable=coord_var, font=("Consolas", 11), bg=s.surface_alt, fg=s.text)
        ent.pack(fill="x", ipady=5)
        ent.focus_set()

        def _apply():
            try:
                lat, lon = parse_gps_text(coord_var.get())
                f1 = max(1, int(start_var.get().strip()))
                f2 = max(f1, int(end_var.get().strip()))
            except ValueError as err:
                messagebox.showwarning("输入无效", str(err), parent=dlg)
                return
            n = self.store.batch_set_roll_gps(int(rid), f1, f2, lat, lon, camera=str(rec.get("camera") or ""))
            dlg.destroy()
            messagebox.showinfo("批量写入完成", f"已为 #{f1:02d}~#{f2:02d}（共 {n} 帧）设置 GPS：\n{lat:.6f}, {lon:.6f}")
            self._refresh_view()

        btn_row = tk.Frame(card, bg=s.surface)
        btn_row.pack(fill="x", pady=(18, 0))
        ClassicPillButton(btn_row, text="批量应用 GPS", variant="green", height=28, radius=7, parent_bg=s.surface, command=_apply).pack(side="left")
        ClassicPillButton(btn_row, text="取消", height=28, radius=7, parent_bg=s.surface, command=dlg.destroy).pack(side="right")

    def _render_darkroom_tab(self):
        """翻拍底片冲扫暗房（100% 原创光学密度反相 + 简易暗房调色 + 非破坏性单张/整卷批量输出）。"""
        s = self.skin
        if self._darkroom_render_job is not None:
            try:
                self.after_cancel(self._darkroom_render_job)
            except Exception:
                pass
            self._darkroom_render_job = None
        for w in self.stage_host.winfo_children():
            w.destroy()
        rec = self._current_record()
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath")) if rec else None
        photos = list_roll_photos(album_dir) if album_dir else []

        # 确定当前待冲洗的底片路径
        if self._darkroom_custom_path and self._darkroom_custom_path.exists():
            cur_path: Path | None = self._darkroom_custom_path
        elif self.selected_photo_path and self.selected_photo_path.exists():
            cur_path = self.selected_photo_path
        elif photos:
            cur_path = photos[0]
            self.selected_frame_no = 1
            self.selected_photo_path = cur_path
        else:
            cur_path = None

        cur_idx = 0
        if cur_path and photos:
            for i, p in enumerate(photos):
                if p.resolve() == cur_path.resolve():
                    cur_idx = i
                    break

        root_wrap = tk.Frame(self.stage_host, bg=s.bg)
        root_wrap.pack(fill="both", expand=True)

        # 顶部暗房工具条
        top = tk.Frame(root_wrap, bg=s.chrome_bg, padx=12, pady=6)
        top.pack(side="top", fill="x")
        top.columnconfigure(1, weight=1)

        ClassicPillButton(
            top, text="打开单张底片...", icon=self.assets.get_classic_icon("roll_folder", 15),
            height=self._px(26), radius=5, font=self._font(8, "bold"), parent_bg=s.chrome_bg,
            command=self._darkroom_open_single_file,
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))

        def _fmt_darkroom_title(p_obj: Path | None, idx_1: int | None = None) -> str:
            if p_obj is None:
                return "暗房 · 请打开一张翻拍底片"
            nm = p_obj.name if len(p_obj.name) <= 16 else (p_obj.name[:14] + "…")
            if idx_1 is not None and photos:
                return f"暗房 #{idx_1:02d}/{len(photos)} · {nm}"
            return f"暗房 · {nm}"

        title_lbl = tk.Label(
            top,
            text=_fmt_darkroom_title(cur_path, (cur_idx + 1) if (cur_path and photos and self._darkroom_custom_path is None) else None),
            font=self._font(9, "bold"),
            bg=s.chrome_bg,
            fg=s.text,
            anchor="w",
        )
        title_lbl.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        act_grp = tk.Frame(top, bg=s.chrome_bg)
        act_grp.grid(row=0, column=2, sticky="e")

        compare_orig = [False]
        pick_base_mode = [False]
        base_pil_cache: list[Image.Image | None] = [None]
        cur_path_ref: list[Path | None] = [cur_path]
        cur_idx_ref: list[int] = [cur_idx]

        # 中部：左大图预览 + 右 310px 冲扫与调色面板
        body = tk.Frame(root_wrap, bg="#1C2026")
        body.pack(side="top", fill="both", expand=True)

        # 右侧控制面板（底部固定导出栏 + 上方滚动调色区，任何屏幕高度与大字号下导出按钮永远可见！）
        ctrl_outer = tk.Frame(body, bg=s.surface, width=self._px(316), highlightbackground=s.border, highlightthickness=1)
        ctrl_outer.pack(side="right", fill="y")
        ctrl_outer.pack_propagate(False)

        ctrl_footer = tk.Frame(ctrl_outer, bg=s.surface, padx=12, pady=8)
        ctrl_footer.pack(side="bottom", fill="x")
        tk.Frame(ctrl_outer, bg="#E6E8EC", height=1).pack(side="bottom", fill="x")

        ctrl_scroll_wrap = tk.Frame(ctrl_outer, bg=s.surface)
        ctrl_scroll_wrap.pack(side="top", fill="both", expand=True)

        ctrl_cv = tk.Canvas(ctrl_scroll_wrap, bg=s.surface, highlightthickness=0)
        ctrl_sb = ClassicScrollbar(ctrl_scroll_wrap, command=ctrl_cv.yview, width=14, parent_bg=s.surface)
        ctrl_inner = tk.Frame(ctrl_cv, bg=s.surface, padx=12, pady=10)
        ctrl_win = ctrl_cv.create_window((0, 0), window=ctrl_inner, anchor="nw")
        ctrl_inner.bind("<Configure>", lambda _e: ctrl_cv.configure(scrollregion=ctrl_cv.bbox("all")))
        ctrl_cv.bind("<Configure>", lambda e: ctrl_cv.itemconfig(ctrl_win, width=e.width))
        ctrl_cv.configure(yscrollcommand=ctrl_sb.set)
        ctrl_cv.pack(side="left", fill="both", expand=True)
        ctrl_sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(ctrl_cv)

        # 左侧实时预览画布（Photoshop 平滑缩放平移）
        zoom_lbl = tk.Label(act_grp, text="适应", font=("Consolas", self._pt(8), "bold"), bg=s.chrome_bg, fg="#25648B", padx=4)
        zoom_lbl.pack(side="left", padx=(0, 3))

        img_wrap = tk.Frame(body, bg="#1C2026")
        img_wrap.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        zoom_cv = ZoomPanCanvas(
            img_wrap,
            bg="#1C2026",
            on_zoom_change=lambda txt: zoom_lbl.config(text=txt) if zoom_lbl.winfo_exists() else None,
            bare_wheel_zoom=True,
        )
        zoom_cv.pack(fill="both", expand=True)
        self._active_zoom_canvas = zoom_cv

        def _render_preview(reset_view: bool = False):
            if not zoom_cv.winfo_exists():
                return
            p_now = cur_path_ref[0]
            if p_now is None or not p_now.exists():
                zoom_cv.set_image(None, error_text="点击左上角「打开单张底片...」或先在左侧选择一卷照片")
                return
            if base_pil_cache[0] is None:
                try:
                    base_pil_cache[0] = load_scan_image(p_now, max_side=1200)
                except Exception as exc:
                    zoom_cv.set_image(None, error_text=f"读取失败：{exc}")
                    return
            src_im = base_pil_cache[0]
            if compare_orig[0]:
                zoom_cv.set_image(src_im, reset_view=reset_view)
            else:
                out_im = develop_image(src_im, self._darkroom_params)
                zoom_cv.set_image(out_im, reset_view=reset_view)

        def _schedule_preview():
            if self._darkroom_render_job is not None:
                try:
                    self.after_cancel(self._darkroom_render_job)
                except Exception:
                    pass
            self._darkroom_render_job = self.after(45, lambda: _render_preview(False))

        def _step_darkroom(delta: int):
            if not photos:
                return
            nxt = max(0, min(len(photos) - 1, cur_idx_ref[0] + delta))
            if nxt != cur_idx_ref[0] or self._darkroom_custom_path is not None:
                self._darkroom_custom_path = None
                cur_idx_ref[0] = nxt
                cur_path_ref[0] = photos[nxt]
                self.selected_frame_no = nxt + 1
                self.selected_photo_path = photos[nxt]
                base_pil_cache[0] = None
                title_lbl.config(text=_fmt_darkroom_title(photos[nxt], nxt + 1))
                _render_preview(reset_view=True)

        compare_btn = tk.Label(
            act_grp, text="对比原图", font=self._font(8), bg="#FFFFFF", fg=s.text,
            highlightbackground="#B4B9C2", highlightthickness=1, padx=7, pady=2, cursor="hand2",
        )
        compare_btn.pack(side="left", padx=2)

        def _toggle_compare(_e=None):
            compare_orig[0] = not compare_orig[0]
            compare_btn.config(bg="#25648B" if compare_orig[0] else "#FFFFFF", fg="#FFFFFF" if compare_orig[0] else s.text)
            _render_preview(False)

        compare_btn.bind("<Button-1>", _toggle_compare)

        pick_btn = tk.Label(
            act_grp, text="吸管采样片基", font=self._font(8), bg="#FFFFFF", fg=s.text,
            highlightbackground="#B4B9C2", highlightthickness=1, padx=7, pady=2, cursor="hand2",
        )
        pick_btn.pack(side="left", padx=2)

        pick_neutral_mode = [False]
        pick_neu_btn = tk.Label(
            act_grp, text="吸管采中灰", font=self._font(8), bg="#FFFFFF", fg=s.text,
            highlightbackground="#B4B9C2", highlightthickness=1, padx=7, pady=2, cursor="hand2",
        )
        pick_neu_btn.pack(side="left", padx=2)

        def _toggle_pick(_e=None):
            pick_base_mode[0] = not pick_base_mode[0]
            if pick_base_mode[0]:
                pick_neutral_mode[0] = False
                pick_neu_btn.config(bg="#FFFFFF", fg=s.text)
                compare_orig[0] = True
                compare_btn.config(bg="#25648B", fg="#FFFFFF")
                _render_preview(False)
            pick_btn.config(bg="#37A854" if pick_base_mode[0] else "#FFFFFF", fg="#FFFFFF" if pick_base_mode[0] else s.text)

        def _toggle_pick_neutral(_e=None):
            pick_neutral_mode[0] = not pick_neutral_mode[0]
            if pick_neutral_mode[0]:
                pick_base_mode[0] = False
                pick_btn.config(bg="#FFFFFF", fg=s.text)
                compare_orig[0] = False
                compare_btn.config(bg="#FFFFFF", fg=s.text)
                _render_preview(False)
            pick_neu_btn.config(bg="#25648B" if pick_neutral_mode[0] else "#FFFFFF", fg="#FFFFFF" if pick_neutral_mode[0] else s.text)

        pick_btn.bind("<Button-1>", _toggle_pick)
        pick_neu_btn.bind("<Button-1>", _toggle_pick_neutral)

        def _on_canvas_click_sample(event):
            if (not pick_base_mode[0] and not pick_neutral_mode[0]) or base_pil_cache[0] is None:
                return
            vw, vh = max(1, zoom_cv.winfo_width()), max(1, zoom_cv.winfo_height())
            sc = zoom_cv.current_scale()
            ix = int(round(zoom_cv._cx + (event.x - vw / 2.0) / max(0.01, sc)))
            iy = int(round(zoom_cv._cy + (event.y - vh / 2.0) / max(0.01, sc)))
            rgb = sample_film_base_from_point(base_pil_cache[0], ix, iy)
            if pick_base_mode[0]:
                self._darkroom_params.base_rgb = rgb
                pick_base_mode[0] = False
                compare_orig[0] = False
                pick_btn.config(bg="#FFFFFF", fg=s.text)
                compare_btn.config(bg="#FFFFFF", fg=s.text)
                base_lbl.config(text=f"片基 RGB ({int(rgb[0])},{int(rgb[1])},{int(rgb[2])})")
            elif pick_neutral_mode[0]:
                self._darkroom_params.neutral_rgb = rgb
                pick_neutral_mode[0] = False
                pick_neu_btn.config(bg="#FFFFFF", fg=s.text)
                neu_lbl.config(text=f"中灰参考 ({int(rgb[0])},{int(rgb[1])},{int(rgb[2])})")
            _render_preview(False)

        zoom_cv.bind("<Button-1>", _on_canvas_click_sample, add="+")

        ClassicPillButton(act_grp, text="适应", height=self._px(24), radius=5, font=self._font(8), parent_bg=s.chrome_bg, command=lambda: zoom_cv.set_fit()).pack(side="left", padx=1)
        ClassicPillButton(act_grp, text="‹", height=self._px(24), radius=5, width=28, font=self._font(9, "bold"), parent_bg=s.chrome_bg, command=lambda: _step_darkroom(-1)).pack(side="left", padx=1)
        ClassicPillButton(act_grp, text="›", height=self._px(24), radius=5, width=28, font=self._font(9, "bold"), parent_bg=s.chrome_bg, command=lambda: _step_darkroom(1)).pack(side="left", padx=1)

        # ---- 右侧暗房参数区 ----
        tk.Label(ctrl_inner, text="1. 底片类型与片基", font=self._font(9, "bold"), bg=s.surface, fg="#634B45").pack(anchor="w", pady=(0, 6))

        def _set_mode(m: str):
            self._darkroom_params.film_mode = m
            self._render_darkroom_tab()

        ClassicSegmentedBar(
            ctrl_inner,
            items=[
                ("color_neg", "彩负反相", None, self._darkroom_params.film_mode == "color_neg", lambda: _set_mode("color_neg")),
                ("bw_neg", "黑白负片", None, self._darkroom_params.film_mode == "bw_neg", lambda: _set_mode("bw_neg")),
                ("positive", "正片调色", None, self._darkroom_params.film_mode == "positive", lambda: _set_mode("positive")),
            ],
            height=self._px(26),
            radius=5,
            font=self._font(8),
            parent_bg=s.surface,
        ).pack(fill="x", pady=(0, 6))

        base_row = tk.Frame(ctrl_inner, bg=s.surface)
        base_row.pack(fill="x", pady=(0, 6))
        base_row.columnconfigure(0, weight=1)
        brgb = self._darkroom_params.base_rgb
        base_lbl = tk.Label(
            base_row,
            text=(f"片基 RGB ({int(brgb[0])},{int(brgb[1])},{int(brgb[2])})" if brgb else "片基：自动估算"),
            font=self._font(8), bg=s.surface, fg=s.muted, anchor="w",
        )
        base_lbl.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        def _reset_base():
            self._darkroom_params.base_rgb = None
            base_lbl.config(text="片基：自动估算")
            _schedule_preview()

        ClassicPillButton(base_row, text="自动", height=self._px(22), radius=4, font=self._font(8), parent_bg=s.surface, command=_reset_base).grid(row=0, column=1, sticky="e")

        neu_row = tk.Frame(ctrl_inner, bg=s.surface)
        neu_row.pack(fill="x", pady=(0, 4))
        neu_row.columnconfigure(0, weight=1)
        nrgb = self._darkroom_params.neutral_rgb
        neu_lbl = tk.Label(
            neu_row,
            text=(f"中灰参考 ({int(nrgb[0])},{int(nrgb[1])},{int(nrgb[2])})" if nrgb else "中灰白平衡：关闭（可点吸管采灰）"),
            font=self._font(8), bg=s.surface, fg=s.muted, anchor="w",
        )
        neu_lbl.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        def _reset_neutral():
            self._darkroom_params.neutral_rgb = None
            neu_lbl.config(text="中灰白平衡：关闭（可点吸管采灰）")
            _schedule_preview()

        ClassicPillButton(neu_row, text="清除", height=self._px(22), radius=4, font=self._font(8), parent_bg=s.surface, command=_reset_neutral).grid(row=0, column=1, sticky="e")

        auto_lvl_var = tk.BooleanVar(value=bool(self._darkroom_params.auto_levels))
        def _toggle_auto_levels():
            self._darkroom_params.auto_levels = bool(auto_lvl_var.get())
            _schedule_preview()
        tk.Checkbutton(
            ctrl_inner,
            text="逐通道自动色阶（严重偏色老片再开）",
            variable=auto_lvl_var,
            command=_toggle_auto_levels,
            font=self._font(8),
            bg=s.surface,
            fg=s.muted,
            activebackground=s.surface,
            selectcolor="#FFFFFF",
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        # 一键风格预设
        tk.Label(ctrl_inner, text="2. 胶片风格预设", font=self._font(9, "bold"), bg=s.surface, fg="#634B45").pack(anchor="w", pady=(6, 4))
        preset_wrap = tk.Frame(ctrl_inner, bg=s.surface)
        preset_wrap.pack(fill="x", pady=(0, 6))

        def _apply_preset(pk: str):
            _, cfg = DARKROOM_PRESETS[pk]
            for k_p, v_p in cfg.items():
                setattr(self._darkroom_params, k_p, v_p)
            self._render_darkroom_tab()

        for p_idx, (pk, (plbl, _)) in enumerate(DARKROOM_PRESETS.items()):
            short_l = plbl.split("·")[-1].strip()
            ClassicPillButton(
                preset_wrap, text=short_l, height=self._px(24), radius=5, font=self._font(8),
                parent_bg=s.surface, command=lambda k=pk: _apply_preset(k),
            ).grid(row=p_idx // 2, column=p_idx % 2, padx=3, pady=3, sticky="ew")
        preset_wrap.columnconfigure(0, weight=1)
        preset_wrap.columnconfigure(1, weight=1)

        # 暗房调色滑块组
        tk.Label(ctrl_inner, text="3. 暗房调色与去黑边", font=self._font(9, "bold"), bg=s.surface, fg="#634B45").pack(anchor="w", pady=(8, 4))

        slider_specs = [
            ("border_trim_pct", "忽略黑边 (%)", 0.0, 25.0, 1.0),
            ("exposure", "曝光 (EV)", -2.0, 2.0, 0.05),
            ("contrast", "对比度", -50.0, 50.0, 1.0),
            ("highlights", "高光", -50.0, 50.0, 1.0),
            ("shadows", "阴影", -50.0, 50.0, 1.0),
            ("temperature", "色温 (蓝↔黄)", -50.0, 50.0, 1.0),
            ("tint", "色调 (绿↔品红)", -50.0, 50.0, 1.0),
            ("saturation", "饱和度", -50.0, 50.0, 1.0),
        ]
        for attr, lbl_t, lo_v, hi_v, step_v in slider_specs:
            row_s = tk.Frame(ctrl_inner, bg=s.surface)
            row_s.pack(fill="x", pady=2)
            val_lbl = tk.Label(row_s, text=f"{getattr(self._darkroom_params, attr):.2g}", font=("Consolas", self._pt(8)), bg=s.surface, fg="#25648B", width=6, anchor="e")
            tk.Label(row_s, text=lbl_t, font=self._font(8), bg=s.surface, fg=s.text, anchor="w").pack(side="left")
            val_lbl.pack(side="right")

            var = tk.DoubleVar(value=float(getattr(self._darkroom_params, attr)))

            def _on_sc(val_str, a=attr, vl=val_lbl):
                fv = float(val_str)
                setattr(self._darkroom_params, a, fv)
                vl.config(text=f"{fv:+.2f}" if a == "exposure" else f"{fv:.0f}")
                _schedule_preview()

            tk.Scale(
                ctrl_inner, from_=lo_v, to=hi_v, resolution=step_v, orient="horizontal",
                variable=var, showvalue=False, command=_on_sc,
                bg=s.surface, troughcolor="#DCE6F2", highlightthickness=0, sliderrelief="raised", length=240,
            ).pack(fill="x", pady=(0, 2))

        tk.Frame(ctrl_inner, bg="#E6E8EC", height=1).pack(fill="x", pady=8)

        def _reset_all():
            self._darkroom_params = DarkroomParams()
            self._render_darkroom_tab()

        def _export_single():
            p_now = cur_path_ref[0]
            if not p_now or not p_now.exists():
                messagebox.showinfo("提示", "请先选择一张底片或照片。")
                return
            out_dir = p_now.parent / "developed"
            outs = batch_develop_photos([p_now], self._darkroom_params, out_dir)
            messagebox.showinfo("导出完成", f"已非破坏性冲洗并导出正片至：\n{outs[0]}")

        def _export_roll_batch():
            if not photos:
                messagebox.showinfo("提示", "当前卷尚未关联本地底片文件夹。")
                return
            out_dir = photos[0].parent / "developed"
            ok = messagebox.askyesno(
                "整卷批量冲洗",
                f"将按当前参数把本卷共 {len(photos)} 张底片非破坏性输出到：\n{out_dir}\n\n（原底片绝不被修改）是否开始？",
            )
            if not ok:
                return
            outs = batch_develop_photos(photos, self._darkroom_params, out_dir)
            add_album = messagebox.askyesno(
                "整卷冲洗完成",
                f"已成功输出 {len(outs)} 张正片至：\n{out_dir}\n\n是否立即将该正片目录导入为新相册？",
            )
            if add_album:
                self.store.import_local_photo_folders(out_dir)
                self._refresh_view()

        ClassicPillButton(ctrl_footer, text="导出当前正片 (developed/)", variant="green", height=self._px(30), radius=6, font=self._font(9, "bold"), parent_bg=s.surface, command=_export_single).pack(fill="x", pady=(0, 4))
        sub_exp = tk.Frame(ctrl_footer, bg=s.surface)
        sub_exp.pack(fill="x")
        sub_exp.columnconfigure(0, weight=1)
        ClassicPillButton(sub_exp, text=f"整卷批量冲洗 ({len(photos)}张)", variant="blue", height=self._px(27), radius=6, font=self._font(8), parent_bg=s.surface, command=_export_roll_batch).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ClassicPillButton(sub_exp, text="重置", height=self._px(27), radius=5, font=self._font(8), parent_bg=s.surface, command=_reset_all).grid(row=0, column=1, sticky="e")

        _render_preview(reset_view=True)

    def _darkroom_open_single_file(self):
        p = filedialog.askopenfilename(
            title="选择翻拍底片或照片（支持 JPG/PNG/TIFF/WEBP/RAW）",
            filetypes=[("图像文件", "*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.webp;*.dng;*.cr2;*.cr3;*.nef;*.arw;*.raf"), ("所有文件", "*.*")],
        )
        if not p:
            return
        self._darkroom_custom_path = Path(p)
        self._render_darkroom_tab()

    def _render_gps_tab(self):
        s = self.skin
        rec = self._current_record()
        if not rec:
            tk.Label(self.stage_host, text="暂无胶卷记录。", font=("Microsoft YaHei UI", 11), bg=s.bg, fg=s.muted).pack(expand=True)
            return

        frame_exif = self.store.get_frame_exif_for_record(rec)
        exif_by_frame = {int(e["frame"]): e for e in frame_exif}
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None and e.get("longitude") is not None)
        total_frames = max(int(rec.get("totalFrames") or 36), max(exif_by_frame.keys(), default=0))
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        photos = list_roll_photos(album_dir) if album_dir else []
        frame_map, _ = parse_notes_by_frame(rec.get("shootNote"))

        hdr = tk.Frame(self.stage_host, bg=s.bg, padx=18, pady=10)
        hdr.pack(fill="x")
        hdr.columnconfigure(1, weight=1)
        ic = self.assets.get_classic_icon("gps", 32)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).grid(row=0, column=0, sticky="w", padx=(0, 10))
        col = tk.Frame(hdr, bg=s.bg)
        col.grid(row=0, column=1, sticky="ew", padx=(0, 10))
        tk.Label(col, text=f"{rec['filmName']} — GPS 轨迹与坐标台", font=self._font(14, "bold", family="Georgia"), bg=s.bg, fg="#634B45", anchor="w").pack(anchor="w")
        tk.Label(col, text=f"相机：{rec['camera']}  ·  已标记 GPS：{gps_cnt} / {total_frames} 帧  ·  单击定位 · 双击编辑 · 右键地图拾取", font=self._font(8), bg=s.bg, fg=s.muted, anchor="w").pack(anchor="w")
        gps_acts = tk.Frame(hdr, bg=s.bg)
        gps_acts.grid(row=0, column=2, sticky="e")
        ClassicPillButton(gps_acts, text="批量设GPS", icon=self.assets.get_classic_icon("gps", 14), command=lambda: self._batch_set_gps_dialog(rec), height=self._px(26), radius=6, font=self._font(8), parent_bg=s.bg).pack(side="left", padx=2)
        ClassicPillButton(gps_acts, text="导入GPX", icon=self.assets.get_classic_icon("import_gpx", 14), command=lambda: self._import_gpx_for_roll(rec), height=self._px(26), radius=6, font=self._font(8), parent_bg=s.bg).pack(side="left", padx=2)
        ClassicPillButton(gps_acts, text="导出GPX", icon=self.assets.get_classic_icon("export_gpx", 14), command=lambda: self._export_gpx_for_roll(rec, frame_exif), height=self._px(26), radius=6, font=self._font(8), parent_bg=s.bg).pack(side="left", padx=(2, 0))

        split = tk.PanedWindow(self.stage_host, orient="horizontal", bg="#E5E7EB", sashwidth=6, relief="flat")
        split.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        # 左半：36 帧 GPS 坐标表
        tbl_outer, tbl_box = make_classic_card(split, s, padx=6, pady=6)
        split.add(tbl_outer, minsize=380, width=520)

        cols = ("frame", "photo", "lat", "lon", "time", "note")
        tree = ttk.Treeview(tbl_box, columns=cols, show="headings", style="RollEase.Treeview")
        for cid, cname, cw in [("frame", "帧号", 48), ("photo", "对应成片", 112), ("lat", "纬度", 82), ("lon", "经度", 82), ("time", "时间", 88), ("note", "备注", 100)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=cw, minwidth=44, stretch=(cid in ("photo", "note")), anchor="center" if cid in ("frame", "lat", "lon") else "w")
        vsb = ClassicScrollbar(tbl_box, command=tree.yview, width=15, parent_bg=s.surface)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        gps_points: list[tuple[int, float, float]] = []
        for fno in range(1, total_frames + 1):
            fm = exif_by_frame.get(fno)
            photo_name = photos[fno - 1].name if fno <= len(photos) else "（未关联）"
            has_coord = bool(fm and fm.get("latitude") is not None and fm.get("longitude") is not None)
            if has_coord:
                gps_points.append((fno, float(fm["latitude"]), float(fm["longitude"])))
            lat_s = f"{float(fm['latitude']):.6f}" if has_coord else "—"
            lon_s = f"{float(fm['longitude']):.6f}" if has_coord else "—"
            ts_s = datetime.datetime.fromtimestamp(int(fm["timestampMs"]) / 1000.0).strftime("%m-%d %H:%M") if (fm and fm.get("timestampMs")) else "—"
            notes_txt = " ; ".join(([str(fm["note"])] if (fm and fm.get("note")) else []) + frame_map.get(fno, []))
            tree.insert("", "end", iid=str(fno), values=(f"#{fno:02d}", photo_name, lat_s, lon_s, ts_s, notes_txt))

        # 右半：内置交互式地图（支持整卷拍摄轨迹连线、逐帧图钉、地图源切换、右键地图直接拾取坐标写入当前帧）
        map_outer, map_box = make_classic_card(split, s, padx=6, pady=6)
        split.add(map_outer, minsize=380)

        map_widget = None
        map_bar = tk.Frame(map_box, bg=s.surface)
        map_bar.pack(fill="x", pady=(0, 6))
        map_bar.columnconfigure(0, weight=1)
        tk.Label(map_bar, text="轨迹地图（右键拾取坐标）", font=self._font(8, "bold"), bg=s.surface, fg="#634B45", anchor="w").grid(row=0, column=0, sticky="ew", padx=(0, 6))

        tile_sources = {
            "osm": ("OSM", "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"),
            "gaode": ("高德", "https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}"),
            "sat": ("卫星", "https://mt0.google.com/vt/lyrs=s&hl=zh-CN&x={x}&y={y}&z={z}"),
        }
        cur_tile = [self.store.get_setting("map_tile_source", "osm")]
        if cur_tile[0] not in tile_sources:
            cur_tile[0] = "osm"

        def _switch_tile(key_t: str):
            cur_tile[0] = key_t
            self.store.set_setting("map_tile_source", key_t)
            if map_widget is not None:
                map_widget.set_tile_server(tile_sources[key_t][1], max_zoom=19)

        tile_grp = tk.Frame(map_bar, bg=s.surface)
        tile_grp.grid(row=0, column=1, sticky="e")
        for tk_k, (tk_lbl, _) in tile_sources.items():
            ClassicPillButton(
                tile_grp, text=tk_lbl, height=self._px(23), radius=5, font=self._font(8),
                parent_bg=s.surface, command=lambda k=tk_k: _switch_tile(k),
            ).pack(side="left", padx=2)

        try:
            import tkintermapview

            map_widget = tkintermapview.TkinterMapView(map_box, corner_radius=4)
            map_widget.pack(fill="both", expand=True)
            map_widget.set_tile_server(tile_sources[cur_tile[0]][1], max_zoom=19)

            if gps_points:
                for fno, lat, lon in gps_points:
                    map_widget.set_marker(lat, lon, text=f"#{fno:02d}")
                if len(gps_points) >= 2:
                    map_widget.set_path([(lat, lon) for _, lat, lon in gps_points], color="#25648B", width=3)
                avg_lat = sum(p[1] for p in gps_points) / len(gps_points)
                avg_lon = sum(p[2] for p in gps_points) / len(gps_points)
                map_widget.set_position(avg_lat, avg_lon)
                map_widget.set_zoom(13 if len(gps_points) > 1 else 15)
            else:
                map_widget.set_position(35.6762, 139.6503)
                map_widget.set_zoom(5)

            def _pick_coord_for_selected(coords):
                lat, lon = float(coords[0]), float(coords[1])
                rid = self._record_remote_id(rec)
                if rid is None:
                    return
                fno = self.selected_frame_no or 1
                self.store.set_frame_gps(rid, fno, lat, lon, camera=str(rec.get("camera") or ""))
                self._refresh_view()

            map_widget.add_right_click_menu_command(
                label="将此坐标设为当前选中帧 GPS",
                command=_pick_coord_for_selected,
                pass_coords=True,
            )
            self._active_map_widget = map_widget
        except Exception as exc:
            self._active_map_widget = None
            tk.Label(
                map_box,
                text=f"内置地图初始化失败（可点击底部「地图」在浏览器打开）：\n{exc}",
                font=self._font(9),
                bg=s.surface,
                fg=s.muted,
                justify="center",
            ).pack(expand=True)

        def _edit_sel(_e=None):
            sel = tree.selection()
            if sel:
                fno = int(sel[0])
                self.selected_frame_no = fno
                self._edit_single_frame_gps_dialog(rec, fno, exif_by_frame.get(fno))

        def _on_sel(_e=None):
            sel = tree.selection()
            if sel:
                fno = int(sel[0])
                self.selected_frame_no = fno
                fm = exif_by_frame.get(fno)
                p = photos[fno - 1] if fno <= len(photos) else None
                self._update_blue_bar_and_tray(rec, fno, p, fm, frame_map.get(fno, []))
                if map_widget is not None and fm and fm.get("latitude") is not None and fm.get("longitude") is not None:
                    map_widget.set_position(float(fm["latitude"]), float(fm["longitude"]))
                    if map_widget.zoom < 14:
                        map_widget.set_zoom(15)

        tree.bind("<<TreeviewSelect>>", _on_sel)
        tree.bind("<Double-1>", _edit_sel)

    def _render_stock_tab(self):
        s = self.skin
        films = self.store.get_films(in_stock_only=True)
        wrap = tk.Frame(self.stage_host, bg=s.bg, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        hdr = tk.Frame(wrap, bg=s.bg)
        hdr.pack(fill="x", pady=(0, 10))
        ic = self.assets.get_classic_icon("film_stock", 32)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"在库胶卷总览（共 {len(films)} 卷）", font=("Georgia", 13, "bold"), bg=s.bg, fg=s.text).pack(side="left")

        outer, box = make_classic_card(wrap, s, padx=6, pady=6)
        outer.pack(fill="both", expand=True)
        cols = ("name", "format", "location", "expiry", "price", "note")
        tree = ttk.Treeview(box, columns=cols, show="headings", style="RollEase.Treeview")
        for col, title, w in [("name", "胶卷型号", 240), ("format", "画幅", 80), ("location", "存放位置", 110), ("expiry", "有效期至", 120), ("price", "单价", 80), ("note", "备注", 300)]:
            tree.heading(col, text=title)
            tree.column(col, width=w, anchor="center" if col in ("format", "location", "expiry", "price") else "w")
        for f in films:
            price = f"¥{f['purchasePrice']}" if f.get("purchasePrice") is not None else "—"
            tree.insert("", "end", values=(f["name"], f.get("format") or "135", f["location"], fmt_date(f["expiryDateMillis"]), price, f.get("note") or ""))
        tree.pack(fill="both", expand=True)

    def _render_cameras_tab(self):
        s = self.skin
        cams = self.store.get_cameras()
        wrap = tk.Frame(self.stage_host, bg=s.bg, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        hdr = tk.Frame(wrap, bg=s.bg)
        hdr.pack(fill="x", pady=(0, 10))
        ic = self.assets.get_classic_icon("camera", 32)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"我的相机库（共 {len(cams)} 台）", font=("Georgia", 13, "bold"), bg=s.bg, fg=s.text).pack(side="left")

        for cam in cams:
            outer, card = make_classic_card(wrap, s, padx=14, pady=10)
            outer.pack(fill="x", pady=4)
            logo = self.assets.get_cam_logo(cam.get("logoKey"), 24)
            if logo:
                tk.Label(card, image=logo, bg=s.surface).pack(side="left", padx=(0, 12))
            tk.Label(card, text=f"{cam['name']}   [{cam['format']}]", font=("Microsoft YaHei UI", 11, "bold"), bg=s.surface, fg=s.text).pack(side="left")
            if cam.get("note"):
                tk.Label(card, text=f"·  {cam['note']}", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(side="left", padx=10)

    def _toggle_lan_sync(self):
        if self.lan_server.is_running:
            self.lan_server.stop()
        else:
            self.lan_server.start()
        self._switch_tab("sync")

    def _render_sync_tab(self):
        s = self.skin
        sync_cv = tk.Canvas(self.stage_host, bg=s.bg, highlightthickness=0)
        sync_sb = ClassicScrollbar(self.stage_host, command=sync_cv.yview, width=15, parent_bg=s.bg)
        wrap = tk.Frame(sync_cv, bg=s.bg, padx=20, pady=14)
        sync_win = sync_cv.create_window((0, 0), window=wrap, anchor="nw")
        wrap.bind("<Configure>", lambda _e: sync_cv.configure(scrollregion=sync_cv.bbox("all")))
        sync_cv.bind("<Configure>", lambda e: sync_cv.itemconfig(sync_win, width=e.width))
        sync_cv.configure(yscrollcommand=sync_sb.set)
        sync_cv.pack(side="left", fill="both", expand=True)
        sync_sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(sync_cv)

        lan_outer, lan_card = make_classic_card(wrap, s, padx=18, pady=14)
        lan_outer.pack(fill="x", pady=(0, 12))
        hdr = tk.Frame(lan_card, bg=s.surface)
        hdr.pack(fill="x", pady=(0, 6))
        ic = self.assets.get_classic_icon("sync", 28)
        if ic:
            tk.Label(hdr, image=ic, bg=s.surface).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text="局域网 Wi-Fi 扫码自动同步（免注册、不经云端）", font=("Microsoft YaHei UI", 11, "bold"), bg=s.surface, fg=s.text).pack(side="left")
        tk.Label(lan_card, text="开启后，用手机「不胶虑 → 设置 → 局域网扫码同步」或系统相机一扫下方二维码，即可自动双向合并胶卷库存、相机、装拍记录与帧级 GPS。", font=("Microsoft YaHei UI", 8), bg=s.surface, fg=s.muted).pack(anchor="w", pady=(0, 10))

        lan_row = tk.Frame(lan_card, bg=s.surface)
        lan_row.pack(fill="x")
        running = self.lan_server.is_running
        ClassicPillButton(
            lan_row, text="停止局域网服务" if running else "启动局域网扫码同步",
            variant="silver" if running else "green", height=30, radius=7, parent_bg=s.surface, command=self._toggle_lan_sync,
        ).pack(side="left")

        if running:
            if getattr(self.lan_server, "is_loopback_fallback", False):
                tk.Label(
                    lan_card,
                    text="警告：当前仅绑定到本机环回地址 127.0.0.1，手机无法扫码连接，请检查 Wi-Fi 网络或 Windows 防火墙。",
                    font=("Microsoft YaHei UI", 9, "bold"),
                    bg="#FFF4D6",
                    fg="#8A5200",
                    padx=10,
                    pady=6,
                    anchor="w",
                ).pack(fill="x", pady=(8, 0))
            tk.Label(lan_row, text=f"  地址：{self.lan_server.url}    |    6 位动态 PIN：{self.lan_server.pin}", font=("Consolas", 10, "bold"), bg=s.surface, fg=s.text).pack(side="left", padx=12)
            ClassicPillButton(
                lan_row, text="复制地址", height=28, radius=7, parent_bg=s.surface,
                command=lambda: (self.clipboard_clear(), self.clipboard_append(self.lan_server.url), messagebox.showinfo("已复制", f"已复制局域网地址：\n{self.lan_server.url}")),
            ).pack(side="right")

            qr_wrap = tk.Frame(lan_card, bg=s.surface_alt, highlightbackground=s.border, highlightthickness=1, padx=14, pady=12)
            qr_wrap.pack(fill="x", pady=(12, 0))
            try:
                import qrcode
                qr_img = qrcode.make(self.lan_server.qr_payload).convert("RGB").resize((164, 164), Image.Resampling.NEAREST)
                qr_tk = ImageTk.PhotoImage(qr_img)
                self._ui_refs.append(qr_tk)
                qr_frame = tk.Frame(qr_wrap, bg="#FFFFFF", padx=6, pady=6, highlightbackground=s.border, highlightthickness=1)
                qr_frame.pack(side="left")
                tk.Label(qr_frame, image=qr_tk, bg="#FFFFFF").pack()
            except Exception as exc:
                tk.Label(qr_wrap, text=f"二维码生成失败：{exc}", bg=s.surface_alt, fg=s.muted).pack(side="left")

            qr_info = tk.Frame(qr_wrap, bg=s.surface_alt, padx=16)
            qr_info.pack(side="left", fill="both", expand=True)
            tk.Label(qr_info, text="手机一扫自动双向同步", font=("Microsoft YaHei UI", 11, "bold"), bg=s.surface_alt, fg=s.text).pack(anchor="w")
            tk.Label(
                qr_info,
                text=(
                    "1. 确保手机与电脑连接同一个 Wi-Fi 局域网\n"
                    "2. 打开手机「不胶虑 → 设置 → 局域网扫码同步」或直接用系统相机扫码\n"
                    "3. 自动合并胶卷库存、相机库、装拍记录与全部帧级 GPS 坐标\n"
                    f"4. 动态配对 PIN：{self.lan_server.pin}（同一来源输错 5 次自动锁定该 IP）"
                ),
                font=("Microsoft YaHei UI", 9),
                bg=s.surface_alt,
                fg=s.muted,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))

        log_text = "\n".join(self._lan_logs[-4:]) if self._lan_logs else "等待手机扫码连接..."
        self._lan_log_lbl = tk.Label(
            lan_card, text=log_text, font=("Consolas", 8), bg=s.surface_alt, fg=s.muted,
            justify="left", anchor="w", padx=10, pady=6,
        )
        if running or self._lan_logs:
            self._lan_log_lbl.pack(fill="x", pady=(10, 0))

        wd_outer, card = make_classic_card(wrap, s, padx=18, pady=14)
        wd_outer.pack(fill="x")
        tk.Label(card, text="个人 WebDAV 云盘（坚果云 / NAS）与本地成片总根目录", font=("Microsoft YaHei UI", 10, "bold"), bg=s.surface, fg=s.text).pack(anchor="w", pady=(0, 8))
        fields = [
            ("wd_url", "WebDAV 服务器地址", "https://dav.jianguoyun.com/dav/"),
            ("wd_user", "WebDAV 账号 / 邮箱", ""),
            ("wd_pass", "WebDAV 应用密码", ""),
            ("wd_path", "同步文件名", "FilmStock/backup.json"),
            ("album_root", "本地成片总根目录（换机便携）", ""),
        ]
        entries: dict[str, tk.Entry] = {}
        for key, label, default in fields:
            row = tk.Frame(card, bg=s.surface)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, width=26, anchor="w", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted).pack(side="left")
            ent = tk.Entry(row, font=("Consolas", 9), bg=s.surface_alt, fg=s.text, insertbackground=s.text, show="*" if key == "wd_pass" else "")
            raw_val = self.store.get_setting(key, default)
            init_val = unprotect_secret(raw_val) if key == "wd_pass" else raw_val
            ent.insert(0, init_val)
            ent.pack(side="left", fill="x", expand=True, ipady=3)
            if key == "album_root":
                ClassicPillButton(row, text="选择目录", height=25, radius=6, parent_bg=s.surface, command=lambda e=ent: self._pick_dir_into(e)).pack(side="left", padx=(6, 0))
            entries[key] = ent

        def _save_cfg(silent: bool = False):
            for k, e in entries.items():
                val = e.get().strip()
                if k == "wd_pass":
                    val = protect_secret(val) if val else ""
                self.store.set_setting(k, val)
            if not silent:
                messagebox.showinfo("已保存", "WebDAV（密码已使用本机 DPAPI 加密）与成片总目录配置已保存。")

        btn_row = tk.Frame(card, bg=s.surface)
        btn_row.pack(fill="x", pady=(12, 0))
        ClassicPillButton(btn_row, text="保存配置", height=28, radius=7, parent_bg=s.surface, command=lambda: _save_cfg(False)).pack(side="left")
        ClassicPillButton(btn_row, text="WebDAV 双向合并", variant="blue", height=28, radius=7, parent_bg=s.surface, command=lambda: (_save_cfg(True), self._sync_webdav())).pack(side="left", padx=8)
        ClassicPillButton(btn_row, text="导出本地 JSON", height=28, radius=7, parent_bg=s.surface, command=self._export_json_file).pack(side="right")

    def _contact_sheet_align_dialog(self, rec: dict, album_dir: Path, photos: list[Path]):
        """整页底片照自动对齐乱序冲扫数码照对话框（纯本地离线 · 非破坏性排序）。"""
        s = self.skin
        dlg = tk.Toplevel(self)
        dlg.title(f"底片页自动对齐 — {rec.get('filmName', '')}")
        dlg.geometry("940x680")
        dlg.minsize(780, 540)
        dlg.configure(bg=s.bg)
        dlg.transient(self)

        state: dict = {
            "sheet_path": None,
            "matches": [],
            "thumbs": [],
            "swap_idx": None,
            "busy": False,
        }

        top_card = make_classic_card(dlg, s, padx=12, pady=10)
        top_card.pack(fill="x", padx=12, pady=(10, 6))

        r1 = tk.Frame(top_card, bg=s.surface)
        r1.pack(fill="x")
        sheet_lbl_var = tk.StringVar(value="未选择整页底片照（支持透光翻拍的 6×6 底片保护页照片或接触印样）")

        def _pick_sheet():
            p = filedialog.askopenfilename(
                parent=dlg,
                title="选择整页底片照 / 接触印样",
                filetypes=[("图片文件", "*.jpg *.jpeg *.png *.tif *.tiff *.webp *.bmp"), ("所有文件", "*.*")],
            )
            if p:
                state["sheet_path"] = Path(p)
                sheet_lbl_var.set(f"底片页：{Path(p).name}")

        ClassicPillButton(r1, text="选择整页底片照", variant="blue", height=28, radius=6, parent_bg=s.surface, command=_pick_sheet).pack(side="left")
        tk.Label(r1, textvariable=sheet_lbl_var, font=self._font(9), bg=s.surface, fg=s.text, anchor="w").pack(side="left", fill="x", expand=True, padx=10)

        r2 = tk.Frame(top_card, bg=s.surface)
        r2.pack(fill="x", pady=(8, 0))
        rows_var = tk.IntVar(value=6)
        cols_var = tk.IntVar(value=6)
        mode_map = {"彩负反相": "color_neg", "黑白负片": "bw_neg", "正片/印样": "positive"}
        mode_var = tk.StringVar(value="彩负反相")
        row_ord_map = {"从上到下": "top_to_bottom", "从下到上": "bottom_to_top"}
        row_ord_var = tk.StringVar(value="从上到下")
        col_ord_map = {"从左到右": "left_to_right", "从右到左": "right_to_left"}
        col_ord_var = tk.StringVar(value="从左到右")

        tk.Label(r2, text="行数:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        tk.Spinbox(r2, from_=1, to=12, width=3, textvariable=rows_var, font=self._font(9)).pack(side="left", padx=(3, 10))
        tk.Label(r2, text="列数:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        tk.Spinbox(r2, from_=1, to=12, width=3, textvariable=cols_var, font=self._font(9)).pack(side="left", padx=(3, 10))
        tk.Label(r2, text="类型:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=mode_var, values=list(mode_map.keys()), state="readonly", width=10).pack(side="left", padx=(3, 10))
        tk.Label(r2, text="行序:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=row_ord_var, values=list(row_ord_map.keys()), state="readonly", width=8).pack(side="left", padx=(3, 8))
        tk.Label(r2, text="列序:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=col_ord_var, values=list(col_ord_map.keys()), state="readonly", width=8).pack(side="left", padx=(3, 10))

        status_var = tk.StringVar(value=f"当前相册共 {len(photos)} 张照片。选择整页底片照后点击「开始智能对齐」。")

        # 滚动结果区
        body_wrap = tk.Frame(dlg, bg=s.bg)
        body_wrap.pack(fill="both", expand=True, padx=12, pady=4)
        cv = tk.Canvas(body_wrap, bg="#FFFFFF", highlightthickness=1, highlightbackground=s.border)
        sb = ClassicScrollbar(body_wrap, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg="#FFFFFF")
        win_id = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win_id, width=e.width))
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        def _render_matches():
            for w in inner.winfo_children():
                w.destroy()
            state["thumbs"].clear()
            matches: list[SheetMatchItem] = state["matches"]
            if not matches:
                tk.Label(inner, text="尚未运行对齐", font=self._font(10), bg="#FFFFFF", fg=s.muted).pack(pady=40)
                return

            def _toggle_swap(idx: int):
                prev = state["swap_idx"]
                if prev is None:
                    state["swap_idx"] = idx
                    status_var.set(f"已选中 #{idx + 1:02d}，请点击另一行的「交换」即可互换两张数码照位置。")
                    _render_matches()
                elif prev == idx:
                    state["swap_idx"] = None
                    status_var.set("已取消交换选择。")
                    _render_matches()
                else:
                    a, b = matches[prev], matches[idx]
                    a.photo_path, b.photo_path = b.photo_path, a.photo_path
                    a.score, b.score = b.score, a.score
                    a.orientation, b.orientation = b.orientation, a.orientation
                    state["swap_idx"] = None
                    status_var.set(f"已互换 #{prev + 1:02d} 与 #{idx + 1:02d}。")
                    _render_matches()

            for idx, item in enumerate(matches):
                row_bg = "#EDF5FF" if state["swap_idx"] == idx else ("#FFFFFF" if idx % 2 == 0 else "#F7F9FC")
                rf = tk.Frame(inner, bg=row_bg, padx=10, pady=6)
                rf.pack(fill="x")

                tk.Label(rf, text=f"#{item.frame_no:02d}", width=4, font=self._font(10, "bold"), bg=row_bg, fg="#25648B").pack(side="left")

                c_im = item.cell_image.copy()
                c_im.thumbnail((96, 64), Image.Resampling.LANCZOS)
                c_tk = ImageTk.PhotoImage(c_im)
                state["thumbs"].append(c_tk)
                tk.Label(rf, image=c_tk, bg="#1C2026", bd=1, relief="solid").pack(side="left", padx=(4, 8))

                tk.Label(rf, text="→", font=self._font(11, "bold"), bg=row_bg, fg=s.muted).pack(side="left", padx=4)

                if item.photo_path and item.photo_path.exists():
                    try:
                        p_im = ImageOps.exif_transpose(Image.open(item.photo_path)).convert("RGB")
                        p_im.thumbnail((96, 64), Image.Resampling.LANCZOS)
                        p_tk = ImageTk.PhotoImage(p_im)
                        state["thumbs"].append(p_tk)
                        tk.Label(rf, image=p_tk, bg="#1C2026", bd=1, relief="solid").pack(side="left", padx=(4, 10))
                    except Exception:
                        tk.Label(rf, text="[读取失败]", width=12, bg=row_bg, fg=s.muted).pack(side="left", padx=(4, 10))
                    info_txt = f"{item.photo_path.name}\n相似度 {int(item.score * 100)}%  ·  方向 {item.orientation}"
                    info_fg = "#1B6E41" if item.score >= 0.65 else ("#B45309" if item.score >= 0.45 else "#B91C1C")
                else:
                    tk.Label(rf, text="（空位/未匹配）", width=14, font=self._font(9), bg=row_bg, fg=s.muted).pack(side="left", padx=(4, 10))
                    info_txt = "该底片格无对应照片"
                    info_fg = s.muted

                tk.Label(rf, text=info_txt, font=self._font(9), bg=row_bg, fg=info_fg, justify="left", anchor="w").pack(side="left", fill="x", expand=True)

                swap_txt = "取消选中" if state["swap_idx"] == idx else ("与选中互换" if state["swap_idx"] is not None else "交换")
                ClassicPillButton(rf, text=swap_txt, height=24, radius=5, parent_bg=row_bg, command=lambda i=idx: _toggle_swap(i)).pack(side="right", padx=(8, 0))
                tk.Frame(inner, bg="#E6E9EE", height=1).pack(fill="x")

        def _run_align():
            if state["busy"]:
                return
            sp = state.get("sheet_path")
            if not sp or not Path(sp).exists():
                messagebox.showwarning("请先选择底片照", "请先点击「选择整页底片照」导入翻拍的整页底片图。", parent=dlg)
                return
            state["busy"] = True
            status_var.set("正在切分底片页并反相识别，请稍候...")

            r_cnt = max(1, min(12, int(rows_var.get())))
            c_cnt = max(1, min(12, int(cols_var.get())))
            f_mode = mode_map.get(mode_var.get(), "color_neg")
            r_ord = row_ord_map.get(row_ord_var.get(), "top_to_bottom")
            c_ord = col_ord_map.get(col_ord_var.get(), "left_to_right")

            def _worker():
                try:
                    cells = slice_contact_sheet(
                        Path(sp),
                        rows=r_cnt,
                        cols=c_cnt,
                        row_order=r_ord,
                        col_order=c_ord,
                        film_mode=f_mode,
                    )
                    def _prog(cur: int, tot: int):
                        dlg.after(0, lambda a=cur, b=tot: status_var.set(f"正在比对第 {a}/{b} 张冲扫照片（测试 8 种方向）..."))
                    matches = match_photos_to_sheet(cells, photos, progress_cb=_prog)
                    def _done():
                        state["busy"] = False
                        state["matches"] = matches
                        state["swap_idx"] = None
                        matched_cnt = sum(1 for m in matches if m.photo_path is not None)
                        status_var.set(f"匹配完成：{matched_cnt}/{len(photos)} 张已按底片页对齐（点击「交换」可手动微调）。")
                        _render_matches()
                    dlg.after(0, _done)
                except Exception as exc:
                    dlg.after(0, lambda err=str(exc): (state.__setitem__("busy", False), status_var.set(f"对齐失败：{err}"), messagebox.showerror("对齐失败", err, parent=dlg)))

            threading.Thread(target=_worker, daemon=True).start()

        ClassicPillButton(r2, text="开始智能对齐", variant="green", height=26, radius=6, parent_bg=s.surface, command=_run_align).pack(side="right")

        # 底部操作条
        foot = tk.Frame(dlg, bg=s.bg)
        foot.pack(fill="x", padx=12, pady=(6, 10))
        tk.Label(foot, textvariable=status_var, font=self._font(9), bg=s.bg, fg=s.muted, anchor="w").pack(side="left", fill="x", expand=True)

        def _apply_order():
            matches: list[SheetMatchItem] = state["matches"]
            ordered = [m.photo_path.name for m in matches if m.photo_path is not None]
            if not ordered:
                messagebox.showwarning("暂无结果", "请先运行「开始智能对齐」。", parent=dlg)
                return
            save_album_frame_order(album_dir, ordered)
            messagebox.showinfo(
                "已应用底片顺序",
                f"已将 {len(ordered)} 张照片的帧序写入 {ORDER_FILE_NAME}（未修改原文件名）。\n相册缩略图、逐帧拍摄笔记与 GPS 坐标现已按新顺序自动对齐！",
                parent=dlg,
            )
            dlg.destroy()
            self._refresh_view()

        def _reset_order():
            removed = clear_album_frame_order(album_dir)
            messagebox.showinfo("已还原", "已清除自定义底片对齐排序，恢复按文件名自然排序。" if removed else "当前未启用自定义排序。", parent=dlg)
            dlg.destroy()
            self._refresh_view()

        ClassicPillButton(foot, text="还原默认顺序", height=28, radius=6, parent_bg=s.bg, command=_reset_order).pack(side="right", padx=(6, 0))
        ClassicPillButton(foot, text="应用排序到相册", variant="green", height=28, radius=6, parent_bg=s.bg, command=_apply_order).pack(side="right", padx=(6, 0))

    def _pick_dir_into(self, entry: tk.Entry):
        d = filedialog.askdirectory(title="选择本地成片总根目录")
        if d:
            entry.delete(0, "end")
            entry.insert(0, d)

    def _import_json_file(self):
        p = filedialog.askopenfilename(title="选择手机端导出的 Sync v4 JSON 备份", filetypes=[("JSON 文件", "*.json")])
        if not p:
            return
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
            summary = self.store.merge_v4_dict(data)
            messagebox.showinfo(
                "合并导入成功",
                f"已无损合并（按 syncId Last-Write-Wins）：\n胶卷 {summary['in_stock']} 卷 · 相机 {summary['cameras']} 台 · 装拍 {summary['records']} 条 · EXIF/GPS {summary['exif_frames']} 帧",
            )
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("导入失败", str(e))

    def _export_json_file(self):
        p = filedialog.asksaveasfilename(title="导出 Sync v4 JSON 备份", defaultextension=".json", initialfile=f"RollEase_Desktop_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.json", filetypes=[("JSON 文件", "*.json")])
        if not p:
            return
        Path(p).write_text(json.dumps(self.store.build_v4_json_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("导出成功", f"已导出完整 Sync v4 备份至：\n{p}")

    def _sync_webdav(self):
        url = self.store.get_setting("wd_url", "").rstrip("/")
        user = self.store.get_setting("wd_user", "")
        pwd = unprotect_secret(self.store.get_setting("wd_pass", ""))
        rel = self.store.get_setting("wd_path", "FilmStock/backup.json").lstrip("/")
        if not url or not user or not pwd:
            messagebox.showwarning("配置不完整", "请先填写 WebDAV 地址、账号与应用密码。")
            return
        try:
            res = self.store.webdav_bidirectional_sync(url, user, pwd, rel)
            messagebox.showinfo(
                "WebDAV 双向合并成功",
                f"已完成云端拉取合并并上传最新 Sync v4：\n{url}/{rel}\n"
                f"在库胶卷 {res['in_stock']} 卷 · 装拍记录 {res['records']} 条 · 相机 {res['cameras']} 台",
            )
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("WebDAV 同步失败", str(e))


if __name__ == "__main__":
    app = RollEaseDesktopApp()
    app.mainloop()
