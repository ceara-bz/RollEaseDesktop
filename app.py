# -*- coding: utf-8 -*-
"""
RollEase Desktop（不胶虑桌面端 · 经典银白胶片相册）
主窗口壳层与核心相册视图。功能域已拆分为独立模块：
  - desktop_assets.py   图标资源缓存与基础日期/标题条工具
  - darkroom_view.py    翻拍冲扫暗房工作台（DarkroomMixin）
  - gps_view.py         GPS 地图坐标台（GpsMixin）
  - sync_stock_view.py  胶卷库存、相机库、局域网/WebDAV 同步（SyncStockMixin）
  - album_dialogs.py    相册弹窗、底片页对齐与印样导出（AlbumDialogsMixin）
  - exif_gpx.py         帧号笔记 / GPX / CSV / EXIF 纯函数（由 sync_store.py re-export）
"""
from __future__ import annotations

import ctypes
import sys

if sys.platform == "win32":
    try:
        # 必须在 import tkinter / clr 之前将主线程设为 STA，确保 Edge WebView2 与 Tkinter 同线程零死锁运行
        ctypes.windll.ole32.OleInitialize(0)
    except Exception:
        pass

import datetime
import hashlib
import os
import queue
import subprocess
import threading
import tkinter as tk
from collections import OrderedDict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from album_dialogs import AlbumDialogsMixin
from darkroom_view import DarkroomMixin
from desktop_assets import (
    VIEWER_PREVIEW_MAX_SIDE,
    AssetCache,
    fmt_date,
    fmt_year,
)
from film_darkroom import DarkroomParams, RAW_EXTS, load_scan_image
from glass_theme import (
    CLASSIC_SKIN,
    ClassicPillButton,
    ClassicScrollbar,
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
    render_glossy_star_icon,
)
from gps_view import GpsMixin
from i18n import LANG_EN, LANG_ZH, detect_default_language, install_tk_i18n_hooks, set_active_lang, tr
from lan_sync import LanSyncServer
from offline_map import OfflineVectorMapCanvas
from sync_stock_view import SyncStockMixin
from sync_store import (
    APP_VERSION,
    DB_PATH,
    DesktopStore,
    RESOURCE_DIR,
    classify_roll_bucket,
    current_camera_name,
    extract_frame_shooting_specs,
    has_shooting_record,
    list_roll_photos,
    parse_notes_by_frame,
)


class RollEaseDesktopApp(
    DarkroomMixin,
    GpsMixin,
    SyncStockMixin,
    AlbumDialogsMixin,
    tk.Tk,
):
    def __init__(self):
        enable_windows_dpi_awareness()
        super().__init__()
        self.title(f"RollEase Desktop {APP_VERSION} · 不胶虑胶片相册")
        self.geometry("1360x860")
        self.minsize(1060, 680)
        try:
            _ico_png = (RESOURCE_DIR / "assets" / "app_icon.png")
            if not _ico_png.exists():
                _ico_png = Path(__file__).resolve().parent / "assets" / "app_icon.png"
            if _ico_png.exists():
                self._app_icon_tk = ImageTk.PhotoImage(
                    Image.open(_ico_png).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
                )
                self.iconphoto(True, self._app_icon_tk)
        except Exception:
            pass

        self.skin = CLASSIC_SKIN
        self.store = DesktopStore()
        self.assets = AssetCache()
        saved_lang = self.store.get_setting("ui_lang", "")
        self.ui_lang: str = saved_lang if saved_lang in (LANG_ZH, LANG_EN) else detect_default_language()
        install_tk_i18n_hooks()
        set_active_lang(self.ui_lang)
        self.title(tr(self.ui_lang, "app_title", ver=APP_VERSION))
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
        self._preview_pil_cache: OrderedDict[tuple[str, int, int, int], Image.Image] = OrderedDict()
        self._viewer_pil_cache: OrderedDict[tuple[str, int, int, int], Image.Image] = OrderedDict()
        self._orig_dims_cache: dict[tuple[str, int], tuple[int, int]] = {}
        self._thumb_cache: OrderedDict[tuple[str, int, int, int, int], ImageTk.PhotoImage] = OrderedDict()
        self._active_grid_resize_cb = None
        self._active_refresh_single_cb = None
        self._active_zoom_canvas: ZoomPanCanvas | None = None
        self._full_viewer_ui: dict | None = None
        self._darkroom_params = DarkroomParams()
        self._darkroom_custom_path: Path | None = None
        self._darkroom_render_job: str | None = None
        self._lan_event_queue: queue.Queue = queue.Queue()
        self._ui_task_queue: queue.Queue = queue.Queue()
        self._preview_cache_lock = threading.Lock()
        self._lan_log_lbl: tk.Label | None = None
        self._active_wheel_canvas: tk.Canvas | None = None
        self._wheel_canvases: set[tk.Canvas] = set()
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
        self._last_focus_sync_ts: float = 0.0
        self._last_live_counts: dict[str, int] = {}
        self.bind("<FocusIn>", self._on_window_focus_in)
        self._search_var.trace_add("write", lambda *_a: self._on_search_changed())
        self._apply_theme_root()
        self._build_menu()
        self._build_layout()
        self._switch_tab("albums")
        self.after(35, self._poll_ui_queue)
        self.after(150, self._poll_lan_events)
        if os.environ.get("ROLLEASE_NO_STARTUP_PROMPT") != "1":
            self.after(350, self._show_startup_sync_prompt)

    def _format_last_sync_time(self) -> str:
        raw = self.store.get_setting("last_lan_sync_ms", "").strip()
        if not raw:
            return "尚未同步"
        try:
            ms = int(raw)
            dt = datetime.datetime.fromtimestamp(ms / 1000.0)
            return dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            return "尚未同步"

    def _show_startup_sync_prompt(self):
        """每次启动默认开启局域网同步服务，直接展示扫码二维码与上次同步时间。"""
        if not self.winfo_exists():
            return
        if not self.lan_server.is_running:
            try:
                self.lan_server.start()
            except Exception:
                pass

        s = self.skin
        dlg = tk.Toplevel(self)
        self._startup_sync_dlg = dlg
        dlg.title("局域网扫码同步 · 已自动启动")
        w_d, h_d = self._px(600), self._px(360)
        self.update_idletasks()
        px = self.winfo_rootx() + max(40, (self.winfo_width() - w_d) // 2)
        py = self.winfo_rooty() + max(40, (self.winfo_height() - h_d) // 2)
        dlg.geometry(f"{w_d}x{h_d}+{px}+{py}")
        dlg.resizable(False, False)
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        outer, card = make_classic_card(dlg, s, padx=18, pady=14)
        outer.pack(fill="both", expand=True, padx=12, pady=12)

        # 先固定底部按钮行，确保 4K 大字号下按钮永不被挤出可视区
        btn_row = tk.Frame(card, bg=s.surface)
        btn_row.pack(side="bottom", fill="x", pady=(10, 0))
        ClassicPillButton(
            btn_row, text="进入同步详情页", height=self._px(28), radius=6, font=self._font(8), parent_bg=s.surface,
            command=lambda: (dlg.destroy(), self._switch_tab("sync")),
        ).pack(side="left")
        ClassicPillButton(
            btn_row, text="进入相册（稍后同步）", variant="blue", height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.surface,
            command=dlg.destroy,
        ).pack(side="right")

        body = tk.Frame(card, bg=s.surface)
        body.pack(side="top", fill="both", expand=True)

        # 左侧：直接展示可扫二维码
        qr_col = tk.Frame(body, bg=s.surface)
        qr_col.pack(side="left", anchor="n", padx=(0, 16))
        qr_sz = self._px(176)
        qr_box = tk.Frame(qr_col, bg="#FFFFFF", padx=6, pady=6, highlightbackground=s.border, highlightthickness=1)
        qr_box.pack()
        if self.lan_server.is_running:
            try:
                import qrcode
                qr_img = qrcode.make(self.lan_server.qr_payload).convert("RGB").resize((qr_sz, qr_sz), Image.Resampling.NEAREST)
                qr_tk = ImageTk.PhotoImage(qr_img)
                dlg._qr_ref = qr_tk
                tk.Label(qr_box, image=qr_tk, bg="#FFFFFF").pack()
            except Exception as exc:
                tk.Label(qr_box, text=f"二维码生成失败\n{exc}", font=self._font(8), bg="#FFFFFF", fg=s.muted, width=18, height=8).pack()
        else:
            tk.Label(qr_box, text="局域网服务未启动", font=self._font(9), bg="#FFFFFF", fg=s.muted, width=18, height=8).pack()

        # 右侧：上次同步时间 + 说明 + 地址/PIN
        info_col = tk.Frame(body, bg=s.surface)
        info_col.pack(side="left", fill="both", expand=True)

        tk.Label(info_col, text="手机扫码同步最新记录", font=self._font(11, "bold"), bg=s.surface, fg="#634B45", anchor="w").pack(fill="x")
        last_txt = self._format_last_sync_time()
        tk.Label(
            info_col, text=f"上次同步：{last_txt}", font=self._font(9, "bold"),
            bg="#EDF4FB", fg="#25648B", padx=8, pady=3, anchor="w",
        ).pack(fill="x", pady=(6, 8))

        tk.Label(
            info_col,
            text="不胶虑采用纯离线本地存储，不会自动云同步。\n打开手机「不胶虑 → 设置 → 局域网扫码同步」直接扫左侧二维码即可自动合并。",
            font=self._font(8), bg=s.surface, fg=s.muted, justify="left", anchor="w", wraplength=self._px(320),
        ).pack(fill="x", pady=(0, 8))

        if self.lan_server.is_running:
            tk.Label(
                info_col,
                text=f"地址：{self.lan_server.url}\nPIN：{self.lan_server.pin}",
                font=("Consolas", self._pt(8), "bold"), bg=s.surface, fg=s.text, justify="left", anchor="w",
            ).pack(fill="x")

    def _on_close(self):
        # 立即隐藏主窗避免体感卡顿；释放地图后台拉图线程与局域网服务（后台异步 stop 绝不阻塞 UI 线程）
        try:
            self.withdraw()
        except Exception:
            pass
        mw = getattr(self, "_active_map_widget", None)
        if mw is not None and hasattr(mw, "running"):
            try:
                mw.running = False
            except Exception:
                pass
        try:
            threading.Thread(target=self.lan_server.stop, daemon=True).start()
        except Exception:
            pass
        try:
            self.store.conn.close()
        except Exception:
            pass
        try:
            self.quit()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    def _apply_ui_scale_tokens(self):
        """小 / 中 / 大三档统一等比缩放系数：字体、行高、图标、边距、栏宽全部按同一比例联动。"""
        presets = {
            "small": 1.00,
            "medium": 1.18,
            "large": 1.36,
        }
        self._dim_scale = presets.get(self.ui_scale, 1.00)
        self._font_delta = int(round((self._dim_scale - 1.0) * 10))

    def _pt(self, base: int) -> int:
        return max(8, int(round(base * self._dim_scale)))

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
        """原生菜单（2026-12-24 合并为 5 项）：文件 / 编辑 / 视图 / 工具 / 帮助。

        旧版有 文件/编辑/视图/文件夹/图片/工具/中英/帮助 8 项，且「导入」「GPS」「旋转」等
        在多个顶级菜单中重复。现在把 文件夹、图片、语言 分别并进 文件/视图/帮助，只留 5 个顶级。
        """
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="导入本地照片文件夹...", command=self._import_local_photo_folder)
        m_file.add_command(label="关联当前卷本地文件夹...", command=self._action_link_current_roll)
        m_file.add_command(label="编辑当前卷信息...", command=self._action_edit_current_roll_meta)
        m_file.add_command(label="在资源管理器中打开当前卷目录", command=self._action_open_current_folder)
        m_file.add_separator()
        m_file.add_command(label="导入手机拍摄信息 (JSON)...", command=self._import_json_file)
        m_file.add_command(label="导出 Sync v4 JSON...", command=self._export_json_file)
        m_file.add_separator()
        m_file.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件", menu=m_file)

        m_edit = tk.Menu(menubar, tearoff=0)
        m_edit.add_command(label="全选当前卷照片 (Ctrl+A)", command=self._select_all_current_photos)
        m_edit.add_command(label="仅选中当前照片", command=self._clear_multi_selection)
        m_edit.add_separator()
        m_edit.add_command(label="星标 / 取消星标 (S)", command=self._shortcut_star_selected)
        m_edit.add_command(label="顺时针旋转 90° (R)", command=lambda: self._shortcut_rotate_selected(90))
        m_edit.add_command(label="逆时针旋转 90°", command=lambda: self._shortcut_rotate_selected(-90))
        m_edit.add_separator()
        m_edit.add_command(label="编辑当前照片参数/笔记...", command=self._action_edit_current_frame_note)
        m_edit.add_command(label="编辑本张 GPS...", command=self._edit_selected_tray_gps)
        m_edit.add_command(label="在地图中查看 GPS", command=self._open_selected_tray_map)
        menubar.add_cascade(label="编辑", menu=m_edit)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="大图平铺（默认）", command=lambda: self._set_view_mode("grid"))
        m_view.add_command(label="分栏预览", command=lambda: self._set_view_mode("split"))
        m_view.add_command(label="单图看图", command=lambda: self._set_view_mode("full"))
        m_view.add_command(label="切换黑底 / 白底看图 (F11)", command=self._toggle_dark_slideshow)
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
        m_view.add_separator()
        m_view.add_command(label="适应窗口 (Ctrl+0)", command=lambda: self._shortcut_zoom_canvas("fit"))
        m_view.add_command(label="100% 原始像素 (Ctrl+1)", command=lambda: self._shortcut_zoom_canvas("100"))
        menubar.add_cascade(label="视图", menu=m_view)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="手动写入当前卷 EXIF + GPS", command=self._action_write_current_exif)
        m_tools.add_command(label="批量设置整卷 / 区间 GPS...", command=self._action_batch_gps_current)
        m_tools.add_separator()
        m_tools.add_command(label="导入 GPX 轨迹...", command=self._action_import_gpx_current)
        m_tools.add_command(label="导入手机 CSV...", command=self._action_import_csv_current)
        m_tools.add_command(label="导出 Lightroom GPX...", command=self._action_export_gpx_current)
        m_tools.add_separator()
        m_tools.add_command(label="导出整卷 35mm 接触印样...", command=self._action_export_contact_sheet_current)
        m_tools.add_command(label="导出精选 / EXIF 参数白边卡...", command=self._action_export_exif_cards_current)
        menubar.add_cascade(label="工具", menu=m_tools)

        m_help = tk.Menu(menubar, tearoff=0)
        m_help.add_command(label="快捷键速查...", command=self._show_shortcuts_help)
        m_help.add_command(label=f"关于 RollEase Desktop ({APP_VERSION})...", command=self._show_about_dialog)
        m_help.add_separator()
        m_lang = tk.Menu(m_help, tearoff=0)
        m_lang.add_command(label="简体中文 (zh-CN)", command=lambda: self._set_ui_lang(LANG_ZH))
        m_lang.add_command(label="English (en-US)", command=lambda: self._set_ui_lang(LANG_EN))
        m_help.add_cascade(label="语言 / Language", menu=m_lang)
        menubar.add_cascade(label="帮助", menu=m_help)

        self.config(menu=menubar)
        self.bind("<Control-a>", lambda _e: self._select_all_current_photos() if not isinstance(self.focus_get(), tk.Entry) else None)

    def _set_ui_lang(self, lang: str):
        if lang not in (LANG_ZH, LANG_EN):
            return
        self.ui_lang = lang
        set_active_lang(lang)
        self.store.set_setting("ui_lang", lang)
        self.title(tr(self.ui_lang, "app_title", ver=APP_VERSION))
        self._build_menu()
        self._rebuild_all()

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
            "F11：单图看图切换黑底 / 白底\n"
            "Esc：退出单图看图返回相册",
        )

    def _build_dialog_chrome(
        self,
        dlg: tk.Toplevel,
        title: str,
        subtitle: str = "",
        icon_name: str | None = None,
    ) -> tuple[tk.Frame, tk.Frame]:
        """统一精美弹窗骨架：柔和外框 + 银白标题抬头条（图标/主标题/副标题）+ 纯白表单主体 + 底部统一操作栏。"""
        dlg.configure(bg="#EAECEF")
        outer = tk.Frame(dlg, bg="#C4CAD4", padx=1, pady=1)
        outer.pack(fill="both", expand=True, padx=self._px(12), pady=self._px(12))
        shell = tk.Frame(outer, bg="#FFFFFF")
        shell.pack(fill="both", expand=True)

        # 顶部银白标题栏
        hdr = tk.Frame(shell, bg="#F5F7FA", padx=self._px(18), pady=self._px(12))
        hdr.pack(side="top", fill="x")
        if icon_name:
            ic = self.assets.get_classic_icon(icon_name, self._px(22))
            if ic:
                lbl_ic = tk.Label(hdr, image=ic, bg="#F5F7FA")
                lbl_ic._ic_ref = ic
                lbl_ic.pack(side="left", padx=(0, self._px(10)))
        txt_col = tk.Frame(hdr, bg="#F5F7FA")
        txt_col.pack(side="left", fill="x", expand=True)
        tk.Label(txt_col, text=title, font=self._font(11, "bold"), bg="#F5F7FA", fg="#26303C", anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(txt_col, text=subtitle, font=self._font(8), bg="#F5F7FA", fg="#687382", anchor="w").pack(fill="x", pady=(2, 0))
        tk.Frame(shell, bg="#DCE1E8", height=1).pack(side="top", fill="x")

        # 底部统一操作栏（先 pack bottom 保证大字号下按钮永不被挤出）
        foot = tk.Frame(shell, bg="#F5F7FA", padx=self._px(18), pady=self._px(10))
        foot.pack(side="bottom", fill="x")
        tk.Frame(shell, bg="#DCE1E8", height=1).pack(side="bottom", fill="x")

        # 中部纯白内容区
        body = tk.Frame(shell, bg="#FFFFFF", padx=self._px(18), pady=self._px(14))
        body.pack(side="top", fill="both", expand=True)
        return body, foot

    def _make_styled_entry(
        self,
        parent: tk.Misc,
        textvariable: tk.StringVar | None = None,
        font: tuple | None = None,
        width: int | None = None,
    ) -> tuple[tk.Frame, tk.Entry]:
        """统一扁平细边框 + 聚焦钢蓝高光输入框（替代原生粗糙凹陷框）。"""
        box = tk.Frame(parent, bg="#FFFFFF", highlightbackground="#C4CBD5", highlightcolor="#3B79B0", highlightthickness=1)
        kw = {"font": font or self._font(10), "bg": "#FFFFFF", "fg": self.skin.text, "relief": "flat", "bd": 0}
        if textvariable is not None:
            kw["textvariable"] = textvariable
        if width is not None:
            kw["width"] = width
        ent = tk.Entry(box, **kw)
        ent.pack(fill="x", expand=True, padx=self._px(8), pady=self._px(5))
        ent.bind("<FocusIn>", lambda _e: box.configure(highlightbackground="#3B79B0", highlightthickness=2))
        ent.bind("<FocusOut>", lambda _e: box.configure(highlightbackground="#C4CBD5", highlightthickness=1))
        return box, ent

    def _center_dialog(
        self,
        dlg: tk.Toplevel,
        min_w: int = 480,
        min_h: int = 280,
        max_w_frac: float = 0.90,
        max_h_frac: float = 0.90,
        resizable: bool = True,
    ):
        """统一弹窗自适应尺寸 + 居中到主窗口中央（自动适配小/中/大字号与高 DPI，杜绝左上角弹出与内容裁切）。"""
        dlg.update_idletasks()
        self.update_idletasks()
        sw = max(800, dlg.winfo_screenwidth())
        sh = max(600, dlg.winfo_screenheight())
        max_w = int(sw * max_w_frac)
        max_h = int(sh * max_h_frac)
        req_w = dlg.winfo_reqwidth() + self._px(28)
        req_h = dlg.winfo_reqheight() + self._px(28)
        w = min(max(self._px(min_w), req_w), max_w)
        h = min(max(self._px(min_h), req_h), max_h)
        parent_w = max(self.winfo_width(), 640)
        parent_h = max(self.winfo_height(), 480)
        px = self.winfo_rootx() + (parent_w - w) // 2
        py = self.winfo_rooty() + (parent_h - h) // 2
        px = max(20, min(px, sw - w - 20))
        py = max(20, min(py, sh - h - 48))
        dlg.geometry(f"{w}x{h}+{px}+{py}")
        dlg.minsize(min(w, self._px(min_w)), min(h, self._px(min_h)))
        dlg.resizable(resizable, resizable)
        dlg.deiconify()
        dlg.lift()
        try:
            dlg.grab_set()
        except Exception:
            pass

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

    def _build_layout(self):
        s = self.skin
        self._ui_refs.clear()

        # 1. 顶部 经典 动作工具栏（自适应高度，随小/中/大等比缩放）
        self.top_bar = tk.Frame(
            self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1,
            padx=self._px(10), pady=self._px(4),
        )
        self.top_bar.pack(side="top", fill="x")
        self._populate_top_bar()

        # 2. 先打包底部固定底栏与纤细钢蓝信息条，最后打包中部 expand 区域
        self.dock = tk.Frame(
            self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1,
            height=self._px(62), padx=self._px(10), pady=self._px(4),
        )
        self.dock.pack(side="bottom", fill="x")
        self.dock.pack_propagate(False)
        dock = self.dock

        bar_h = self._px(21)
        self.slim_blue_cv = tk.Canvas(self, height=bar_h, bg="#497CA7", highlightthickness=0, bd=0)
        self.slim_blue_cv.pack(side="bottom", fill="x")
        self._slim_blue_ref = render_classic_slim_blue_bar(2600, bar_h)
        self.slim_blue_cv.create_image(0, 0, anchor="nw", image=self._slim_blue_ref)
        self.slim_blue_text_id = self.slim_blue_cv.create_text(
            self._px(14), bar_h // 2, anchor="w",
            text=f"RollEase Desktop {APP_VERSION} · 单击缩略图按文件名顺序预览拍摄参数（不自动改写原图 EXIF）",
            font=self._font(8), fill="#FFFFFF",
        )

        # 3. 中部左右双沉孔立体框架 + 经典 标志性三点压纹分隔栏（最后 pack 占满剩余空间）
        mid_shell = tk.Frame(self, bg="#E5E7EB", padx=self._px(4), pady=self._px(4))
        mid_shell.pack(side="top", fill="both", expand=True)

        left_frame_outer, self.left_host = make_classic_sunken_pane(mid_shell, inner_bg=s.sidebar_bg)
        left_frame_outer.configure(width=self._px(228))
        left_frame_outer.pack_propagate(False)
        left_frame_outer.pack(side="left", fill="y")

        ClassicSplitter(mid_shell, left_frame_outer, min_w=self._px(184), max_w=self._px(440)).pack(side="left", fill="y")

        right_frame_outer, self.stage_host = make_classic_sunken_pane(mid_shell, inner_bg=s.bg)
        right_frame_outer.pack(side="left", fill="both", expand=True)

        # 左：白色沉孔「照片托盘 Photo Tray」
        tray_box = tk.Frame(
            dock, bg="#FFFFFF", highlightbackground="#B4BAC4", highlightthickness=1,
            width=self._px(244), height=self._px(48), padx=self._px(6), pady=self._px(2),
        )
        tray_box.pack(side="left")
        tray_box.pack_propagate(False)

        thumb_holder = tk.Frame(tray_box, bg="#F0F2F5", width=self._px(50), height=self._px(38), highlightbackground="#C8CDD6", highlightthickness=1)
        thumb_holder.pack(side="left", padx=(0, self._px(8)))
        thumb_holder.pack_propagate(False)
        self.tray_thumb_lbl = tk.Label(thumb_holder, bg="#F0F2F5", text="—", font=self._font(8), fg="#9AA2AE")
        self.tray_thumb_lbl.pack(fill="both", expand=True)

        self.tray_info_lbl = tk.Label(
            tray_box, text="照片托盘\n单击缩略图预览", font=self._font(8),
            bg="#FFFFFF", fg=s.muted, justify="left", anchor="w",
        )
        self.tray_info_lbl.pack(side="left", fill="both", expand=True)

        # 中：1 个 Classic 经典翠绿主按钮（写入 EXIF+GPS）+ 2 个轻银次级动作（图标同步等比缩放）
        act_dock = tk.Frame(dock, bg=s.chrome_bg)
        act_dock.pack(side="left", padx=(self._px(14), self._px(10)))

        ClassicPillButton(
            act_dock, text="写入 EXIF+GPS", icon=self.assets.get_classic_icon("exif", self._px(16)),
            variant="green", command=self._action_write_current_exif, height=self._px(30), radius=self._px(6),
            font=self._font(9, "bold"), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, self._px(6)))
        ClassicPillButton(
            act_dock, text="设 GPS", icon=self.assets.get_classic_icon("gps", self._px(15)),
            command=self._edit_selected_tray_gps, height=self._px(28), radius=self._px(5),
            font=self._font(8), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=self._px(3))
        ClassicPillButton(
            act_dock, text="导入 GPX", icon=self.assets.get_classic_icon("import_gpx", self._px(15)),
            command=self._action_import_gpx_current, height=self._px(28), radius=self._px(5),
            font=self._font(8), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=self._px(3))

        # 右：经典 冰蓝沉孔竖椭圆缩放滑块 + 右下角 4 格相连工具图标条（全量随小/中/大等比缩放）
        right_dock = tk.Frame(dock, bg=s.chrome_bg)
        right_dock.pack(side="right")

        zoom_ic = render_classic_zoom_icon(self._px(17))
        self._ui_refs.append(zoom_ic)
        tk.Label(right_dock, image=zoom_ic, bg=s.chrome_bg).pack(side="left", padx=(0, 4))
        ClassicZoomSlider(
            right_dock, variable=self._thumb_size_var, min_val=0, max_val=100,
            width=self._px(142), height=self._px(26),
            command=self._on_zoom_changed, on_release=self._on_zoom_released, parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, 10))

        dock_ic_sz = self._px(16)
        ClassicSegmentedBar(
            right_dock,
            items=[
                ("gps_tab", "", self.assets.get_classic_icon("gps", dock_ic_sz), False, lambda: self._switch_tab("gps")),
                ("map_open", "", self.assets.get_classic_icon("export_gpx", dock_ic_sz), False, self._open_selected_tray_map),
                ("stock_tab", "", self.assets.get_classic_icon("film_stock", dock_ic_sz), False, lambda: self._switch_tab("stock")),
                ("cam_tab", "", self.assets.get_classic_icon("camera", dock_ic_sz), False, lambda: self._switch_tab("cameras")),
            ],
            height=self._px(28),
            radius=5,
            parent_bg=s.chrome_bg,
        ).pack(side="left")

        self._build_classic_left_tree()

    def _populate_top_bar(self):
        """合并后的紧凑顶栏：导入▾ | 视图模式(大图/分栏/单图) | 筛选▾ | 搜索。

        2026-12-24：旧顶栏在 1280 宽下塞了 导入照片/扫码同步/视图3段/字号3段/4个筛选/搜索，
        最右的「已关联」会被搜索框挤掉。现在把 4 个筛选收进带数量的「筛选▾」，导入/同步/JSON
        收进「导入▾」，字号三档收进 视图→界面字号大小，只留必要入口。
        """
        s = self.skin
        for w in self.top_bar.winfo_children():
            w.destroy()

        bar_h = self._px(30)
        ic_sz = self._px(17)
        rad = self._px(6)

        def _open_import_menu():
            menu = tk.Menu(self, tearoff=0)
            menu.add_command(label="导入本地照片文件夹...", command=self._import_local_photo_folder)
            menu.add_command(label="关联当前卷本地文件夹...", command=self._action_link_current_roll)
            menu.add_separator()
            menu.add_command(label="导入手机拍摄信息 (JSON)...", command=self._import_json_file)
            menu.add_command(label="导入 GPX 轨迹...", command=self._action_import_gpx_current)
            menu.add_command(label="导入手机 CSV...", command=self._action_import_csv_current)
            menu.add_separator()
            menu.add_command(label="局域网扫码同步（手机绑定）", command=lambda: self._switch_tab("sync"))
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

        ClassicPillButton(
            self.top_bar, text="导入 ▾", icon=self.assets.get_classic_icon("roll_folder", ic_sz),
            variant="silver", command=_open_import_menu, height=bar_h, radius=rad,
            font=self._font(9, "bold"), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(0, self._px(5)), pady=self._px(3))

        tk.Frame(self.top_bar, bg=s.border, width=1, height=self._px(22)).pack(side="left", padx=(0, self._px(6)), pady=self._px(6))

        ClassicSegmentedBar(
            self.top_bar,
            items=[
                ("grid", "大图平铺", None, self.current_tab == "albums" and self.view_mode == "grid", lambda: (self._set_view_mode("grid"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
                ("split", "分栏预览", None, self.current_tab == "albums" and self.view_mode == "split", lambda: (self._set_view_mode("split"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
                ("full", "单图看图", None, self.current_tab == "albums" and self.view_mode == "full", lambda: (self._set_view_mode("full"), self._switch_tab("albums") if self.current_tab != "albums" else None)),
            ],
            height=bar_h,
            radius=rad,
            font=self._font(9),
            parent_bg=s.chrome_bg,
        ).pack(side="left", pady=self._px(3))

        def _clear_all_filters():
            self._filter_only_starred = False
            self._filter_only_gps = False
            self._filter_only_notes = False
            self._filter_only_linked = False
            self._populate_top_bar()
            self._refresh_view()

        def _open_filter_menu():
            menu = tk.Menu(self, tearoff=0)
            for f_label, f_on, f_toggle in (
                ("仅看星标照片", self._filter_only_starred, self._toggle_filter_starred),
                ("仅看含 GPS 坐标", self._filter_only_gps, self._toggle_filter_gps),
                ("仅看含拍摄笔记", self._filter_only_notes, self._toggle_filter_notes),
                ("仅看已关联目录", self._filter_only_linked, self._toggle_filter_linked),
            ):
                menu.add_command(label=(("✓ " if f_on else "    ") + f_label), command=f_toggle)
            menu.add_separator()
            menu.add_command(label="清除全部筛选", command=_clear_all_filters)
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

        active_filters = sum(bool(x) for x in (
            self._filter_only_starred, self._filter_only_gps, self._filter_only_notes, self._filter_only_linked
        ))
        ClassicPillButton(
            self.top_bar, text=(f"筛选 ({active_filters}) ▾" if active_filters else "筛选 ▾"),
            variant=("blue" if active_filters else "silver"), command=_open_filter_menu,
            height=bar_h, radius=rad, font=self._font(9), parent_bg=s.chrome_bg,
        ).pack(side="left", padx=(self._px(6), 0), pady=self._px(3))

        # 右侧最右：蓝框实时搜索框（等比缩放放大镜与内边距）
        search_box = tk.Frame(self.top_bar, bg="#FFFFFF", highlightbackground="#7BA3C7", highlightthickness=1, padx=self._px(6), pady=self._px(3))
        search_box.pack(side="right", padx=(self._px(6), 0), pady=self._px(3))
        lens_ic = render_classic_search_lens(ic_sz)
        self._ui_refs.append(lens_ic)
        tk.Label(search_box, image=lens_ic, bg="#FFFFFF").pack(side="left", padx=(0, self._px(4)))
        ent = tk.Entry(search_box, textvariable=self._search_var, width=13, font=self._font(9), bg="#FFFFFF", fg=s.text, relief="flat")
        ent.pack(side="left")
        ent.bind("<Return>", lambda _e: self._apply_search_filter())
        self._search_entry = ent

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
        """统一获取 load_records 的逐张 EXIF 关联键（remoteId，向下兼容旧 dict 的 id）。"""
        rid = rec.get("remoteId")
        if rid is not None:
            return int(rid)
        rid2 = rec.get("id")
        return int(rid2) if rid2 is not None else None

    def _post_ui(self, fn):
        """线程安全：后台工作线程只向主线程 UI 队列投递回调，绝不跨线程调用 Tk after。"""
        self._ui_task_queue.put(fn)

    def _poll_ui_queue(self):
        """主线程 35ms 轮询消费所有后台工作线程投递的 UI 更新任务。"""
        for _ in range(32):
            try:
                fn = self._ui_task_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        if self.winfo_exists():
            self.after(35, self._poll_ui_queue)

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
                self.store.set_setting("last_lan_sync_ms", str(int(datetime.datetime.now().timestamp() * 1000)))
                sd = getattr(self, "_startup_sync_dlg", None)
                if sd is not None and sd.winfo_exists():
                    try:
                        sd.destroy()
                    except Exception:
                        pass
                    self._startup_sync_dlg = None
                need_refresh = True
        if need_refresh:
            self._refresh_view()
        if self.winfo_exists():
            self.after(150, self._poll_lan_events)

    def _live_roll_photo_count(self, rec: dict) -> int:
        """实时读取已关联本地目录的实际照片数（与右侧相册抬头一致）；未关联目录的纯手机记录回退 shotCount。"""
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        if album_dir is not None and album_dir.exists():
            try:
                return len(list_roll_photos(album_dir))
            except Exception:
                pass
        return int(rec.get("shotCount") or 0)

    def _on_window_focus_in(self, event):
        if event.widget is not self:
            return
        import time
        now = time.monotonic()
        if now - self._last_focus_sync_ts < 2.0:
            return
        self._last_focus_sync_ts = now
        try:
            records = self.store.get_load_records()
            new_counts = {r["syncId"]: self._live_roll_photo_count(r) for r in records}
            if new_counts != self._last_live_counts:
                prev_sel_cnt = self._last_live_counts.get(self.selected_roll_id or "")
                cur_sel_cnt = new_counts.get(self.selected_roll_id or "")
                self._last_live_counts = new_counts
                self._build_classic_left_tree()
                if self.current_tab == "albums" and prev_sel_cnt is not None and cur_sel_cnt != prev_sel_cnt:
                    self._render_classic_album_wall()
        except Exception:
            pass

    def _dispatch_mousewheel(self, event):
        """严格按鼠标指针正下方的实际控件分发滚轮，彻底杜绝右侧操作时左侧工具栏跟着乱滚。"""
        w = self.winfo_containing(event.x_root, event.y_root)
        cur = w
        active_map = getattr(self, "_active_map_widget", None)
        while cur is not None:
            if isinstance(cur, (ZoomPanCanvas, OfflineVectorMapCanvas)):
                if event.widget is not cur:
                    ev_local = type("_WheelEv", (), {
                        "delta": event.delta,
                        "state": event.state,
                        "x": event.x_root - cur.winfo_rootx(),
                        "y": event.y_root - cur.winfo_rooty(),
                    })()
                    cur._on_wheel(ev_local)
                return "break"
            if active_map is not None and cur is active_map:
                # 在线地图由 TkinterMapView 自身处理滚轮缩放，绝不冒泡到左侧目录树
                return
            if isinstance(cur, (ttk.Treeview, tk.Listbox, tk.Text)):
                return
            if cur in self._wheel_canvases and cur.winfo_exists():
                cur.yview_scroll(-1 * (event.delta // 120), "units")
                return "break"
            if cur is self:
                break
            cur = getattr(cur, "master", None)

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
        # 清理已销毁的旧画布引用并登记当前可滚动画布
        self._wheel_canvases = {c for c in self._wheel_canvases if c.winfo_exists()}
        self._wheel_canvases.add(cv)

    def _load_preview_pil(self, path: Path, rot_override: int | None = None, max_side: int = 1200) -> Image.Image:
        """应用 EXIF 方向校正 + 非破坏性旋转缓存（兼容奥林巴斯 ORF / 哈苏 FFF 等主流相机 RAW；缩略图档优先抽取 RAW 内嵌预览提速 100 倍）。"""
        im = None
        if path.suffix.lower() in RAW_EXTS:
            if max_side <= 640:
                try:
                    import io
                    import rawpy
                    with rawpy.imread(str(path)) as rp:
                        th = rp.extract_thumb()
                        if th.format == rawpy.ThumbFormat.JPEG:
                            im = ImageOps.exif_transpose(Image.open(io.BytesIO(th.data))).convert("RGB")
                except Exception:
                    im = None
            if im is None:
                im = load_scan_image(path, max_side=max(1200, int(max_side)))
        else:
            with Image.open(path) as raw:
                im = ImageOps.exif_transpose(raw).copy()
        deg = self.store.get_photo_rotations().get(str(path.resolve()).lower(), 0) if rot_override is None else int(rot_override)
        if deg:
            im = im.rotate(-deg, expand=True)
        return im

    def _get_original_image_dims(self, path: Path) -> tuple[int, int] | None:
        """原图尺寸（不是预览尺寸）：JPEG/PNG/TIFF 读 header；RAW 用 rawpy.sizes；按文件 mtime 缓存。"""
        try:
            key_str = str(path.resolve()).lower()
            mtime_ns = int(path.stat().st_mtime_ns)
            ck = (key_str, mtime_ns)
            cached = self._orig_dims_cache.get(ck)
            if cached is not None:
                return cached
            if path.suffix.lower() in RAW_EXTS:
                import rawpy
                with rawpy.imread(str(path)) as raw:
                    w, h = int(raw.sizes.width), int(raw.sizes.height)
            else:
                with Image.open(path) as im0:
                    w, h = int(im0.width), int(im0.height)
                    if int(im0.getexif().get(274, 1) or 1) in (5, 6, 7, 8):
                        w, h = h, w
            self._orig_dims_cache[ck] = (w, h)
            return (w, h)
        except Exception:
            return None

    def _prefetch_neighbor_previews(self, photos: list[Path], frame_no: int, max_side: int = 640):
        """主线程先读取旋转表，再由后台线程预热相邻 1 张照片的预览缓存（线程安全，零 SQLite 跨线程异常）。"""
        rotations = self.store.get_photo_rotations()
        neighbors: list[tuple[Path, int]] = []
        for idx0 in (frame_no, frame_no - 2):
            if 0 <= idx0 < len(photos):
                np_p = photos[idx0]
                rot = int(rotations.get(str(np_p.resolve()).lower(), 0))
                neighbors.append((np_p, rot))
        if not neighbors:
            return

        def _bg():
            for np_path, rot_deg in neighbors:
                try:
                    if np_path.exists():
                        self._get_base_preview_pil(np_path, rot_override=rot_deg, max_side=max_side)
                except Exception:
                    pass

        threading.Thread(target=_bg, daemon=True).start()

    def _get_base_preview_pil(self, path: Path, rot_override: int | None = None, max_side: int = 640) -> Image.Image:
        """双层线程安全缓存（加锁内存 LRU + 本地磁盘 thumb_cache JPEG）：首次异步/大 TIFF 秒开，拖动缩放零磁盘 I/O。

        2026-12-24：旧实现把所有 base preview 统一 thumbnail 到 640，分栏/全屏看图也吃这个
        历史上限（从 92b649c 起，不是暗房 fast proxy 改的）。现在 max_side 可传：
        - 缩略图仍 640（_get_cached_thumb 默认，不拖慢全场）；
        - 相册分栏/全屏传 VIEWER_PREVIEW_MAX_SIDE=1920，独立 _viewer_pil_cache（上限 12 张），
          独立磁盘 digest（带 |viewer1920 后缀，不会误读旧 640 缓存）。
        """
        max_side = int(max_side)
        key_str = str(path.resolve()).lower()
        mtime_ns = path.stat().st_mtime_ns
        rot = self.store.get_photo_rotations().get(key_str, 0) if rot_override is None else int(rot_override)
        ck = (key_str, mtime_ns, rot, max_side)
        cache = self._viewer_pil_cache if max_side > 640 else self._preview_pil_cache
        cache_cap = 12 if max_side > 640 else 160
        with self._preview_cache_lock:
            cached = cache.get(ck)
            if cached is not None:
                cache.move_to_end(ck)
                return cached

        # 磁盘级持久化缩略图缓存（按路径+mtime+旋转(+看图档位)哈希，免去重启后重复解码几十 MB TIFF/PNG）
        cache_dir = DB_PATH.parent / "thumb_cache"
        view_tag = "" if max_side <= 640 else f"|viewer{max_side}"
        digest = hashlib.sha1(f"{key_str}|{mtime_ns}|{rot}{view_tag}".encode("utf-8")).hexdigest()[:24]
        disk_p = cache_dir / f"{digest}.jpg"
        if disk_p.exists():
            try:
                with Image.open(disk_p) as dim:
                    im = dim.convert("RGB").copy()
                with self._preview_cache_lock:
                    cache[ck] = im
                    while len(cache) > cache_cap:
                        cache.popitem(last=False)
                return im
            except Exception:
                pass

        im = self._load_preview_pil(path, rot_override=rot, max_side=max_side)
        if max(im.width, im.height) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            im.convert("RGB").save(disk_p, "JPEG", quality=(90 if max_side > 640 else 86))
        except Exception:
            pass
        with self._preview_cache_lock:
            cache[ck] = im
            while len(cache) > cache_cap:
                cache.popitem(last=False)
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
            menu.add_command(label="关联拍摄记录 -> 归入胶卷相册", command=lambda r=rec: self._match_phone_roll_dialog(r))
            menu.add_command(label="无拍摄记录 · 直接归档到相册", command=lambda r=rec: self._archive_local_standalone(r, True))
        elif bucket == "unsynced_info":
            menu.add_command(label="匹配本地相册 -> 归入胶卷相册", command=lambda r=rec: self._match_local_album_dialog(r))
        elif bucket == "matched":
            if has_shooting_record(rec):
                menu.add_command(label="手动写入 EXIF + GPS", command=lambda r=rec: self._run_write_exif(r, self.store.get_frame_exif_for_record(r)))
                menu.add_command(label="解除相册与拍摄记录绑定", command=lambda r=rec: self._confirm_unbind_roll(r))
            else:
                menu.add_command(label="关联拍摄记录...", command=lambda r=rec: self._match_phone_roll_dialog(r))
                menu.add_command(label="移回未同步相册", command=lambda r=rec: self._archive_local_standalone(r, False))
        menu.add_command(label="编辑卷信息...", command=lambda r=rec: self._edit_roll_meta_dialog(r))
        menu.add_separator()
        menu.add_command(label="从相册库移除（不删硬盘原图）", command=lambda r=rec: self._confirm_delete_roll(r))
        menu.tk_popup(event.x_root, event.y_root)

    def _archive_local_standalone(self, rec: dict, archived: bool = True):
        self.store.archive_local_album_standalone(rec["syncId"], archived=archived)
        self.selected_roll_id = rec["syncId"]
        self._refresh_view()

    def _confirm_unbind_roll(self, rec: dict):
        if not messagebox.askyesno("解除绑定", f"确定解除「{rec['filmName']}」与本地文件夹的绑定？\n\n记录会退回「未同步记录」，硬盘原图不受任何影响。"):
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
        menu.add_command(label="编辑本张 GPS...", command=lambda: self._edit_single_frame_gps_dialog(rec, frame_no, fmeta))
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

    def _ensure_left_tree_canvas(self):
        s = self.skin
        cv = getattr(self, "_left_cv", None)
        if cv is not None and cv.winfo_exists():
            return cv
        for w in self.left_host.winfo_children():
            w.destroy()
        cv = tk.Canvas(self.left_host, bg=s.sidebar_bg, highlightthickness=0, bd=0, cursor="hand2")
        sb = ClassicScrollbar(self.left_host, command=cv.yview, width=self._px(15), parent_bg=s.sidebar_bg)
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(cv)
        self._left_cv = cv
        self._left_sb = sb
        self._left_tree_items: list[dict] = []
        self._left_hovered_idx: int = -1
        self._left_last_w: int = 0
        self._left_hdr_bg_cache: dict[tuple[int, int, bool], ImageTk.PhotoImage] = {}

        def _hit_idx(y_world: float) -> int:
            for i, it in enumerate(self._left_tree_items):
                if it["y0"] <= y_world < it["y1"]:
                    return i
            return -1

        def _is_item_sel(it: dict) -> bool:
            k = it["kind"]
            if k == "roll":
                return self.current_tab == "albums" and self.selected_roll_id == it["key"]
            if k in ("tab", "quick"):
                return self.current_tab == it["key"]
            return False

        def _paint_item(idx: int, hovered: bool):
            if not (0 <= idx < len(self._left_tree_items)):
                return
            it = self._left_tree_items[idx]
            k = it["kind"]
            if k == "year":
                return
            if k == "header":
                im_bg = self._get_left_hdr_img(it["w"], it["h"], hovered)
                cv.itemconfig(it["bg_id"], image=im_bg)
                return
            is_sel = _is_item_sel(it)
            if is_sel:
                bg, fg, cfg = s.accent, "#FFFFFF", "#E6F0F7"
            elif hovered:
                bg, fg, cfg = s.accent_soft, "#FFFFFF", "#EEF6FA"
            else:
                bg, fg, cfg = s.sidebar_bg, s.text, s.muted
            cv.itemconfig(it["bg_id"], fill=bg)
            cv.itemconfig(it["text_id"], fill=fg)
            if it.get("badge_id") is not None:
                cv.itemconfig(it["badge_id"], fill=cfg)

        self._left_paint_item = _paint_item

        def _on_motion(e):
            y_w = cv.canvasy(e.y)
            idx = _hit_idx(y_w)
            if idx == self._left_hovered_idx:
                return
            prev = self._left_hovered_idx
            self._left_hovered_idx = idx
            if prev >= 0:
                _paint_item(prev, False)
            if idx >= 0:
                _paint_item(idx, True)

        def _on_leave(_e):
            prev = self._left_hovered_idx
            self._left_hovered_idx = -1
            if prev >= 0:
                _paint_item(prev, False)

        def _on_click(e):
            idx = _hit_idx(cv.canvasy(e.y))
            if 0 <= idx < len(self._left_tree_items):
                cb = self._left_tree_items[idx].get("on_click")
                if cb:
                    cb(e)

        def _on_rclick(e):
            idx = _hit_idx(cv.canvasy(e.y))
            if 0 <= idx < len(self._left_tree_items):
                cb = self._left_tree_items[idx].get("on_right_click")
                if cb:
                    cb(e)

        def _on_cfg(e):
            nw = max(120, int(e.width))
            if abs(nw - self._left_last_w) >= 2:
                self._left_last_w = nw
                self._build_classic_left_tree()

        cv.bind("<Motion>", _on_motion)
        cv.bind("<Leave>", _on_leave)
        cv.bind("<Button-1>", _on_click)
        cv.bind("<Button-3>", _on_rclick)
        cv.bind("<Configure>", _on_cfg)
        return cv

    def _get_left_hdr_img(self, w: int, h: int, hovered: bool) -> ImageTk.PhotoImage:
        key = (w, h, hovered)
        cached = self._left_hdr_bg_cache.get(key)
        if cached is not None:
            return cached
        top_c = (247, 249, 251) if hovered else (243, 244, 246)
        bot_c = (234, 238, 243) if hovered else (231, 233, 236)
        im = Image.new("RGB", (max(80, w), max(18, h)), top_c)
        d = ImageDraw.Draw(im)
        for y in range(h):
            t = y / max(1, h - 1)
            col = (
                int(top_c[0] + (bot_c[0] - top_c[0]) * t),
                int(top_c[1] + (bot_c[1] - top_c[1]) * t),
                int(top_c[2] + (bot_c[2] - top_c[2]) * t),
            )
            d.line([(0, y), (w, y)], fill=col)
        d.line([(0, 0), (w, 0)], fill=(208, 211, 217))
        d.line([(0, 1), (w, 1)], fill=(252, 252, 253))
        d.line([(0, h - 1), (w, h - 1)], fill=(196, 200, 207))
        tk_im = ImageTk.PhotoImage(im)
        if len(self._left_hdr_bg_cache) > 24:
            self._left_hdr_bg_cache.clear()
        self._left_hdr_bg_cache[key] = tk_im
        return tk_im

    def _build_classic_left_tree(self):
        s = self.skin
        cv = self._ensure_left_tree_canvas()
        prev_yview = cv.yview()[0] if self._left_tree_items else 0.0
        w = max(160, cv.winfo_width() if cv.winfo_width() > 60 else self._px(200))
        self._left_last_w = w

        cv.delete("all")
        self._left_row_registry.clear()
        self._left_tree_items = []
        self._left_hovered_idx = -1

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

        y_cur = [0]
        hdr_h = self._px(27)
        row_h = self._px(26)
        yr_h = self._px(22)
        ic_sz = self._px(16)
        f_hdr = self._font(9, "bold")
        f_row = self._font(9)
        f_cnt = self._font(8)
        f_yr = ("Segoe UI", self._pt(8))

        def _toggle_sec(sec_key: str):
            if sec_key in self._collapsed_sections:
                self._collapsed_sections.remove(sec_key)
            else:
                self._collapsed_sections.add(sec_key)
            self._build_classic_left_tree()

        def _add_section_header(sec_key: str, title: str) -> bool:
            is_col = sec_key in self._collapsed_sections
            y0 = y_cur[0]
            y1 = y0 + hdr_h
            bg_im = self._get_left_hdr_img(w, hdr_h, False)
            bg_id = cv.create_image(0, y0, anchor="nw", image=bg_im)
            r_dot = self._px(6)
            cx = self._px(14)
            cy = y0 + hdr_h // 2
            tri_a = self._px(3)
            tri_b = self._px(2)
            cv.create_oval(cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot, fill="#F7F8FA", outline="#B5BAC3", width=1)
            if is_col:
                cv.create_polygon(cx - tri_b, cy - tri_a, cx + tri_a, cy, cx - tri_b, cy + tri_a, fill="#458B3B", outline="")
            else:
                cv.create_polygon(cx - tri_a, cy - tri_b, cx + tri_a, cy - tri_b, cx, cy + tri_a, fill="#458B3B", outline="")
            cv.create_text(cx + r_dot + self._px(7), cy, anchor="w", text=title, font=f_hdr, fill="#3A4048")
            self._left_tree_items.append({
                "kind": "header", "key": sec_key, "y0": y0, "y1": y1, "w": w, "h": hdr_h,
                "bg_id": bg_id, "on_click": lambda _e, k=sec_key: _toggle_sec(k),
            })
            y_cur[0] = y1
            return is_col

        def _add_sidebar_row(
            kind: str,
            key: str,
            label_text: str,
            icon_name: str,
            badge_text: str = "",
            on_click=None,
            on_right_click=None,
            custom_icon: ImageTk.PhotoImage | None = None,
        ):
            y0 = y_cur[0]
            y1 = y0 + row_h
            cy = y0 + row_h // 2
            is_sel = (self.current_tab == "albums" and self.selected_roll_id == key) if kind == "roll" else (self.current_tab == key)
            bg = s.accent if is_sel else s.sidebar_bg
            fg = "#FFFFFF" if is_sel else s.text
            cfg = "#E6F0F7" if is_sel else s.muted

            bg_id = cv.create_rectangle(0, y0, w, y1, fill=bg, outline="")
            ic = custom_icon or self.assets.get_classic_icon(icon_name, ic_sz)
            pad_l = self._px(12)
            x_txt = pad_l
            if ic:
                self._ui_refs.append(ic)
                cv.create_image(pad_l, cy, anchor="w", image=ic)
                x_txt = pad_l + ic_sz + self._px(7)
            badge_id = None
            if badge_text:
                badge_id = cv.create_text(w - self._px(10), cy, anchor="e", text=badge_text, font=f_cnt, fill=cfg)
            text_id = cv.create_text(x_txt, cy, anchor="w", text=label_text, font=f_row, fill=fg)
            item_dict = {
                "kind": kind, "key": key, "y0": y0, "y1": y1,
                "bg_id": bg_id, "text_id": text_id, "badge_id": badge_id,
                "on_click": on_click, "on_right_click": on_right_click,
            }
            self._left_tree_items.append(item_dict)
            self._left_row_registry.append((kind, key, bg_id, text_id, badge_id, None))
            y_cur[0] = y1

        def _render_roll_rows(items: list[tuple[dict, int]], icon_name: str, group_by_year: bool = False):
            last_year = None
            max_chars = max(10, int((w - self._px(108)) / max(8, self._px(10))))
            for r, _g_cnt in items:
                if group_by_year:
                    yr = fmt_year(r.get("loadedDateMillis"))
                    if yr != last_year:
                        last_year = yr
                        y0 = y_cur[0]
                        y1 = y0 + yr_h
                        cy = y0 + yr_h // 2
                        cv.create_text(self._px(10), cy, anchor="w", text=yr, font=f_yr, fill="#858C96")
                        cv.create_line(self._px(46), cy, w - self._px(10), cy, fill="#D4D7DD")
                        self._left_tree_items.append({"kind": "year", "key": yr, "y0": y0, "y1": y1})
                        y_cur[0] = y1
                disp_name = r["filmName"] if len(r["filmName"]) <= max_chars else (r["filmName"][:max_chars - 1] + "…")

                def _pick(_e=None, sid=r["syncId"]):
                    self.selected_roll_id = sid
                    self.selected_frame_no = None
                    self.selected_photo_path = None
                    self._full_zoom = 0.0
                    self._switch_tab("albums")

                is_standalone = (classify_roll_bucket(r) == "matched") and (not has_shooting_record(r))
                row_ic = "exif" if is_standalone else icon_name
                film_ic = self.assets.get_film_icon(r.get("filmName"), ic_sz)
                live_cnt = self._live_roll_photo_count(r)
                self._last_live_counts[r["syncId"]] = live_cnt
                row_badge = f"[纯本地] ({live_cnt})" if is_standalone else f"({live_cnt})"
                _add_sidebar_row(
                    "roll",
                    r["syncId"],
                    disp_name,
                    row_ic,
                    badge_text=row_badge,
                    on_click=_pick,
                    on_right_click=lambda e, rec_item=r: self._show_roll_context_menu(e, rec_item),
                    custom_icon=film_ic,
                )

        # 左侧顶部：「快捷访问」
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

        # 左侧相片文件夹分类（胶卷相册 / 未同步相册 / 未同步记录）
        for sec_key, sec_title, sec_items, sec_ic, by_year in [
            ("matched", f"胶卷相册 ({len(matched_list)})", matched_list, "roll_folder", True),
            ("unsynced_album", f"未同步相册 ({len(unsynced_albums)})", unsynced_albums, "roll_folder", False),
            ("unsynced_info", f"未同步记录 ({len(unsynced_infos)})", unsynced_infos, "sync", False),
        ]:
            if not _add_section_header(sec_key, sec_title):
                _render_roll_rows(sec_items, sec_ic, group_by_year=by_year)

        # 左侧下方：暗房工具与同步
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

        cv.configure(scrollregion=(0, 0, w, max(y_cur[0] + 8, cv.winfo_height())))
        if prev_yview > 0.0:
            cv.yview_moveto(prev_yview)

    def _update_left_selection_styles(self):
        """单画布就地刷新左侧导航栏选中高亮，零子控件重建、零闪白。"""
        cv = getattr(self, "_left_cv", None)
        if cv is None or not cv.winfo_exists():
            return
        paint = getattr(self, "_left_paint_item", None)
        if paint is None:
            return
        for idx in range(len(self._left_tree_items)):
            paint(idx, idx == self._left_hovered_idx)

    def _refresh_view(self):
        self._build_classic_left_tree()
        self._switch_tab(self.current_tab)

    def _switch_tab(self, tab_id: str):
        prev_tab = self.current_tab
        self.current_tab = tab_id
        # 仅在顶栏高亮态确实变化时才重建顶栏（同在相册页切换胶卷不再销毁闪烁顶栏！）
        if hasattr(self, "top_bar") and prev_tab != tab_id:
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

    def _update_blue_bar_and_tray(self, rec: dict | None, frame_no: int | None, path: Path | None, fmeta: dict | None, notes: list[str]):
        s = self.skin
        res_txt = ""
        if path and path.exists():
            try:
                # 只读文件头获取分辨率 + 复用 640px 缓存生成托盘缩略图，避免单次点击对大 TIFF 重复整图解码（P2-H）
                with Image.open(path) as raw_hdr:
                    res_txt = f"{raw_hdr.width}×{raw_hdr.height}"
                self._tray_thumb_ref = self._get_cached_thumb(path, self._px(50), self._px(38), fast=False)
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
            name_txt = path.name if path else f"第 #{frame_no:02d} 张"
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
                font=self._font(10),
                bg=s.bg,
                fg=s.muted,
                justify="center",
            ).pack(pady=(0, self._px(16)))
            btn_bar = tk.Frame(empty, bg=s.bg)
            btn_bar.pack()
            ClassicPillButton(
                btn_bar, text="导入本地照片文件夹", icon=self.assets.get_classic_icon("roll_folder", self._px(20)),
                variant="blue", height=self._px(38), radius=self._px(9), font=self._font(10, "bold"), parent_bg=s.bg,
                command=self._import_local_photo_folder,
            ).pack(side="left", padx=self._px(6))
            ClassicPillButton(
                btn_bar, text="局域网扫码导入手机信息", icon=self.assets.get_classic_icon("sync", self._px(20)),
                variant="silver", height=self._px(38), radius=self._px(9), font=self._font(10), parent_bg=s.bg,
                command=lambda: self._switch_tab("sync"),
            ).pack(side="left", padx=self._px(6))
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

        hdr = tk.Frame(self.stage_host, bg=s.bg, padx=self._px(22), pady=self._px(10))
        hdr.pack(fill="x")

        # 第 1 行（grid）：左为 Georgia 标题，右为主操作按钮（绿按钮），永不与次级链接抢宽度
        top_row = tk.Frame(hdr, bg=s.bg)
        top_row.pack(fill="x")
        top_row.columnconfigure(0, weight=1)

        # 官方 经典 constants.ui: alayout_titleFont=Georgia, alayout_titleSize=20, alayout_titleColor=#634B45
        title_box = tk.Frame(top_row, bg=s.bg)
        title_box.grid(row=0, column=0, sticky="ew", padx=(0, self._px(10)))
        hdr_film_ic = self.assets.get_film_icon(rec.get("filmName"), self._px(36))
        if hdr_film_ic is not None:
            self._ui_refs.append(hdr_film_ic)
            tk.Label(title_box, image=hdr_film_ic, bg=s.bg).pack(side="left", padx=(0, self._px(10)))
        tk.Label(title_box, text=rec["filmName"], font=self._font(20, family="Georgia"), bg=s.bg, fg="#634B45", anchor="w").pack(side="left")

        bucket = classify_roll_bucket(rec)
        if bucket == "matched":
            if has_shooting_record(rec):
                tk.Label(
                    title_box, text="✓ 含拍摄记录", font=self._font(8, "bold"),
                    bg="#E6F4EA", fg="#1B6E41", padx=self._px(8), pady=self._px(2),
                    highlightbackground="#B7DEC4", highlightthickness=1,
                ).pack(side="left", padx=(self._px(10), 0), pady=(self._px(4), 0))
            else:
                tk.Label(
                    title_box, text="📁 纯本地相册", font=self._font(8, "bold"),
                    bg="#F1F3F6", fg="#5C6672", padx=self._px(8), pady=self._px(2),
                    highlightbackground="#CFD6DF", highlightthickness=1,
                ).pack(side="left", padx=(self._px(10), 0), pady=(self._px(4), 0))
                bind_lnk = tk.Label(title_box, text="关联拍摄记录", font=self._font(8), bg=s.bg, fg="#25648B", cursor="hand2")
                bind_lnk.pack(side="left", padx=(self._px(8), 0), pady=(self._px(4), 0))
                bind_lnk.bind("<Button-1>", lambda _e, r=rec: self._match_phone_roll_dialog(r))

        if bucket == "unsynced_album":
            act_unsync = tk.Frame(top_row, bg=s.bg)
            act_unsync.grid(row=0, column=1, sticky="e")
            ClassicPillButton(
                act_unsync, text="无拍摄记录 · 直接归档", icon=self.assets.get_classic_icon("roll_folder", self._px(15)),
                variant="silver", command=lambda r=rec: self._archive_local_standalone(r, True),
                height=self._px(28), radius=6, font=self._font(9), parent_bg=s.bg,
            ).pack(side="left", padx=(0, 6))
            ClassicPillButton(
                act_unsync, text="关联拍摄记录 → 归入相册", icon=self.assets.get_classic_icon("sync", self._px(15)),
                variant="blue", command=lambda r=rec: self._match_phone_roll_dialog(r),
                height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg,
            ).pack(side="left")
        elif bucket == "unsynced_info":
            ClassicPillButton(top_row, text="匹配本地相册 → 归入胶卷相册", icon=self.assets.get_classic_icon("roll_folder", self._px(15)), variant="blue", command=lambda: self._match_local_album_dialog(rec), height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg).grid(row=0, column=1, sticky="e")

        # 第 2 行（grid）：左为拍摄日期/相机/张数/GPS 副标题，右为 4 个紧凑操作链接，任何窗口宽度零裁切
        sub_row = tk.Frame(hdr, bg=s.bg)
        sub_row.pack(fill="x", pady=(3, 0))
        sub_row.columnconfigure(0, weight=1)
        cam_disp = str(rec.get("camera") or "").strip()
        if cam_disp == "待匹配相机":
            cam_disp = ""
        sub_bits = [
            fmt_date(rec.get("loadedDateMillis")),
            *([cam_disp] if cam_disp else []),
            f"{len(photos) if photos else rec.get('shotCount', 0)} 张",
            f"GPS {gps_count} 张",
        ]
        sub_txt = "  ·  ".join(sub_bits)
        sub_left = tk.Frame(sub_row, bg=s.bg)
        sub_left.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        cam_logo_k = self.assets.resolve_cam_logo_key(current_camera_name(cam_disp), cameras=self.store.get_cameras()) if cam_disp else None
        cam_logo_im = self.assets.get_cam_logo(cam_logo_k, self._px(16)) if cam_logo_k else None
        if cam_logo_im is not None:
            self._ui_refs.append(cam_logo_im)
            tk.Label(sub_left, image=cam_logo_im, bg=s.bg).pack(side="left", padx=(0, self._px(8)))
        tk.Label(sub_left, text=sub_txt, font=self._font(9), bg=s.bg, fg=s.muted, anchor="w").pack(side="left", fill="x", expand=True)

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
                for l_txt, l_fg, l_fn in [
                    (tr(self.ui_lang, "link_align_sheet", "底片页对齐"), "#25648B", lambda r=rec, d=album_dir, ps=photos: self._contact_sheet_align_dialog(r, d, ps)),
                    (tr(self.ui_lang, "link_contact_sheet", "导出印样"), "#25648B", lambda r=rec, ps=photos: self._export_contact_sheet_dialog(r, ps)),
                    (tr(self.ui_lang, "link_export_starred", "白边卡/精选"), "#25648B", lambda r=rec, ps=photos: self._export_exif_cards_dialog(r, ps)),
                    ("单张笔记", "#25648B", lambda r=rec: self._edit_frame_note_dialog(r, self.selected_frame_no or 1)),
                ]:
                    lnk_x = tk.Label(link_box, text=l_txt, font=self._font(9), bg=s.bg, fg=l_fg, cursor="hand2")
                    lnk_x.pack(side="left", padx=5)
                    lnk_x.bind("<Button-1>", lambda _e, fn=l_fn: fn())
            lnk_dir = tk.Label(link_box, text=tr(self.ui_lang, "link_open_dir", "打开目录"), font=self._font(9), bg=s.bg, fg="#25648B", cursor="hand2")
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
                text="这一卷还没有关联本地冲扫成片文件夹\n\n点击上方「匹配本地相册 → 归入胶卷相册」即可按文件名顺序自动匹配逐张快门、镜头、笔记与 GPS。",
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
        vsb = ClassicScrollbar(parent, command=scroll_cv.yview, width=self._px(15), parent_bg=s.bg)
        grid_host = tk.Frame(scroll_cv, bg=s.bg, padx=self._px(14), pady=self._px(10))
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
            usable = max(180, canvas_w - self._px(28))
            gutter = self._px(20)  # 卡片外框+内白边+左右间距

            if is_split:
                # 分栏模式：拉到最大时单张铺满整个分栏宽度，竖排成胶片条！
                max_w = max(180, usable - gutter)
                min_w = self._px(88)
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
            min_w = self._px(96)
            raw_w = int(min_w + t * max(80, max_w - min_w))
            cols = max(1, usable // (raw_w + gutter))
            # 当照片数不少于列数时，把每张图微调撑满整行宽度，绝不留 1/3 尴尬右侧空白
            if len(card_entries) >= cols:
                tw = max(min_w, min(max_w, usable // cols - gutter))
            else:
                tw = max(min_w, min(max_w, raw_w))
            th = int(tw * 0.78)
            return cols, tw, th

        grid_decode_gen = [0]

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
            grid_decode_gen[0] += 1
            my_gen = grid_decode_gen[0]

            rotations = self.store.get_photo_rotations()
            pending_decode: list[tuple[int, Path, tk.Label, int]] = []
            for pos, (fno_i, p, outer, inner_matte, img_lbl) in enumerate(card_entries):
                inner_matte.config(width=tw, height=th)
                outer.grid(row=pos // cols, column=pos % cols, padx=6, pady=9, sticky="n")
                # 若已在内存 LRU 缓存中则零延迟同步贴图；冷导入的新 RAW/大 TIFF 放到后台线程异步解码，绝不阻塞主界面！
                try:
                    k_str = str(p.resolve()).lower()
                    mt = p.stat().st_mtime_ns
                    rot = int(rotations.get(k_str, 0))
                    with self._preview_cache_lock:
                        in_mem = (k_str, mt, rot, 640) in self._preview_pil_cache
                except Exception:
                    in_mem = False
                    rot = 0
                if in_mem:
                    try:
                        tk_im = self._get_cached_thumb(p, tw, th, fast=fast)
                        card_img_refs[fno_i] = tk_im
                        img_lbl.config(image=tk_im, text="")
                    except Exception:
                        img_lbl.config(image="", text="无法预览", bg="#F4F5F7", fg="#8A929E")
                else:
                    if fno_i not in card_img_refs:
                        img_lbl.config(image="", text="…", bg="#F4F5F7", fg="#9AA2AE")
                    pending_decode.append((fno_i, p, img_lbl, rot))
            self._thumb_refs = list(card_img_refs.values())
            scroll_cv.configure(scrollregion=scroll_cv.bbox("all"))

            if pending_decode:
                def _bg_decode_batch(items=pending_decode, gen=my_gen, bw=tw, bh=th, is_fast=fast):
                    resamp = Image.Resampling.BILINEAR if is_fast else Image.Resampling.LANCZOS
                    for fno_b, pb, lbl_b, rot_b in items:
                        if grid_decode_gen[0] != gen:
                            return
                        try:
                            base = self._get_base_preview_pil(pb, rot_override=rot_b, max_side=640)
                            im_b = base.copy()
                            im_b.thumbnail((bw, bh), resamp)
                            def _apply_one(f=fno_b, im_ready=im_b, l=lbl_b, g=gen):
                                if grid_decode_gen[0] != g or not l.winfo_exists():
                                    return
                                tk_b = ImageTk.PhotoImage(im_ready)
                                card_img_refs[f] = tk_b
                                self._thumb_refs = list(card_img_refs.values())
                                l.config(image=tk_b, text="", bg="#FFFFFF")
                            self._post_ui(_apply_one)
                        except Exception:
                            def _fail_one(l=lbl_b, g=gen):
                                if grid_decode_gen[0] != g or not l.winfo_exists():
                                    return
                                l.config(image="", text="无法预览", bg="#F4F5F7", fg="#8A929E")
                            self._post_ui(_fail_one)

                threading.Thread(target=_bg_decode_batch, daemon=True).start()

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
            if e.width < 120 or int(e.width) == int(cur_canvas_w[0]):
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

        title_lbl = tk.Label(bar, text="", font=self._font(9, "bold"), bg=s.chrome_bg, fg=s.text, anchor="w")
        title_lbl.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        btn_box = tk.Frame(bar, bg=s.chrome_bg)
        btn_box.grid(row=0, column=1, sticky="e")

        btn_h_sp = self._px(26)
        btn_f_sp = self._font(8)
        star_sz_sp = self._px(15)
        star_ic_off = render_glossy_star_icon(star_sz_sp, starred=False)
        star_ic_on = render_glossy_star_icon(star_sz_sp, starred=True)
        self._ui_refs.extend([star_ic_off, star_ic_on])
        star_lbl = ClassicPillButton(
            btn_box, text="", icon=star_ic_off, height=btn_h_sp, width=self._px(30), radius=5,
            font=btn_f_sp, parent_bg=s.chrome_bg, command=self._shortcut_star_selected,
        )
        star_lbl._star_icons = (star_ic_off, star_ic_on)
        star_lbl.pack(side="left", padx=2)
        ClassicPillButton(btn_box, text="↺", height=btn_h_sp, radius=5, width=self._px(28), font=btn_f_sp, parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(-90)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="↻", height=btn_h_sp, radius=5, width=self._px(28), font=btn_f_sp, parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(90)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="‹", height=btn_h_sp, radius=5, width=self._px(26), font=btn_f_sp, parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(-1)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="›", height=btn_h_sp, radius=5, width=self._px(26), font=btn_f_sp, parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(1)).pack(side="left", padx=1)
        ClassicPillButton(btn_box, text="单图", variant="blue", height=btn_h_sp, radius=5, font=self._font(8, "bold"), parent_bg=s.chrome_bg, command=lambda: self._set_view_mode("full")).pack(side="left", padx=(3, 0))

        # 2. 先打包底部信息区（side="bottom"），再打包中间画布（expand=True），保证任何高度下按钮与参数永不被纵向裁切（P0-B）！
        info = tk.Frame(host, bg=s.surface, padx=12, pady=8)
        info.pack(side="bottom", fill="x")
        specs_lbl = tk.Label(info, text="", font=self._font(9, "bold"), bg=s.surface, fg=s.text, anchor="w", justify="left")
        specs_lbl.pack(fill="x")
        gps_note_lbl = tk.Label(info, text="", font=self._font(8), bg=s.surface, fg=s.muted, anchor="w", justify="left")
        gps_note_lbl.pack(fill="x", pady=(3, 5))

        last_info_wl = [0]
        def _on_info_resize(e):
            wl = max(180, e.width - 26)
            if abs(wl - last_info_wl[0]) < 6:
                return
            last_info_wl[0] = wl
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
            act_left, text="设GPS", icon=self.assets.get_classic_icon("gps", self._px(14)), height=self._px(26), radius=5, font=self._font(8), parent_bg=s.surface,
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
            on_bare_wheel=lambda d: self._step_selected_photo(d),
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
        ui["star_lbl"].set_icon(ui["star_lbl"]._star_icons[1 if is_star else 0])

        res_str = ""
        try:
            im = self._get_base_preview_pil(path, max_side=VIEWER_PREVIEW_MAX_SIDE)
            dims = self._get_original_image_dims(path)
            res_str = f"{dims[0]}×{dims[1]}" if dims else f"{im.width}×{im.height}"
            ui["zoom_cv"].set_image(im, reset_view=True)
            self._prefetch_neighbor_previews(photos, frame_no, max_side=VIEWER_PREVIEW_MAX_SIDE)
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

        btn_h_fv = self._px(26)
        btn_f_fv = self._font(8)
        ClassicPillButton(top, text="← 返回", height=btn_h_fv, radius=5, font=self._font(8, "bold"), parent_bg=bg_bar, command=self._exit_fullscreen_mode).grid(row=0, column=0, sticky="w", padx=(0, 8))
        title_lbl = tk.Label(top, text="", font=self._font(9, "bold"), bg=bg_bar, fg=fg_main, anchor="w")
        title_lbl.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        btn_grp = tk.Frame(top, bg=bg_bar)
        btn_grp.grid(row=0, column=2, sticky="e")

        zoom_lbl = tk.Label(btn_grp, text="适应", font=("Consolas", self._pt(8), "bold"), bg=bg_bar, fg="#74B4EE" if is_dark else "#25648B", width=9, anchor="e", padx=2)
        zoom_lbl.pack(side="left", padx=(0, 2))
        ClassicPillButton(btn_grp, text="适应", height=btn_h_fv, radius=5, font=btn_f_fv, parent_bg=bg_bar, command=lambda: zoom_cv.set_fit()).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="100%", height=btn_h_fv, radius=5, font=btn_f_fv, parent_bg=bg_bar, command=lambda: zoom_cv.set_zoom(1.0, fast=False)).pack(side="left", padx=1)
        star_sz_fv = self._px(15)
        fv_star_off = render_glossy_star_icon(star_sz_fv, starred=False)
        fv_star_on = render_glossy_star_icon(star_sz_fv, starred=True)
        self._ui_refs.extend([fv_star_off, fv_star_on])
        star_lbl = ClassicPillButton(
            btn_grp, text="", icon=fv_star_off, height=btn_h_fv, width=self._px(30), radius=5,
            font=btn_f_fv, parent_bg=bg_bar, command=self._shortcut_star_selected,
        )
        star_lbl._star_icons = (fv_star_off, fv_star_on)
        star_lbl.pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="↺", height=btn_h_fv, radius=5, width=self._px(28), font=btn_f_fv, parent_bg=bg_bar, command=lambda: self._shortcut_rotate_selected(-90)).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="↻", height=btn_h_fv, radius=5, width=self._px(28), font=btn_f_fv, parent_bg=bg_bar, command=lambda: self._shortcut_rotate_selected(90)).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text="参数", height=btn_h_fv, radius=5, font=btn_f_fv, parent_bg=bg_bar, command=self._toggle_full_side_panel).pack(side="left", padx=1)
        ClassicPillButton(btn_grp, text=("白底(F11)" if is_dark else "黑底(F11)"), active=is_dark, height=btn_h_fv, radius=5, font=btn_f_fv, parent_bg=bg_bar, command=self._toggle_dark_slideshow).pack(side="left", padx=1)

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
            bare_wheel_zoom=False,
            on_bare_wheel=lambda d: self._step_selected_photo(d),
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

        # 先打包底部固定操作区，确保「编辑本张 GPS」「在地图中查看」在任何字号和窗口高度下永不溢出裁切！
        side_footer = tk.Frame(side, bg=side_bg)
        side_footer.pack(side="bottom", fill="x")
        tk.Frame(side_footer, bg=side_bd, height=1).pack(fill="x", pady=(4, 6))
        ClassicPillButton(
            side_footer, text="编辑本张 GPS", icon=self.assets.get_classic_icon("gps", 15), height=self._px(27), radius=6, font=self._font(9), parent_bg=side_bg,
            command=lambda: self._edit_single_frame_gps_dialog(state["rec"], state["frame_no"], state["fmeta"]),
        ).pack(fill="x", pady=2)
        side_map_slot = tk.Frame(side_footer, bg=side_bg)
        side_map_slot.pack(fill="x")
        side_map_btn = ClassicPillButton(
            side_map_slot, text="在地图中查看", variant="blue", height=self._px(27), radius=6, font=self._font(9), parent_bg=side_bg,
            command=lambda: self._open_gps_in_map(float(state["fmeta"]["latitude"]), float(state["fmeta"]["longitude"])) if (state["fmeta"] and state["fmeta"].get("latitude") is not None) else None,
        )
        tk.Label(side_footer, text="PS 快捷键：Alt/Ctrl+滚轮缩放 · Ctrl+0 适应 · Ctrl+1 100%", font=self._font(8), bg=side_bg, fg=side_muted, justify="left").pack(anchor="w", pady=(6, 0))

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
        ui["star_lbl"].set_icon(ui["star_lbl"]._star_icons[1 if is_star else 0])

        res_str = ""
        try:
            im = self._get_base_preview_pil(path, max_side=VIEWER_PREVIEW_MAX_SIDE)
            dims = self._get_original_image_dims(path)
            res_str = f"{dims[0]} × {dims[1]}" if dims else f"{im.width} × {im.height}"
            ui["zoom_cv"].set_image(im, reset_view=reset_zoom)
            self._prefetch_neighbor_previews(photos, frame_no, max_side=VIEWER_PREVIEW_MAX_SIDE)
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


if __name__ == "__main__":
    app = RollEaseDesktopApp()
    app.mainloop()
    # 防止 tkintermapview 等第三方非 daemon 后台网络线程在关窗后拖住 pythonw.exe 进程残留
    os._exit(0)
