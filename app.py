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

import numpy as np
from PIL import Image, ImageDraw, ImageOps, ImageTk

from glass_theme import (
    CLASSIC_SKIN,
    ClassicCheckToggle,
    ClassicFilterBar,
    ClassicHScrollbar,
    ClassicParamSlider,
    ClassicPillButton,
    ClassicProgressBar,
    ClassicScrollbar,
    ClassicSectionHeader,
    ClassicSegmentedBar,
    ClassicSplitter,
    ClassicZoomSlider,
    ZoomPanCanvas,
    apply_windows_glass,
    enable_windows_dpi_awareness,
    get_eyedropper_cursor_spec,
    make_classic_card,
    make_classic_sunken_pane,
    make_eyedropper_icon,
    render_classic_search_lens,
    render_classic_slim_blue_bar,
    render_classic_zoom_icon,
    render_glossy_star_icon,
)
from contact_sheet_matcher import (
    ORDER_FILE_NAME,
    SheetMatchItem,
    clear_album_frame_order,
    export_ordered_copies,
    match_photos_to_sheet,
    render_contact_sheet_grid_overlay,
    save_album_frame_order,
    slice_contact_sheet,
)
from export_sheets import export_contact_sheet_poster, export_exif_border_card, render_contact_sheet_image
from offline_map import OfflineVectorMapCanvas
from webview_map import WebViewMapWidget, is_webview2_available
from i18n import LANG_EN, LANG_ZH, detect_default_language, install_tk_i18n_hooks, set_active_lang, tr, tx
from film_darkroom import (
    DARKROOM_PRESETS,
    DarkroomParams,
    RAW_EXTS,
    auto_estimate_channel_exposure,
    batch_develop_photos,
    compute_rgb_histogram,
    detect_inner_frame_box,
    detect_scan_film_mode_from_path,
    develop_image,
    load_custom_presets,
    load_scan_image,
    make_fast_proxy_image,
    sample_film_base_from_point,
    save_custom_preset,
)
from lan_sync import LanSyncServer
from sync_store import (
    APP_VERSION,
    DB_PATH,
    DesktopStore,
    FILM_ICON_DIR,
    RESOURCE_DIR,
    classify_roll_bucket,
    export_roll_gpx,
    extract_frame_shooting_specs,
    has_shooting_record,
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

CLASSIC_ICON_DIR = (
    (RESOURCE_DIR / "assets" / "classic")
    if (RESOURCE_DIR / "assets" / "classic").exists()
    else (Path(__file__).resolve().parent / "assets" / "classic")
)
# 2026-12-24：相册分栏/全屏看图的预览边长。旧的历史行为是 _get_base_preview_pil 统一缩到 640，
# 看大图偏糊；这里单独给看图档位 1920，缩略图仍用 640 基图。暗房滑条 fast proxy(480) 与此无关。
VIEWER_PREVIEW_MAX_SIDE = 1920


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
    """加载经典光泽拟物桌面图标 + 173 款自制矢量胶卷封面 + 36 款相机品牌 LOGO。"""

    _CAM_BRAND_RULES: list[tuple[str, tuple[str, ...]]] = [
        ("hasselblad", ("hasselblad", "哈苏", "500c", "500cm", "503cw", "907x", "xpan")),
        ("voigtlander", ("voigtländer", "voigtlander", "福伦达", "bessa")),
        ("lomography", ("lomography", "lomo", "lc-a", "diana")),
        ("polaroid", ("polaroid", "宝丽来", "sx-70")),
        ("fujifilm", ("fujifilm", "fuji", "富士", "gw690", "ga645", "gs645", "tx-1")),
        ("olympus", ("olympus", "奥林巴斯", "om-1", "om1", "om-2", "om2", "om-4", "om4", "om-10", "mju", "xa2", "pen-f")),
        ("minolta", ("minolta", "美能达", "x-700", "x700", "cle", "srt", "tc-1", "himatic")),
        ("pentax", ("pentax", "宾得", "k1000", "lx", "67ii", "mx", "me super")),
        ("mamiya", ("mamiya", "玛米亚", "rb67", "rz67", "mamiya 7", "645")),
        ("bronica", ("bronica", "勃朗尼卡", "etrs", "sq-a", "gs-1")),
        ("contax", ("contax", "康泰时", "g1", "g2", "t2", "t3", "aria")),
        ("yashica", ("yashica", "雅西卡", "electro 35", "mat-124", "t4")),
        ("konica", ("konica", "柯尼卡", "hexar", "big mini")),
        ("rollei", ("rollei", "rolleiflex", "rolleicord", "禄来", "rollei 35")),
        ("leica", ("leica", "徕卡", "m3", "m4", "m6", "m7", "mp", "minilux")),
        ("nikon", ("nikon", "尼康", "fm2", "fe2", "fm3a", "f2", "f3", "f4", "f5", "f6", "f100", "fa", "fg")),
        ("canon", ("canon", "佳能", "ae-1", "ae1", "a-1", "f-1", "eos", "ql17", "p ", "canonet")),
        ("ricoh", ("ricoh", "理光", "gr1", "gr21")),
        ("kyocera", ("kyocera", "京瓷")),
        ("kodak", ("kodak", "柯达", "retina")),
        ("plaubel", ("plaubel", "makina")),
        ("cosina", ("cosina", "确善能")),
        ("chinon", ("chinon", "启农")),
        ("agfa", ("agfa", "爱克发")),
        ("zeiss_ikon", ("zeiss", "蔡司", "ikon")),
        ("seagull", ("seagull", "海鸥", "4a", "4b", "df-")),
        ("phoenix", ("phoenix", "phenix", "凤凰")),
        ("praktica", ("praktica", "百佳")),
        ("zenit", ("zenit", "泽尼特")),
        ("kiev", ("kiev", "基辅")),
        ("holga", ("holga",)),
        ("linhof", ("linhof", "林哈夫")),
        ("chamonix", ("chamonix", "沙慕尼")),
        ("sinar", ("sinar", "仙娜")),
        ("exakta", ("exakta",)),
        ("argus", ("argus",)),
    ]

    def __init__(self):
        self._film_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._cam_logos: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._classic_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._catalog_meta: dict[str, dict] = {}
        self._name_to_key: dict[str, str] = {}
        self._norm_index: list[tuple[str, str, str, dict]] = []
        self._parse_film_catalog()

    @staticmethod
    def _norm_token_str(s: str) -> str:
        s_clean = re.sub(r"\([^)]*\)", " ", s.lower())
        s_clean = re.sub(r"（[^）]*）", " ", s_clean)
        return re.sub(r"[\s\-_/·]+", "", s_clean)

    def _parse_film_catalog(self) -> dict[str, str]:
        raw_map: dict[str, dict] = {}
        for cand_json in (
            RESOURCE_DIR / "assets" / "film_catalog.json",
            Path(__file__).resolve().parent / "assets" / "film_catalog.json",
        ):
            if cand_json.exists():
                try:
                    loaded = json.loads(cand_json.read_text(encoding="utf-8"))
                    for k, v in loaded.items():
                        if isinstance(v, dict):
                            raw_map[k] = dict(v)
                        elif isinstance(v, str):
                            raw_map[k] = {"icon": v}
                    break
                except Exception:
                    pass
        if not raw_map:
            kt = Path(__file__).resolve().parent.parent / "FilmStock" / "app" / "src" / "main" / "java" / "com" / "filmstock" / "data" / "FilmCatalog.kt"
            if kt.exists():
                txt = kt.read_text(encoding="utf-8", errors="ignore")
                pat = re.compile(r'CatalogFilm\(\s*"([^"]+)"\s*,\s*"([^"]*)"\s*,\s*"([^"]+)"\s*,\s*"([^"]*)"\s*,\s*FilmColor\.\w+\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)')
                for m in pat.finditer(txt):
                    raw_map[m.group(1)] = {
                        "format": m.group(2),
                        "icon": m.group(3),
                        "manufacturer": m.group(4),
                        "category": m.group(5),
                        "iso": m.group(6),
                    }
        self._catalog_meta = raw_map
        self._name_to_key = {k: str(v.get("icon") or "") for k, v in raw_map.items() if v.get("icon")}
        self._norm_index = [
            (k, k.lower(), self._norm_token_str(k), v)
            for k, v in raw_map.items()
            if v.get("icon")
        ]
        return self._name_to_key

    def resolve_film_meta(self, film_name: str | None) -> dict | None:
        if not film_name:
            return None
        s = str(film_name).strip()
        if not s:
            return None
        # 纯数字/符号名称（如本地文件夹 "123"、"2026"）绝不误匹配胶卷图标
        if not re.search(r"[A-Za-z\u4e00-\u9fff]", s):
            return None
        s_lo = s.lower()
        # 1. 精确不区分大小写
        for k, k_lo, _kn, meta in self._norm_index:
            if k_lo == s_lo:
                return {"name": k, **meta}
        # 2. 去括号/空格/连字符规范化匹配
        s_norm = self._norm_token_str(s)
        if not s_norm:
            return None
        for k, _k_lo, k_norm, meta in self._norm_index:
            if k_norm == s_norm:
                return {"name": k, **meta}
        # 3. 词元包含匹配（输入 >= 3 字符，且全部词元均出现在候选胶卷名中，优先选名称最短最精准的）
        if len(s_norm) >= 3:
            tokens = [t for t in re.split(r"[\s\-_/()（）]+", s_lo) if t]
            if tokens:
                hits = []
                for k, k_lo, k_norm, meta in self._norm_index:
                    if all(t in k_lo for t in tokens) or (len(s_norm) >= 5 and s_norm in k_norm):
                        hits.append((len(k), k, meta))
                if hits:
                    hits.sort(key=lambda x: x[0])
                    _, best_k, best_m = hits[0]
                    return {"name": best_k, **best_m}
        return None

    def resolve_film_icon_key(self, film_name: str | None) -> str | None:
        meta = self.resolve_film_meta(film_name)
        return str(meta["icon"]) if (meta and meta.get("icon")) else None

    def get_film_icon(self, film_name: str | None, size: int = 32) -> ImageTk.PhotoImage | None:
        icon_key = self.resolve_film_icon_key(film_name)
        if not icon_key:
            return None
        ck = (icon_key.lower(), int(size))
        if ck in self._film_icons:
            return self._film_icons[ck]
        p = FILM_ICON_DIR / f"film_{icon_key}.webp"
        if not p.exists():
            return None
        try:
            sz = max(12, int(size))
            im = Image.open(p).convert("RGBA").resize((sz, sz), Image.Resampling.LANCZOS)
            rad = max(3, sz // 6)
            mask = Image.new("L", (sz, sz), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, fill=255)
            out = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            out.paste(im, (0, 0), mask)
            ImageDraw.Draw(out).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, outline=(0, 0, 0, 42), width=1)
            tk_im = ImageTk.PhotoImage(out)
            self._film_icons[ck] = tk_im
            return tk_im
        except Exception:
            return None

    def resolve_cam_logo_key(
        self,
        cam_name: str | None,
        explicit_key: str | None = None,
        cameras: list[dict] | None = None,
    ) -> str | None:
        if explicit_key and str(explicit_key).strip():
            ek = str(explicit_key).strip().lower()
            if (FILM_ICON_DIR / f"cam_{ek}.webp").exists():
                return ek
        cname = str(cam_name or "").strip()
        if not cname or cname == "待匹配相机":
            return None
        c_lo = cname.lower()
        if cameras:
            for c in cameras:
                if str(c.get("name") or "").strip().lower() == c_lo:
                    lk = str(c.get("logoKey") or "").strip().lower()
                    if lk and (FILM_ICON_DIR / f"cam_{lk}.webp").exists():
                        return lk
        padded = f" {c_lo} "
        for lk, keywords in self._CAM_BRAND_RULES:
            for kw in keywords:
                if kw in padded:
                    if (FILM_ICON_DIR / f"cam_{lk}.webp").exists():
                        return lk
        return None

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

    def _show_about_dialog(self):
        s = self.skin
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"关于 RollEase Desktop {APP_VERSION}")
        dlg.configure(bg=s.bg)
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
            self._post_ui(fn)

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
        ClassicPillButton(row, text="检查更新", height=self._px(30), radius=7, font=self._font(9, "bold"),
                          parent_bg=s.surface, command=check_update).pack(side="left")
        ClassicPillButton(row, text="关闭", height=self._px(30), radius=7, font=self._font(9),
                          parent_bg=s.surface, command=dlg.destroy).pack(side="right")

        self._center_dialog(dlg, min_w=520, min_h=300, resizable=False)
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

    # =========================================================================
    # 左侧 经典 单画布零闪烁目录树（零子 HWND，悬停/折叠/切换零闪白，保留滚动位置）
    # =========================================================================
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
            messagebox.showinfo("暂无 GPS", f"第 #{self.selected_frame_no:02d} 张暂无 GPS，请先点击底部「设 GPS」或「导入 GPX」。")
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
        cam_logo_k = self.assets.resolve_cam_logo_key(cam_disp, cameras=self.store.get_cameras()) if cam_disp else None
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

    def _edit_roll_meta_dialog(self, rec: dict):
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"编辑卷信息 — {rec['filmName']}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"编辑卷信息 — {rec['filmName']}",
            subtitle="编辑本卷胶卷型号、相机、冲扫店与整卷备注",
            icon_name="roll_folder",
        )

        raw_cam_edit = str(rec.get("camera") or "").strip()
        fields = [
            ("胶卷型号", rec.get("filmName") or ""),
            ("拍摄相机", "" if raw_cam_edit == "待匹配相机" else raw_cam_edit),
            ("冲扫店", rec.get("labName") or ""),
            ("整卷备注", rec.get("shootNote") or ""),
        ]
        vars_list: list[tk.StringVar] = []
        for idx_f, (lbl, init) in enumerate(fields):
            tk.Label(card, text=lbl, font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0 if idx_f == 0 else 8, 4))
            v = tk.StringVar(value=init)
            box, ent = self._make_styled_entry(card, textvariable=v, font=self._font(10))
            box.pack(fill="x")
            if idx_f == 0:
                ent.focus_set()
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

        ClassicPillButton(foot, text="保存卷信息", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_save).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=540, min_h=430)

    def _match_local_album_dialog(self, phone_rec: dict):
        """从「未同步信息」主动选择一个「未同步相册」（或直接浏览新文件夹）完成匹配，归入「胶卷相册」。"""
        s = self.skin
        all_recs = self.store.get_load_records()
        local_candidates = [r for r in all_recs if classify_roll_bucket(r) == "unsynced_album"]
        if not local_candidates:
            self._link_folder_for_roll(phone_rec)
            return

        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"为「{phone_rec['filmName']}」匹配本地照片文件夹")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=16, pady=14)
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            card,
            text=f"从「未同步相册」中选择与「{phone_rec['filmName']} · {phone_rec['camera']}」对应的本地文件夹（匹配后自动按文件名顺序对应每张参数，不修改原图 EXIF）：",
            font=self._font(9),
            bg=s.surface,
            fg=s.text,
            wraplength=self._px(580),
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        cols = ("folder", "shots", "path")
        tree = ttk.Treeview(card, columns=cols, show="headings", style="RollEase.Treeview", height=10)
        for cid, cname, cw in [("folder", "文件夹名", 180), ("shots", "张数", 70), ("path", "本地路径", 320)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=self._px(cw), anchor="center" if cid == "shots" else "w")
        for r in local_candidates:
            tree.insert("", "end", iid=r["syncId"], values=(r["filmName"], self._live_roll_photo_count(r), r.get("albumRelPath") or ""))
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
            messagebox.showinfo("匹配成功", "已归入「胶卷相册」并按文件名顺序自动匹配逐张快门/镜头/笔记/GPS（原图 EXIF 未改动，需手动点击写入）。")
            self._refresh_view()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(14, 0))
        ClassicPillButton(row, text="确认归入胶卷相册", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        ClassicPillButton(row, text="直接浏览其他文件夹...", variant="silver", height=self._px(32), radius=7, font=self._font(9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._link_folder_for_roll(phone_rec))).pack(side="left", padx=8)
        ClassicPillButton(row, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")
        self._center_dialog(dlg, min_w=660, min_h=460)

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
        dlg.withdraw()
        dlg.title(f"为「{local_rec['filmName']}」匹配手机拍摄信息")
        dlg.configure(bg=s.bg)
        dlg.transient(self)
        dlg.grab_set()
        apply_windows_glass(dlg)

        outer, card = make_classic_card(dlg, s, padx=16, pady=14)
        outer.pack(fill="both", expand=True, padx=14, pady=14)
        tk.Label(
            card,
            text=f"选择要绑定到本地文件夹「{local_rec['filmName']}」的手机拍摄记录（将自动同步胶卷名、相机、冲扫店、逐张笔记与 GPS）：",
            font=self._font(9),
            bg=s.surface,
            fg=s.text,
            wraplength=self._px(580),
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        cols = ("film", "cam", "date", "shots")
        tree = ttk.Treeview(card, columns=cols, show="headings", style="RollEase.Treeview", height=10)
        for cid, cname, cw in [("film", "胶卷型号", 200), ("cam", "相机", 150), ("date", "装卷日期", 120), ("shots", "张数", 70)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=self._px(cw), anchor="center" if cid in ("date", "shots") else "w")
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
            messagebox.showinfo("匹配成功", "已将手机拍摄信息（相机、胶卷、笔记与逐张 GPS）绑定到该本地照片文件夹！")
            self._refresh_view()

        row = tk.Frame(card, bg=s.surface)
        row.pack(fill="x", pady=(14, 0))
        ClassicPillButton(row, text="确认绑定到此文件夹", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        ClassicPillButton(row, text="去扫码同步新记录", variant="silver", height=self._px(32), radius=7, font=self._font(9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._switch_tab("sync"))).pack(side="left", padx=8)
        ClassicPillButton(row, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")
        self._center_dialog(dlg, min_w=660, min_h=460)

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
                    "张数不匹配 · 已中止写入",
                    f"当前目录共有 {preview['jpg_count']} 张 JPG，但记录的最大序号为 #{preview['max_frame']}（共 {preview['exif_entry_count']} 张）。\n\n"
                    "为防止 GPS 坐标与拍摄时间错标到错误照片，系统已拒绝自动写入。",
                )
                return
            allow_partial = True
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None)
        sample_pairs = preview.get("sample") or []
        sample_txt = "，".join(f"#{fno:02d} → {fname}" for fno, fname in sample_pairs) if sample_pairs else "（无）"
        partial_hint = f"\n（提示：仅前 {preview['exif_entry_count']} 张含独立拍摄/GPS 记录，其余照片仅写入卷级相机与胶卷型号）" if allow_partial else ""
        ok = messagebox.askyesno(
            "写入前预览 · 确认批量写入 EXIF + GPS？",
            f"目标目录：{album_dir}\n将原子替换写入：{preview['jpg_count']} 张 JPG（含 GPS {gps_cnt} 张）\n示例映射：{sample_txt}{partial_hint}\n\n是否继续？",
        )
        if not ok:
            return
        written, gps_written, skipped, failed = write_roll_exif(album_dir, rec, frame_exif, allow_mismatch=allow_partial)
        messagebox.showinfo("EXIF / GPS 写入完成", f"成功写入 {written} 张 JPG（含 GPS {gps_written} 张），跳过 {skipped} 张，失败 {failed} 张。")

    def _import_csv_for_roll(self, rec: dict):
        p = filedialog.askopenfilename(title="选择手机端导出的 ExifTool CSV 文件", filetypes=[("CSV 文件", "*.csv")])
        if not p:
            return
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法导入", "该卷缺少有效的记录编号，无法绑定逐张 EXIF。")
            return
        try:
            entries = import_exif_csv_for_record(Path(p), rid)
            count = self.store.upsert_frame_exif_entries(entries)
            messagebox.showinfo("导入成功", f"已为本卷导入 {count} 张 EXIF / GPS 元数据。")
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("导入失败", str(e))

    def _export_gpx_for_roll(self, rec: dict, frame_exif: list[dict]):
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None)
        if gps_cnt == 0:
            messagebox.showinfo("暂无 GPS 坐标", "本卷暂无逐张 GPS 坐标，请先扫码同步、导入 GPX 或手动设置 GPS。")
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
            messagebox.showinfo("导入成功", f"已从 GPX 为「{rec['filmName']}」导入 {count} 张 GPS 坐标！")
            self._refresh_view()
        except Exception as e:
            messagebox.showerror("GPX 导入失败", str(e))

    def _edit_single_frame_gps_dialog(self, rec: dict, frame_no: int, fmeta: dict | None, on_saved=None):
        s = self.skin
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法编辑", "该卷缺少有效的记录编号，无法保存单张 GPS。")
            return
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"编辑第 #{frame_no:02d} 张 GPS — {rec['filmName']}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"编辑第 #{frame_no:02d} 张 GPS — {rec['filmName']}",
            subtitle="支持直接粘贴经纬度坐标或 Google 地图链接",
            icon_name="gps",
        )

        init_val = f"{float(fmeta['latitude']):.6f}, {float(fmeta['longitude']):.6f}" if (fmeta and fmeta.get("latitude") is not None and fmeta.get("longitude") is not None) else ""
        coord_var = tk.StringVar(value=init_val)
        box, ent = self._make_styled_entry(card, textvariable=coord_var, font=("Consolas", self._pt(11)))
        box.pack(fill="x", pady=(4, 6))
        ent.focus_set()
        tk.Label(card, text="示例：35.6762, 139.6503  或  https://maps.google.com/@35.6762,139.6503,16z", font=self._font(8), bg="#FFFFFF", fg="#6D7785", wraplength=self._px(500), justify="left").pack(anchor="w")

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

        ClassicPillButton(foot, text="清除本张 GPS", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=_do_clear).pack(side="left")
        ClassicPillButton(foot, text="保存 GPS", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_do_save).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=560, min_h=280)

    def _batch_set_gps_dialog(self, rec: dict):
        rid = self._record_remote_id(rec)
        if rid is None:
            messagebox.showwarning("无法设置", "该卷缺少有效的记录编号，无法批量写入 GPS。")
            return
        total = int(rec.get("totalFrames") or 36)
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"批量设置 GPS — {rec['filmName']}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"批量设置 GPS — {rec['filmName']}",
            subtitle="为整卷或指定区间快速写入统一 GPS 坐标",
            icon_name="gps",
        )

        range_row = tk.Frame(card, bg="#FFFFFF")
        range_row.pack(fill="x", pady=(0, 12))
        tk.Label(range_row, text="起始张 #", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(side="left")
        start_var = tk.StringVar(value="1")
        b_s, _ = self._make_styled_entry(range_row, textvariable=start_var, font=("Consolas", self._pt(10)), width=6)
        b_s.pack(side="left", padx=(6, 18))
        tk.Label(range_row, text="结束张 #", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(side="left")
        end_var = tk.StringVar(value=str(total))
        b_e, _ = self._make_styled_entry(range_row, textvariable=end_var, font=("Consolas", self._pt(10)), width=6)
        b_e.pack(side="left", padx=6)

        tk.Label(card, text="GPS 坐标（纬度, 经度 或粘贴地图链接）：", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(2, 4))
        coord_var = tk.StringVar(value="")
        b_c, ent = self._make_styled_entry(card, textvariable=coord_var, font=("Consolas", self._pt(11)))
        b_c.pack(fill="x")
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
            messagebox.showinfo("批量写入完成", f"已为 #{f1:02d}~#{f2:02d}（共 {n} 张）设置 GPS：\n{lat:.6f}, {lon:.6f}")
            self._refresh_view()

        ClassicPillButton(foot, text="批量应用 GPS", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_apply).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=560, min_h=340)

    def _render_darkroom_tab(self):
        """翻拍底片冲扫暗房（借鉴 NegRGB 专业暗房工作台：中央大画布 + 下方图标条 + 底部整卷胶片带 + 右侧直方图/吸管/密度空间工具栏）。"""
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
        rid = int(rec["remoteId"]) if rec else 0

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

        # ---- 单张独立暗房参数存储（绝不把 A 照片的吸管/裁切/旋转/调色串到 B 照片！）----
        if not hasattr(self, "_darkroom_manual_modes"):
            self._darkroom_manual_modes: dict[str, str] = {}

        def _detect_mode_cached(p_obj: Path) -> str:
            """带 (路径, mtime) 缓存的底片类型检测，避免重复切图时反复 I/O。"""
            cache_map = getattr(self, "_darkroom_auto_modes", None)
            if cache_map is None:
                cache_map = {}
                self._darkroom_auto_modes = cache_map
            try:
                mk = (str(p_obj.resolve()).lower(), int(p_obj.stat().st_mtime_ns))
            except Exception:
                return detect_scan_film_mode_from_path(p_obj)
            if mk in cache_map:
                return cache_map[mk]
            m_val = detect_scan_film_mode_from_path(p_obj)
            cache_map[mk] = m_val
            return m_val

        def _photo_param_key(p_obj: Path) -> str:
            try:
                norm_s = str(p_obj.resolve()).lower()
            except Exception:
                norm_s = str(p_obj).lower()
            return "darkroom_photo_" + hashlib.sha1(norm_s.encode("utf-8")).hexdigest()[:16]

        def _load_photo_params(p_obj: Path | None) -> DarkroomParams:
            if p_obj is None or not p_obj.exists():
                return DarkroomParams()
            pk = _photo_param_key(p_obj)
            saved_raw = self.store.get_setting(pk, "")
            if saved_raw:
                try:
                    return DarkroomParams.from_dict(json.loads(saved_raw))
                except Exception:
                    pass
            p_new = DarkroomParams()
            try:
                p_key = str(p_obj.resolve()).lower()
            except Exception:
                p_key = str(p_obj).lower()
            if p_key in self._darkroom_manual_modes:
                p_new.film_mode = self._darkroom_manual_modes[p_key]
            else:
                p_new.film_mode = _detect_mode_cached(p_obj)
            return p_new

        def _persist_roll_params(force: bool = False):
            """仅将当前参数持久化到「当前这一张照片」独立键；默认未改动时不写脏数据。"""
            p_now_s = cur_path_ref[0] if "cur_path_ref" in locals() else cur_path
            if p_now_s is None or not p_now_s.exists():
                return
            pk = _photo_param_key(p_now_s)
            cur_d = self._darkroom_params.to_dict()
            def_d = DarkroomParams(film_mode=cur_d.get("film_mode", "color_neg")).to_dict()
            has_existing = bool(self.store.get_setting(pk, ""))
            if not force and not has_existing and cur_d == def_d:
                return
            try:
                self.store.set_setting(pk, json.dumps(cur_d, ensure_ascii=False))
            except Exception:
                pass

        # 进入暗房时仅加载当前这张照片自己的独立参数（绝不继承旧整卷脏参数）
        self._darkroom_params = _load_photo_params(cur_path)

        # 统一采用经典银白拟物风格（与全软件风格一致，不搞割裂黑底）
        dk_bg = s.bg
        dk_panel = s.surface
        dk_bar = s.chrome_bg
        dk_border = s.border
        dk_fg = s.text
        dk_muted = s.muted
        dk_accent = "#25648B"
        dk_canvas_bg = "#E3E6EC"
        dk_btn_bg = "#FFFFFF"
        dk_btn_hover = "#E8EEF5"

        root_wrap = tk.Frame(self.stage_host, bg=dk_bg)
        root_wrap.pack(fill="both", expand=True)

        # ---- 1. 极简顶部条（左：打开单张；中：当前卷/帧；右：导出按钮）----
        top = tk.Frame(root_wrap, bg=dk_bar, padx=10, pady=5)
        top.pack(side="top", fill="x")
        top.columnconfigure(1, weight=1)

        def _dk_btn(parent, text, cmd, bg=dk_btn_bg, fg=dk_fg, active_bg=dk_btn_hover, padx=8, pady=2, width=None):
            kw = dict(
                text=text, font=self._font(8), bg=bg, fg=fg, padx=padx, pady=pady, cursor="hand2",
                highlightbackground=dk_border, highlightthickness=1,
            )
            if width:
                kw["width"] = width
            lbl = tk.Label(parent, **kw)
            lbl.bind("<Button-1>", lambda _e: cmd())
            lbl.bind("<Enter>", lambda _e, w=lbl, c=active_bg, ob=bg: w.config(bg=c) if w.cget("bg") == ob else None)
            lbl.bind("<Leave>", lambda _e, w=lbl, c=bg, ab=active_bg: w.config(bg=c) if w.cget("bg") == ab else None)
            return lbl

        ClassicPillButton(
            top, text="打开单张底片", icon=self.assets.get_classic_icon("roll_folder", 15),
            height=self._px(26), radius=5, font=self._font(8, "bold"), parent_bg=dk_bar,
            command=self._darkroom_open_single_file,
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))

        def _fmt_darkroom_title(p_obj: Path | None, idx_1: int | None = None) -> str:
            if p_obj is None:
                return "暗房 · 请打开一张翻拍底片或在左侧选择胶卷"
            nm = p_obj.name if len(p_obj.name) <= 24 else (p_obj.name[:21] + "…")
            if idx_1 is not None and photos:
                return f"暗房 #{idx_1:02d}/{len(photos)} · {nm}"
            return f"暗房 · {nm}"

        title_lbl = tk.Label(
            top,
            text=_fmt_darkroom_title(cur_path, (cur_idx + 1) if (cur_path and photos and self._darkroom_custom_path is None) else None),
            font=self._font(9, "bold"), bg=dk_bar, fg=dk_fg, anchor="w",
        )
        title_lbl.grid(row=0, column=1, sticky="ew", padx=6)

        exp_grp = tk.Frame(top, bg=dk_bar)
        exp_grp.grid(row=0, column=2, sticky="e")

        compare_orig = [False]
        split_compare = [False]
        split_ratio = [0.5]
        # 2026-12-24 九宫格裁切编辑态（见下方 _start_crop / overlay）：
        crop_editing = [False]
        crop_drag_state: list[dict | None] = [None]
        crop_overlay_refresh: list = [None]
        pick_mode = [None]  # None | "base" | "neutral"
        base_pil_cache: list[Image.Image | None] = [None]
        cur_path_ref: list[Path | None] = [cur_path]
        cur_idx_ref: list[int] = [cur_idx]
        filmstrip_thumbs: list[ImageTk.PhotoImage] = []
        filmstrip_frames: list[tk.Frame] = []

        # ---- 2. 主工作区（左：大画布+下方图标条+底部胶片带；右：318px 专业工具栏）----
        main_area = tk.Frame(root_wrap, bg=dk_bg)
        main_area.pack(side="top", fill="both", expand=True)

        # 右侧专业调色栏
        ctrl_outer = tk.Frame(main_area, bg=dk_panel, width=self._px(340), highlightbackground=dk_border, highlightthickness=1)
        ctrl_outer.pack(side="right", fill="y")
        ctrl_outer.pack_propagate(False)

        # 右侧底部固定 4 键栏（预设 / 复制 / 粘贴 / 重置）
        ctrl_footer = tk.Frame(ctrl_outer, bg=dk_bar, padx=8, pady=7)
        ctrl_footer.pack(side="bottom", fill="x")
        tk.Frame(ctrl_outer, bg=dk_border, height=1).pack(side="bottom", fill="x")

        # 右侧可滚动调色主体
        ctrl_scroll_wrap = tk.Frame(ctrl_outer, bg=dk_panel)
        ctrl_scroll_wrap.pack(side="top", fill="both", expand=True)
        ctrl_cv = tk.Canvas(ctrl_scroll_wrap, bg=dk_panel, highlightthickness=0)
        ctrl_sb = ClassicScrollbar(ctrl_scroll_wrap, command=ctrl_cv.yview, width=12, parent_bg=dk_panel)
        ctrl_inner = tk.Frame(ctrl_cv, bg=dk_panel, padx=10, pady=8)
        ctrl_win = ctrl_cv.create_window((0, 0), window=ctrl_inner, anchor="nw")
        last_ctrl_w = [0]
        last_ctrl_h = [0]
        def _on_ctrl_inner_cfg(_e):
            bb = ctrl_cv.bbox("all")
            if bb and bb[3] != last_ctrl_h[0]:
                last_ctrl_h[0] = bb[3]
                ctrl_cv.configure(scrollregion=bb)
        def _on_ctrl_cv_cfg(e):
            if int(e.width) != last_ctrl_w[0]:
                last_ctrl_w[0] = int(e.width)
                ctrl_cv.itemconfig(ctrl_win, width=e.width)
        ctrl_inner.bind("<Configure>", _on_ctrl_inner_cfg)
        ctrl_cv.bind("<Configure>", _on_ctrl_cv_cfg)
        ctrl_cv.configure(yscrollcommand=ctrl_sb.set)
        ctrl_cv.pack(side="left", fill="both", expand=True)
        ctrl_sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(ctrl_cv)

        # 左侧画布+下方快捷条+底部胶片带容器
        left_col = tk.Frame(main_area, bg=dk_bg)
        left_col.pack(side="left", fill="both", expand=True)

        # 底部整卷胶片带（Filmstrip，经典银白风格）
        if photos:
            tk.Frame(left_col, bg=dk_border, height=1).pack(side="bottom", fill="x")
            strip_outer = tk.Frame(left_col, bg="#EFF1F5", height=self._px(84))
            strip_outer.pack(side="bottom", fill="x")
            strip_outer.pack_propagate(False)
            strip_cv = tk.Canvas(strip_outer, bg="#EFF1F5", highlightthickness=0, height=self._px(70))
            strip_sb = ClassicHScrollbar(strip_outer, command=strip_cv.xview, height=13, parent_bg="#EFF1F5")
            strip_inner = tk.Frame(strip_cv, bg="#EFF1F5", padx=6, pady=4)
            strip_cv.create_window((0, 0), window=strip_inner, anchor="nw")
            strip_inner.bind("<Configure>", lambda _e: strip_cv.configure(scrollregion=strip_cv.bbox("all")))
            strip_cv.configure(xscrollcommand=strip_sb.set)
            strip_sb.pack(side="bottom", fill="x")
            strip_cv.pack(side="top", fill="both", expand=True)
            strip_cv.bind("<MouseWheel>", lambda e: strip_cv.xview_scroll(-1 if e.delta > 0 else 1, "units"))
        else:
            strip_inner = None

        # 画布正下方极简图标快捷条
        tk.Frame(left_col, bg=dk_border, height=1).pack(side="bottom", fill="x")
        canvas_bar = tk.Frame(left_col, bg=dk_bar, padx=10, pady=4)
        canvas_bar.pack(side="bottom", fill="x")

        zoom_lbl = tk.Label(canvas_bar, text="适应", font=("Consolas", self._pt(8), "bold"), bg="#FFFFFF", fg=dk_accent, width=11, padx=6, pady=2, cursor="hand2", highlightbackground=dk_border, highlightthickness=1)
        zoom_lbl.pack(side="right", padx=(4, 0))
        zoom_lbl.bind("<Button-1>", lambda _e: zoom_cv.set_fit())

        # 中央大画布（柔和浅中性灰底，支持 Ctrl/Alt+滚轮缩放、裸滚轮整卷切图与十字吸管采样）
        img_wrap = tk.Frame(left_col, bg=dk_canvas_bg)
        img_wrap.pack(side="top", fill="both", expand=True, padx=6, pady=6)
        zoom_cv = ZoomPanCanvas(
            img_wrap,
            bg=dk_canvas_bg,
            # 每次 _render（含平移/缩放）都刷新裁切九宫格；非裁切态 refresh 为空，开销为 0。
            on_zoom_change=lambda txt: (
                zoom_lbl.config(text=txt) if zoom_lbl.winfo_exists() else None,
                crop_overlay_refresh[0]() if crop_overlay_refresh[0] is not None else None,
            ),
            bare_wheel_zoom=False,
            on_bare_wheel=(lambda d: _select_filmstrip_idx(cur_idx_ref[0] + d)) if photos else None,
        )
        zoom_cv.pack(fill="both", expand=True)
        self._active_zoom_canvas = zoom_cv

        # ---- 右侧顶部：实时 RGB 直方图（仅统计有效画幅 ROI，96% 分位归一化，饱满铺满无上方大片空白）----
        hist_hdr = tk.Frame(ctrl_inner, bg=dk_panel)
        hist_hdr.pack(fill="x", pady=(0, 3))
        tk.Label(hist_hdr, text="直方图", font=self._font(8, "bold"), bg=dk_panel, fg=dk_fg).pack(side="left")
        hist_rgb_lbl = tk.Label(hist_hdr, text="R--- G--- B---", font=("Consolas", self._pt(7)), bg=dk_panel, fg=dk_muted, width=15, anchor="e")
        hist_rgb_lbl.pack(side="right")

        hist_cv = tk.Canvas(ctrl_inner, bg="#F5F7FA", height=self._px(78), highlightthickness=1, highlightbackground=dk_border)
        hist_cv.pack(fill="x", pady=(0, 8))
        last_hist_im: list[Image.Image | None] = [None]
        last_hist_sz: list[tuple[int, int]] = [(0, 0)]
        auto_roi_cache: list[tuple[float, float, float, float] | None] = [None]

        def _draw_histogram(im: Image.Image | None):
            if not hist_cv.winfo_exists():
                return
            last_hist_im[0] = im
            hist_cv.delete("all")
            if im is None:
                return
            roi_for_hist = self._darkroom_params.analysis_box or auto_roi_cache[0]
            hdata = compute_rgb_histogram(im, bins=64, roi_box=roi_for_hist)
            w_c = hist_cv.winfo_width()
            if w_c < 40:
                w_c = self._px(300)
            h_c = hist_cv.winfo_height()
            if h_c < 30:
                h_c = self._px(78)
            for frac in (0.25, 0.5, 0.75):
                gx = int(w_c * frac)
                hist_cv.create_line(gx, 0, gx, h_c, fill="#DCE1E8")
            # 亮度底层浅灰填充 + 三色清晰折线（Lightroom/PS 风格，铺满画布）
            l_vals = hdata["luma"]
            n_b = len(l_vals)
            poly_pts = [2, h_c - 2]
            for idx_b, v in enumerate(l_vals):
                px = int(idx_b * (w_c - 4) / max(1, n_b - 1)) + 2
                py = int(h_c - 3 - v * (h_c - 8))
                poly_pts.extend([px, py])
            poly_pts.extend([w_c - 2, h_c - 2])
            if len(poly_pts) >= 6:
                hist_cv.create_polygon(*poly_pts, fill="#DDE4EE", outline="")
            for key, col in (("r", "#DC2626"), ("g", "#16A34A"), ("b", "#2563EB")):
                vals = hdata[key]
                pts = []
                for idx_b, v in enumerate(vals):
                    px = int(idx_b * (w_c - 4) / max(1, n_b - 1)) + 2
                    py = int(h_c - 3 - v * (h_c - 8))
                    pts.extend([px, py])
                if len(pts) >= 4:
                    hist_cv.create_line(*pts, fill=col, width=1.5, smooth=False)
            mr, mg, mb = hdata["mean_rgb"]
            hist_rgb_lbl.config(text=f"R{int(mr):03d} G{int(mg):03d} B{int(mb):03d}")

        def _on_hist_cfg(e):
            sz = (int(e.width), int(e.height))
            if sz == last_hist_sz[0]:
                return
            last_hist_sz[0] = sz
            if last_hist_im[0] is not None:
                _draw_histogram(last_hist_im[0])

        hist_cv.bind("<Configure>", _on_hist_cfg)

        load_token = [0]
        if not hasattr(self, "_darkroom_scan_cache"):
            self._darkroom_scan_cache: OrderedDict[tuple[str, int, bool], Image.Image] = OrderedDict()

        def _apply_loaded_source(src_im: Image.Image, reset_view: bool, fast: bool):
            if not zoom_cv.winfo_exists():
                return
            if compare_orig[0]:
                zoom_cv.set_image(src_im, reset_view=reset_view, fast=fast, schedule_hq=False)
                if not fast:
                    _draw_histogram(src_im)
            else:
                work_src = make_fast_proxy_image(src_im, max_side=480) if fast else src_im
                # 裁切编辑时显示「旋转/拉直后、裁切前」的整幅图 + 九宫格，否则拖动看不到框外部分；
                # 九宫格确认「完成裁切」后才应用 crop_box。仅临时 params 副本，不改用户设置。
                params_for_preview = self._darkroom_params
                if crop_editing[0]:
                    params_for_preview = DarkroomParams.from_dict(self._darkroom_params.to_dict())
                    params_for_preview.crop_box = None
                    params_for_preview.crop_aspect = "free"
                out_im = develop_image(work_src, params_for_preview)
                if fast and max(work_src.width, work_src.height) > 0 and max(src_im.width, src_im.height) != max(work_src.width, work_src.height):
                    # 保持逻辑分辨率与 1200px 恒定一致（<1.5ms），彻底消灭拖动滑块时画面忽大忽小跳动！
                    up_ratio = max(src_im.width, src_im.height) / float(max(work_src.width, work_src.height))
                    tw_u = max(1, int(round(out_im.width * up_ratio)))
                    th_u = max(1, int(round(out_im.height * up_ratio)))
                    out_im = out_im.resize((tw_u, th_u), Image.Resampling.BILINEAR)
                if split_compare[0]:
                    orig_g = src_im.resize(out_im.size, Image.Resampling.BILINEAR)
                    cut_x = max(1, min(out_im.width - 1, int(out_im.width * split_ratio[0])))
                    comp = out_im.copy()
                    comp.paste(orig_g.crop((0, 0, cut_x, out_im.height)), (0, 0))
                    dr_s = ImageDraw.Draw(comp)
                    dr_s.line([(cut_x, 0), (cut_x, out_im.height)], fill=(255, 210, 80), width=2)
                    zoom_cv.set_image(comp, reset_view=reset_view, fast=fast, schedule_hq=False)
                else:
                    zoom_cv.set_image(out_im, reset_view=reset_view, fast=fast, schedule_hq=False)
                if not fast:
                    _draw_histogram(out_im)
            if not fast:
                _persist_roll_params()

        def _cancel_pending_preview():
            """取消未执行的预览任务（fast/精修/旧 refine），避免松手后旧任务再覆盖新画面造成闪烁。"""
            if self._darkroom_render_job is not None:
                try:
                    self.after_cancel(self._darkroom_render_job)
                except Exception:
                    pass
                self._darkroom_render_job = None
        def _render_preview(reset_view: bool = False, fast: bool = False):
            if not zoom_cv.winfo_exists():
                return
            # 任何一次精修/直接刷新都先作废尚未执行的 fast 预览：松手时只出一次精修，绝不再闪回代理图。
            if not fast:
                _cancel_pending_preview()
            p_now = cur_path_ref[0]
            if p_now is None or not p_now.exists():
                zoom_cv.set_image(None, error_text="点击左上角「打开单张底片」或在左侧选择胶卷")
                _draw_histogram(None)
                return
            need_raw_neg = (self._darkroom_params.film_mode != "positive") and (p_now.suffix.lower() in RAW_EXTS)
            if base_pil_cache[0] is None or bool(base_pil_cache[0].info.get("raw_negative_space", False)) != need_raw_neg:
                ck = (str(p_now.resolve()).lower(), int(p_now.stat().st_mtime_ns), need_raw_neg)
                cached_scan = self._darkroom_scan_cache.get(ck)
                if cached_scan is not None:
                    self._darkroom_scan_cache.move_to_end(ck)
                    base_pil_cache[0] = cached_scan
                    lin_f = cached_scan.info.get("linear_f32")
                    auto_roi_cache[0] = cached_scan.info.get("_auto_roi") or (
                        detect_inner_frame_box(lin_f) if isinstance(lin_f, np.ndarray)
                        else detect_inner_frame_box(np.asarray(cached_scan.convert("RGB"), dtype=np.float32) / 255.0)
                    )
                    cached_scan.info["_auto_roi"] = auto_roi_cache[0]
                elif p_now.suffix.lower() in RAW_EXTS:
                    # 后台异步解码大尺寸相机 RAW（80MP ORF / 100MP FFF），彻底消除主线程卡死
                    load_token[0] += 1
                    my_tok = load_token[0]
                    # 仅当画布当前为空时显示提示文字；已有画面时保留旧画面直到解码完成无痛替换，彻底消除闪烁！
                    if zoom_cv._pil is None:
                        zoom_cv.set_image(None, error_text=f"正在后台解码高清 RAW：{p_now.name} ...")
                    else:
                        try:
                            cur_t = _fmt_darkroom_title(p_now, (cur_idx_ref[0] + 1) if (photos and self._darkroom_custom_path is None) else None)
                            title_lbl.config(text=f"{cur_t} · 正在解码 RAW...")
                        except Exception:
                            pass

                    def _bg_load_raw():
                        try:
                            im_loaded = load_scan_image(p_now, max_side=1600, raw_negative_space=need_raw_neg)
                            lin_f2 = im_loaded.info.get("linear_f32")
                            roi2 = (
                                detect_inner_frame_box(lin_f2) if isinstance(lin_f2, np.ndarray)
                                else detect_inner_frame_box(np.asarray(im_loaded.convert("RGB"), dtype=np.float32) / 255.0)
                            )
                            im_loaded.info["_auto_roi"] = roi2
                            make_fast_proxy_image(im_loaded, max_side=480)
                        except Exception as exc:
                            err_msg = str(exc)
                            self._post_ui(lambda: zoom_cv.set_image(None, error_text=f"读取失败：{err_msg}") if (zoom_cv.winfo_exists() and load_token[0] == my_tok) else None)
                            return

                        def _on_loaded():
                            if not zoom_cv.winfo_exists() or load_token[0] != my_tok:
                                return
                            self._darkroom_scan_cache[ck] = im_loaded
                            while len(self._darkroom_scan_cache) > 8:
                                self._darkroom_scan_cache.popitem(last=False)
                            base_pil_cache[0] = im_loaded
                            auto_roi_cache[0] = roi2
                            try:
                                title_lbl.config(text=_fmt_darkroom_title(p_now, (cur_idx_ref[0] + 1) if (photos and self._darkroom_custom_path is None) else None))
                            except Exception:
                                pass
                            if self._darkroom_params.analysis_box is None and self._darkroom_params.film_mode == "color_neg" and self._darkroom_params.base_rgb is None and self._darkroom_params.neutral_rgb is None:
                                pick_hint_var.set("已自动识别曝光画幅（无需手动框选）")
                            _apply_loaded_source(im_loaded, reset_view=reset_view, fast=False)
                            _prefetch_darkroom_neighbors(cur_idx_ref[0])

                        self._post_ui(_on_loaded)

                    threading.Thread(target=_bg_load_raw, daemon=True).start()
                    return
                else:
                    try:
                        im_loaded = load_scan_image(p_now, max_side=1600, raw_negative_space=need_raw_neg)
                        roi2 = detect_inner_frame_box(np.asarray(im_loaded.convert("RGB"), dtype=np.float32) / 255.0)
                        im_loaded.info["_auto_roi"] = roi2
                        self._darkroom_scan_cache[ck] = im_loaded
                        while len(self._darkroom_scan_cache) > 8:
                            self._darkroom_scan_cache.popitem(last=False)
                        base_pil_cache[0] = im_loaded
                        auto_roi_cache[0] = roi2
                        if self._darkroom_params.analysis_box is None and self._darkroom_params.film_mode == "color_neg" and self._darkroom_params.base_rgb is None and self._darkroom_params.neutral_rgb is None:
                            pick_hint_var.set("已自动识别曝光画幅（无需手动框选）")
                    except Exception as exc:
                        zoom_cv.set_image(None, error_text=f"读取失败：{exc}")
                        return
            _apply_loaded_source(base_pil_cache[0], reset_view=reset_view, fast=fast)
            if not fast:
                _prefetch_darkroom_neighbors(cur_idx_ref[0])

        def _prefetch_darkroom_neighbors(center_idx: int):
            """后台预解码相邻 1 张照片（含 RAW），连续切图时瞬出零闪烁。"""
            if not photos or self._darkroom_custom_path is not None:
                return
            targets = []
            for d in (1, -1):
                ni = center_idx + d
                if 0 <= ni < len(photos):
                    np_obj = photos[ni]
                    try:
                        n_key = str(np_obj.resolve()).lower()
                        n_mode = self._darkroom_manual_modes.get(n_key) or _detect_mode_cached(np_obj)
                        n_raw_neg = (n_mode != "positive") and (np_obj.suffix.lower() in RAW_EXTS)
                        n_ck = (n_key, int(np_obj.stat().st_mtime_ns), n_raw_neg)
                        if n_ck not in self._darkroom_scan_cache:
                            targets.append((np_obj, n_ck, n_raw_neg))
                    except Exception:
                        pass
            if not targets:
                return

            def _bg_prefetch():
                for np_obj, n_ck, n_raw_neg in targets:
                    try:
                        im_p = load_scan_image(np_obj, max_side=1600, raw_negative_space=n_raw_neg)
                        lin_p = im_p.info.get("linear_f32")
                        roi_p = (
                            detect_inner_frame_box(lin_p) if isinstance(lin_p, np.ndarray)
                            else detect_inner_frame_box(np.asarray(im_p.convert("RGB"), dtype=np.float32) / 255.0)
                        )
                        im_p.info["_auto_roi"] = roi_p
                        make_fast_proxy_image(im_p, max_side=480)
                        def _put(ck_put=n_ck, im_put=im_p):
                            self._darkroom_scan_cache[ck_put] = im_put
                            while len(self._darkroom_scan_cache) > 8:
                                self._darkroom_scan_cache.popitem(last=False)
                        self._post_ui(_put)
                    except Exception:
                        pass

            threading.Thread(target=_bg_prefetch, daemon=True).start()

        mode_seg_bar_ref: list[ClassicSegmentedBar | None] = [None]
        sync_ui_hook: list[Callable[[], None] | None] = [None]
        refresh_eyedropper_hook: list[Callable[[], None] | None] = [None]

        def _schedule_preview():
            """拖动中只用 480px 快速代理刷新；不再自动排 220ms 精修（以前会与 release 的精修互相打架 → 闪）。"""
            _cancel_pending_preview()
            def _run_fast_once():
                self._darkroom_render_job = None
                _render_preview(False, fast=True)
            # 25ms 合并快速连续滑条事件；松手时 on_release 的 1200 精修会作废这里未执行的任务。
            self._darkroom_render_job = self.after(25, _run_fast_once)

        def _select_filmstrip_idx(nxt: int):
            if not photos:
                return
            nxt = max(0, min(len(photos) - 1, nxt))
            if nxt == cur_idx_ref[0] and self._darkroom_custom_path is None:
                return
            # 切换前先保存当前照片的独立参数（仅当被修改过），绝不影响其他照片
            _persist_roll_params()
            if pick_mode[0] is not None:
                pick_mode[0] = None
                zoom_cv.set_cursor_override(None)
                if refresh_eyedropper_hook[0] is not None:
                    refresh_eyedropper_hook[0]()
            if crop_editing[0]:
                crop_editing[0] = False
                try:
                    zoom_cv.delete("crop_ui")
                except Exception:
                    pass
            self._darkroom_custom_path = None
            cur_idx_ref[0] = nxt
            cur_path_ref[0] = photos[nxt]
            self.selected_frame_no = nxt + 1
            self.selected_photo_path = photos[nxt]
            # 加载目标照片自己独立保存的参数（未调过则是干净默认 + 自动识别彩负/黑白负/正片）
            self._darkroom_params = _load_photo_params(photos[nxt])
            if sync_ui_hook[0] is not None:
                sync_ui_hook[0]()
            base_pil_cache[0] = None
            title_lbl.config(text=_fmt_darkroom_title(photos[nxt], nxt + 1))
            for idx_f, frm in enumerate(filmstrip_frames):
                if frm.winfo_exists():
                    frm.config(highlightbackground=(dk_accent if idx_f == nxt else dk_border), highlightthickness=(2 if idx_f == nxt else 1))
            _render_preview(reset_view=True)

        # 填充底部整卷胶片带（Filmstrip）
        if strip_inner is not None:
            starred_set = self.store.get_starred_photos()
            for idx_p, p_obj in enumerate(photos):
                frm = tk.Frame(
                    strip_inner, bg="#FFFFFF",
                    highlightbackground=(dk_accent if idx_p == cur_idx else dk_border),
                    highlightthickness=(2 if idx_p == cur_idx else 1),
                    padx=2, pady=2, cursor="hand2",
                )
                frm.pack(side="left", padx=3)
                filmstrip_frames.append(frm)
                try:
                    t_tk = self._get_cached_thumb(p_obj, 76, 52)
                    filmstrip_thumbs.append(t_tk)
                    img_l = tk.Label(frm, image=t_tk, bg="#E8EBF0", cursor="hand2")
                    img_l.pack()
                    img_l.bind("<Button-1>", lambda _e, i=idx_p: _select_filmstrip_idx(i))
                except Exception:
                    pass
                star_mark = " ★" if str(p_obj.resolve()).lower() in starred_set else ""
                num_l = tk.Label(frm, text=f"#{idx_p + 1:02d}{star_mark}", font=("Consolas", 7), bg="#FFFFFF", fg=("#D97706" if star_mark else dk_muted), cursor="hand2")
                num_l.pack()
                num_l.bind("<Button-1>", lambda _e, i=idx_p: _select_filmstrip_idx(i))
                frm.bind("<Button-1>", lambda _e, i=idx_p: _select_filmstrip_idx(i))
            strip_inner._keep_thumbs = filmstrip_thumbs

        # ---- 画布下方拟物胶囊快捷条按钮（与全局 ClassicPillButton 100% 统一质感）----
        bar_mid = tk.Frame(canvas_bar, bg=dk_bar)
        bar_mid.pack(side="left", fill="x", expand=True)
        cb_h = self._px(24)
        cb_f = self._font(8)

        def _rot_step(deg: float):
            self._darkroom_params.rotate_deg = (self._darkroom_params.rotate_deg + deg) % 360.0
            _render_preview(False)

        def _toggle_flip(axis: str):
            if axis == "h":
                self._darkroom_params.flip_h = not self._darkroom_params.flip_h
            else:
                self._darkroom_params.flip_v = not self._darkroom_params.flip_v
            _render_preview(False)

        for sym_t, fn_t in (("↺", lambda: _rot_step(-90.0)), ("↻", lambda: _rot_step(90.0)), ("⇆", lambda: _toggle_flip("h")), ("⇅", lambda: _toggle_flip("v"))):
            ClassicPillButton(bar_mid, text=sym_t, height=cb_h, width=self._px(28), radius=5, font=cb_f, parent_bg=dk_bar, command=fn_t).pack(side="left", padx=1)

        # ---- 2026-12-24 裁切：模式菜单 + 九宫格可拖裁切框 ----
        # 旧实现只有一个循环按钮，点一下只能自动中心裁到固定比例（用户反馈「几个模式固定裁切大小」）。
        # 现在：点「裁切」→ 选模式（不锁定 / 1:1 / 4:3 / 3:2 / 2:3 / 3:4）→ 显示裁切前整幅 + 九宫格框，
        # 可拖四角改大小（锁比例）、框内拖动位置、框外拉新框；点「完成裁切」才真正裁剪输出。
        crop_modes = ["free", "3:2", "4:3", "1:1", "2:3", "3:4"]
        crop_mode_names = {"free": "不锁定比例", "3:2": "3:2 横", "4:3": "4:3 横", "1:1": "1:1 方形", "2:3": "2:3 竖", "3:4": "3:4 竖"}
        crop_ratio_map = {"3:2": 1.5, "4:3": 4.0 / 3.0, "1:1": 1.0, "2:3": 2.0 / 3.0, "3:4": 0.75}
        crop_slot = tk.Frame(bar_mid, bg=dk_bar)
        crop_slot.pack(side="left", padx=2)

        def _crop_box_sorted():
            b = self._darkroom_params.crop_box
            if b is None:
                return (0.0, 0.0, 1.0, 1.0)
            x0, y0, x1, y1 = (float(v) for v in b)
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

        def _crop_canvas_rect():
            pil = zoom_cv._pil
            if pil is None:
                return None
            vw, vh = max(1, zoom_cv.winfo_width()), max(1, zoom_cv.winfo_height())
            sc = zoom_cv.current_scale()
            W, H = max(1, pil.width), max(1, pil.height)
            bx0, by0, bx1, by1 = _crop_box_sorted()
            sx0 = vw / 2.0 + (bx0 * W - zoom_cv._cx) * sc
            sy0 = vh / 2.0 + (by0 * H - zoom_cv._cy) * sc
            sx1 = vw / 2.0 + (bx1 * W - zoom_cv._cx) * sc
            sy1 = vh / 2.0 + (by1 * H - zoom_cv._cy) * sc
            return (sx0, sy0, sx1, sy1)

        def _crop_overlay_redraw():
            if not zoom_cv.winfo_exists():
                return
            zoom_cv.delete("crop_overlay")
            if not crop_editing[0]:
                return
            rect = _crop_canvas_rect()
            if rect is None:
                return
            sx0, sy0, sx1, sy1 = rect
            if sx1 < sx0:
                sx0, sx1 = sx1, sx0
            if sy1 < sy0:
                sy0, sy1 = sy1, sy0
            vw, vh = max(1, zoom_cv.winfo_width()), max(1, zoom_cv.winfo_height())
            lx, ly = max(0.0, min(float(vw), sx0)), max(0.0, min(float(vh), sy0))
            rx, ry = max(0.0, min(float(vw), sx1)), max(0.0, min(float(vh), sy1))
            if rx < lx:
                rx = lx
            if ry < ly:
                ry = ly
            # 框外暗化（50% 点阵，不用 alpha 也能清楚区分要保留的区域）
            def _shade(x0, y0, x1, y1):
                if x1 - x0 > 0.5 and y1 - y0 > 0.5:
                    zoom_cv.create_rectangle(x0, y0, x1, y1, fill="#000000", outline="",
                                             stipple="gray50", tags="crop_overlay")
            _shade(0, 0, vw, ly)
            _shade(0, ry, vw, vh)
            _shade(0, ly, lx, ry)
            _shade(rx, ly, vw, ry)
            if rx - lx > 4 and ry - ly > 4:
                # 九宫格三分构图线
                for frac in (1.0 / 3.0, 2.0 / 3.0):
                    gx = sx0 + (sx1 - sx0) * frac
                    gy = sy0 + (sy1 - sy0) * frac
                    zoom_cv.create_line(gx, sy0, gx, sy1, fill="#0F172A", width=1, tags="crop_overlay")
                    zoom_cv.create_line(gx, sy0, gx, sy1, fill="#FFFFFF", width=1, dash=(4, 4), tags="crop_overlay")
                    zoom_cv.create_line(sx0, gy, sx1, gy, fill="#0F172A", width=1, tags="crop_overlay")
                    zoom_cv.create_line(sx0, gy, sx1, gy, fill="#FFFFFF", width=1, dash=(4, 4), tags="crop_overlay")
                # 边框 + 四角拖拽手柄
                zoom_cv.create_rectangle(sx0, sy0, sx1, sy1, outline="#0F172A", width=3, tags="crop_overlay")
                zoom_cv.create_rectangle(sx0, sy0, sx1, sy1, outline="#FFFFFF", width=1, tags="crop_overlay")
                for cx_h, cy_h in ((sx0, sy0), (sx1, sy0), (sx0, sy1), (sx1, sy1)):
                    zoom_cv.create_rectangle(cx_h - 5, cy_h - 5, cx_h + 5, cy_h + 5,
                                             fill="#FFFFFF", outline="#0F172A", width=2, tags="crop_overlay")

        crop_overlay_refresh[0] = _crop_overlay_redraw

        def _build_crop_btn():
            for w in crop_slot.winfo_children():
                w.destroy()
            if crop_editing[0]:
                txt_c = "✓ 完成裁切"
                ClassicPillButton(crop_slot, text=txt_c, variant="blue", height=cb_h, radius=5,
                                  font=cb_f, parent_bg=dk_bar, command=_on_crop_button_click).pack()
            else:
                cur_c = self._darkroom_params.crop_aspect or "free"
                txt_c = f"裁切·{('自由' if cur_c == 'free' else cur_c)} ▾"
                ClassicPillButton(crop_slot, text=txt_c, height=cb_h, radius=5,
                                  font=cb_f, parent_bg=dk_bar, command=_on_crop_button_click).pack()

        def _crop_select_mode(mode_key):
            """选择裁切比例并进入九宫格编辑。保存旧 crop_box；在模式变化时把它调整为最大化且居中。"""
            self._darkroom_params.crop_aspect = mode_key
            if not crop_editing[0]:
                crop_editing[0] = True
            if self._darkroom_params.crop_box is None:
                self._darkroom_params.crop_box = (0.0, 0.0, 1.0, 1.0)
            # 关掉对比/原图/吸管，避免覆盖层和切图互抢
            compare_orig[0] = False
            split_compare[0] = False
            try:
                split_scale.pack_forget()
                _rebuild_compare_btns()
            except Exception:
                pass
            pick_mode[0] = None
            try:
                _refresh_eyedropper_pills()
            except Exception:
                pass
            crop_drag_state[0] = None
            _build_crop_btn()
            # 先切到「裁切前整幅（旋转/拉直之后）」再按当前整幅计算比例框
            _render_preview(True, fast=False)
            _fit_crop_box_to_aspect(mode_key)
            _crop_overlay_redraw()
            zoom_cv.config(cursor="crosshair")
            pick_hint_var.set("拖四角改大小 / 框内拖动位置 / 框外拉新框；点「完成裁切」应用")

        def _fit_crop_box_to_aspect(mode_key):
            pil = zoom_cv._pil
            if pil is None:
                return
            W, H = max(1, pil.width), max(1, pil.height)
            bx0, by0, bx1, by1 = _crop_box_sorted()
            R = crop_ratio_map.get(mode_key)
            if R is None:
                self._darkroom_params.crop_box = (round(bx0, 6), round(by0, 6), round(bx1, 6), round(by1, 6))
                return
            w, h = (bx1 - bx0) * W, (by1 - by0) * H
            if w <= 1 or h <= 1:
                w, h = float(W), float(H)
            if w / h > R:
                w = h * R
            else:
                h = w / R
            w, h = min(w, float(W)), min(h, float(H))
            cx = (bx0 + bx1) * W / 2.0
            cy = (by0 + by1) * H / 2.0
            px0 = min(max(0.0, cx - w / 2.0), max(0.0, W - w))
            py0 = min(max(0.0, cy - h / 2.0), max(0.0, H - h))
            self._darkroom_params.crop_box = (
                round(px0 / W, 6), round(py0 / H, 6),
                round(min(W, px0 + w) / W, 6), round(min(H, py0 + h) / H, 6),
            )

        def _finish_crop_edit():
            if not crop_editing[0]:
                return
            crop_editing[0] = False
            crop_drag_state[0] = None
            zoom_cv.delete("crop_overlay")
            zoom_cv.config(cursor="hand2")
            _build_crop_btn()
            _render_preview(True, fast=False)
            cur_c = self._darkroom_params.crop_aspect or "free"
            pick_hint_var.set(f"裁切已应用（{('自由' if cur_c == 'free' else cur_c)}）")

        def _clear_crop():
            self._darkroom_params.crop_aspect = "free"
            self._darkroom_params.crop_box = None
            if crop_editing[0]:
                crop_editing[0] = False
                crop_drag_state[0] = None
                zoom_cv.delete("crop_overlay")
                zoom_cv.config(cursor="hand2")
                _build_crop_btn()
            _render_preview(True, fast=False)

        def _open_crop_menu():
            cur_c = self._darkroom_params.crop_aspect or "free"
            menu = tk.Menu(self, tearoff=0)
            for mkey in crop_modes:
                mark = "✓ " if (cur_c == mkey) else "   "
                menu.add_command(label=f"{mark}{crop_mode_names[mkey]}", command=lambda k=mkey: _crop_select_mode(k))
            menu.add_separator()
            menu.add_command(label="重置裁切（恢复全图）", command=_clear_crop)
            menu.tk_popup(crop_slot.winfo_rootx(), crop_slot.winfo_rooty() + crop_slot.winfo_height())

        def _on_crop_button_click():
            if crop_editing[0]:
                _finish_crop_edit()
            else:
                _open_crop_menu()

        def _crop_hit_test(ex, ey):
            rect = _crop_canvas_rect()
            if rect is None:
                return None
            sx0, sy0, sx1, sy1 = rect
            tol = 12
            for nm, cx_h, cy_h in (("nw", sx0, sy0), ("ne", sx1, sy0), ("sw", sx0, sy1), ("se", sx1, sy1)):
                if abs(ex - cx_h) <= tol and abs(ey - cy_h) <= tol:
                    return nm
            if sx0 < ex < sx1 and sy0 < ey < sy1:
                return "move"
            return "new"

        def _on_crop_press(event):
            if not crop_editing[0] or zoom_cv._pil is None:
                return None
            zoom_cv._drag_last = None  # 裁切时暂停 ZoomPanCanvas 的左键平移
            kind = _crop_hit_test(event.x, event.y)
            if kind is None:
                return "break"
            pil = zoom_cv._pil
            ix, iy = _canvas_to_img_xy(event.x, event.y)
            px = min(1.0, max(0.0, ix / max(1, pil.width)))
            py = min(1.0, max(0.0, iy / max(1, pil.height)))
            bx0, by0, bx1, by1 = _crop_box_sorted()
            crop_drag_state[0] = {"kind": kind, "px0": px, "py0": py, "box": (bx0, by0, bx1, by1)}
            return "break"

        def _crop_update_from_drag(event):
            st = crop_drag_state[0]
            pil = zoom_cv._pil
            if st is None or pil is None:
                return False
            W, H = max(1, pil.width), max(1, pil.height)
            ix, iy = _canvas_to_img_xy(event.x, event.y)
            px = min(1.0, max(0.0, ix / W))
            py = min(1.0, max(0.0, iy / H))
            bx0, by0, bx1, by1 = st["box"]
            kind = st["kind"]
            asp = self._darkroom_params.crop_aspect or "free"
            R = crop_ratio_map.get(asp)
            k = (R * float(H) / float(W)) if R else None  # 归一化坐标下锁定的宽/高
            minw, minh = max(0.02, 18.0 / W), max(0.02, 18.0 / H)
            if kind == "move":
                w, h = bx1 - bx0, by1 - by0
                nx0 = min(max(0.0, bx0 + (px - st["px0"])), 1.0 - w)
                ny0 = min(max(0.0, by0 + (py - st["py0"])), 1.0 - h)
                nx1, ny1 = nx0 + w, ny0 + h
            elif kind == "new":
                ax, ay = st["px0"], st["py0"]
                w, h = abs(px - ax), abs(py - ay)
                if w < minw or h < minh:
                    return False
                if k:
                    if w / h > k:
                        w = h * k
                    else:
                        h = w / k
                w, h = min(w, 1.0), min(h, 1.0)
                nx0 = ax - w if px < ax else ax
                ny0 = ay - h if py < ay else ay
                nx0 = min(max(0.0, nx0), 1.0 - w)
                ny0 = min(max(0.0, ny0), 1.0 - h)
                nx1, ny1 = nx0 + w, ny0 + h
            else:
                # 四角：对角点固定为 anchor
                ax = bx1 if "w" in kind else bx0
                ay = by1 if "n" in kind else by0
                w, h = abs(px - ax), abs(py - ay)
                if w < minw or h < minh:
                    return False
                if k:
                    if w / h > k:
                        w = h * k
                    else:
                        h = w / k
                avail_w = ax if "w" in kind else 1.0 - ax
                avail_h = ay if "n" in kind else 1.0 - ay
                if w > avail_w:
                    w = avail_w
                    h = w / k if k else h
                if h > avail_h:
                    h = avail_h
                    w = h * k if k else w
                if w < minw or h < minh:
                    return False
                nx0 = ax - w if "w" in kind else ax
                ny0 = ay - h if "n" in kind else ay
                nx1, ny1 = nx0 + w, ny0 + h
            self._darkroom_params.crop_box = (round(nx0, 6), round(ny0, 6), round(nx1, 6), round(ny1, 6))
            return True

        def _on_crop_motion(event):
            if not crop_editing[0]:
                return None
            if crop_drag_state[0] is not None:
                if _crop_update_from_drag(event):
                    _crop_overlay_redraw()
                return "break"
            return "break"

        def _on_crop_release(_event):
            if not crop_editing[0]:
                return None
            if crop_drag_state[0] is not None:
                crop_drag_state[0] = None
                _crop_overlay_redraw()
                try:
                    _persist_roll_params()
                except Exception:
                    pass
            return "break"

        zoom_cv.bind("<Button-1>", _on_crop_press, add="+")
        zoom_cv.bind("<B1-Motion>", _on_crop_motion, add="+")
        zoom_cv.bind("<ButtonRelease-1>", _on_crop_release, add="+")
        # 供自动化冒烟/其它入口触发（正常交互走裁切按钮/菜单/九宫格）
        self._darkroom_crop_actions = {
            "select_mode": _crop_select_mode,
            "finish": _finish_crop_edit,
            "clear": _clear_crop,
            "overlay_redraw": _crop_overlay_redraw,
            "hit_test": _crop_hit_test,
            "canvas_rect": _crop_canvas_rect,
            "press": _on_crop_press,
            "motion": _on_crop_motion,
            "release": _on_crop_release,
        }
        _build_crop_btn()

        # 左右分屏对比开关 + 拟物冰蓝分割线微调滑块
        split_slot = tk.Frame(bar_mid, bg=dk_bar)
        split_slot.pack(side="left", padx=2)
        split_scale = ClassicParamSlider(
            bar_mid, from_=10.0, to=90.0, value=50.0, default_val=50.0, resolution=1.0, height=cb_h,
            command=lambda v: (split_ratio.__setitem__(0, float(v) / 100.0), _schedule_preview() if split_compare[0] else None),
            on_release=lambda _v: _render_preview(False) if split_compare[0] else None,
            parent_bg=dk_bar,
        )
        split_scale.configure(width=self._px(78))

        compare_slot = tk.Frame(bar_mid, bg=dk_bar)
        compare_slot.pack(side="left", padx=2)

        def _rebuild_compare_btns():
            for w in split_slot.winfo_children():
                w.destroy()
            ClassicPillButton(
                split_slot, text="◧ 前后对比", variant="blue" if split_compare[0] else "silver",
                height=cb_h, radius=5, font=cb_f, parent_bg=dk_bar, command=_toggle_split,
            ).pack()
            for w in compare_slot.winfo_children():
                w.destroy()
            ClassicPillButton(
                compare_slot, text="查看原图", variant="blue" if compare_orig[0] else "silver",
                height=cb_h, radius=5, font=cb_f, parent_bg=dk_bar, command=_toggle_compare,
            ).pack()

        def _toggle_split(_e=None):
            split_compare[0] = not split_compare[0]
            if split_compare[0]:
                compare_orig[0] = False
                split_scale.pack(side="left", padx=2, after=split_slot)
            else:
                split_scale.pack_forget()
            _rebuild_compare_btns()
            _render_preview(False)

        def _toggle_compare(_e=None):
            compare_orig[0] = not compare_orig[0]
            if compare_orig[0]:
                split_compare[0] = False
                split_scale.pack_forget()
            _rebuild_compare_btns()
            _render_preview(False)

        _rebuild_compare_btns()

        # ---- 右侧模块 1：拟物分段模式切换 + 拟物风格预设胶囊选择器 ----
        def _set_manual_film_mode(mode_val: str):
            p_now_m = cur_path_ref[0]
            if p_now_m is not None:
                try:
                    self._darkroom_manual_modes[str(p_now_m.resolve()).lower()] = mode_val
                except Exception:
                    pass
            if self._darkroom_params.film_mode == mode_val:
                return
            self._darkroom_params.film_mode = mode_val
            if mode_seg_bar_ref[0] is not None and mode_seg_bar_ref[0].winfo_exists():
                mode_seg_bar_ref[0].set_active_key(mode_val)
            if mode_val != "color_neg":
                pick_hint_var.set("")
            base_pil_cache[0] = None
            _render_preview(reset_view=False)

        mode_seg_bar = ClassicSegmentedBar(
            ctrl_inner,
            items=[
                ("color_neg", "彩色负片", None, self._darkroom_params.film_mode == "color_neg", lambda: _set_manual_film_mode("color_neg")),
                ("bw_neg", "黑白负片", None, self._darkroom_params.film_mode == "bw_neg", lambda: _set_manual_film_mode("bw_neg")),
                ("positive", "正片/常规", None, self._darkroom_params.film_mode == "positive", lambda: _set_manual_film_mode("positive")),
            ],
            height=self._px(27),
            radius=5,
            font=self._font(8),
            parent_bg=dk_panel,
        )
        mode_seg_bar.pack(fill="x", pady=(0, 6))
        mode_seg_bar_ref[0] = mode_seg_bar

        presets_file = DB_PATH.parent / "darkroom_custom_presets.json"
        preset_bar = tk.Frame(ctrl_inner, bg=dk_panel)
        preset_bar.pack(fill="x", pady=(0, 6))
        tk.Label(preset_bar, text="预设", font=self._font(8, "bold"), bg=dk_panel, fg="#634B45").pack(side="left", padx=(0, 5))

        builtin_preset_labels = [plbl for _pk, (plbl, _cfg) in DARKROOM_PRESETS.items()]
        custom_presets_now = load_custom_presets(presets_file)
        all_preset_names = builtin_preset_labels + [f"★ {cn}" for cn in custom_presets_now.keys()]
        cur_preset_name = getattr(self, "_darkroom_active_preset", builtin_preset_labels[0])
        if cur_preset_name not in all_preset_names:
            cur_preset_name = builtin_preset_labels[0]

        def _apply_preset_by_name(chosen: str):
            self._darkroom_active_preset = chosen
            for _pk, (plbl, cfg) in DARKROOM_PRESETS.items():
                if plbl == chosen:
                    for k_p, v_p in cfg.items():
                        setattr(self._darkroom_params, k_p, v_p)
                    if sync_ui_hook[0] is not None:
                        sync_ui_hook[0]()
                    _persist_roll_params(force=True)
                    _render_preview(False)
                    return
            c_all = load_custom_presets(presets_file)
            cname = chosen[2:] if chosen.startswith("★ ") else chosen
            if cname in c_all:
                p_new = DarkroomParams.from_dict(c_all[cname])
                p_new.crop_box = self._darkroom_params.crop_box
                p_new.crop_aspect = self._darkroom_params.crop_aspect
                p_new.rotate_deg = self._darkroom_params.rotate_deg
                p_new.flip_h = self._darkroom_params.flip_h
                p_new.flip_v = self._darkroom_params.flip_v
                self._darkroom_params = p_new
                if sync_ui_hook[0] is not None:
                    sync_ui_hook[0]()
                _persist_roll_params(force=True)
                _render_preview(False)

        def _save_preset_quick():
            from tkinter import simpledialog
            name = simpledialog.askstring("保存为预设", "输入预设名称（例如：Portra400 日光暖调）：", parent=self)
            if name and name.strip():
                save_custom_preset(presets_file, name.strip(), self._darkroom_params)
                self._darkroom_active_preset = f"★ {name.strip()}"
                self._render_darkroom_tab()

        def _open_presets_menu():
            menu = tk.Menu(self, tearoff=0)
            for _pk, (plbl, _cfg) in DARKROOM_PRESETS.items():
                mark = "✓ " if plbl == cur_preset_name else "   "
                menu.add_command(label=f"{mark}{plbl}", command=lambda n=plbl: _apply_preset_by_name(n))
            custom = load_custom_presets(presets_file)
            if custom:
                menu.add_separator()
                for cname in custom.keys():
                    full_cn = f"★ {cname}"
                    mark = "✓ " if full_cn == cur_preset_name else "   "
                    menu.add_command(label=f"{mark}{full_cn}", command=lambda n=full_cn: _apply_preset_by_name(n))
            menu.add_separator()
            menu.add_command(label="＋ 新建预设...", command=_save_preset_quick)
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

        short_pn = cur_preset_name if len(cur_preset_name) <= 13 else (cur_preset_name[:12] + "…")
        ClassicPillButton(
            preset_bar, text=f"{short_pn}  ▾", variant="silver",
            height=self._px(24), radius=5, font=self._font(8), parent_bg=dk_panel, command=_open_presets_menu,
        ).pack(side="left", fill="x", expand=True)
        ClassicPillButton(
            preset_bar, text="＋存预设", variant="silver",
            height=self._px(24), radius=5, font=self._font(8), parent_bg=dk_panel, command=_save_preset_quick,
        ).pack(side="right", padx=(4, 0))

        # ---- 右侧吸管点击采样 & 框选中间画面逻辑（PS 45° 吸管图标 + 原生吸管光标）----
        eyedropper_slots: dict[str, tuple[tk.Frame, str, Callable[[], None], bool]] = {}
        _init_hint = ""
        if self._darkroom_params.neutral_rgb is not None or self._darkroom_params.base_rgb is not None:
            _parts_h = []
            if self._darkroom_params.base_rgb is not None:
                _b = self._darkroom_params.base_rgb
                _parts_h.append(f"片基({int(_b[0])},{int(_b[1])},{int(_b[2])})")
            if self._darkroom_params.neutral_rgb is not None:
                _n = self._darkroom_params.neutral_rgb
                _parts_h.append(f"灰点({int(_n[0])},{int(_n[1])},{int(_n[2])})")
            _init_hint = f"已锁定手动吸管：{' / '.join(_parts_h)}（点「重置」恢复自动）"
        pick_hint_var = tk.StringVar(value=_init_hint)
        box_drag_start: list[tuple[int, int] | None] = [None]
        box_rect_id: list[int | None] = [None]

        def _refresh_eyedropper_pills():
            for k_m, (slot_f, lbl_t, cb_fn, use_ed_icon) in eyedropper_slots.items():
                if not slot_f.winfo_exists():
                    continue
                for w in slot_f.winfo_children():
                    w.destroy()
                is_act = (pick_mode[0] == k_m)
                ic_ed = make_eyedropper_icon(self._px(14), active=is_act) if use_ed_icon else None
                ClassicPillButton(
                    slot_f, text=lbl_t, icon=ic_ed, variant="blue" if is_act else "silver",
                    height=self._px(22), radius=5, font=self._font(8), parent_bg=dk_panel, command=cb_fn,
                ).pack()

        refresh_eyedropper_hook[0] = _refresh_eyedropper_pills

        def _canvas_to_img_xy(ex: int, ey: int) -> tuple[float, float]:
            vw, vh = max(1, zoom_cv.winfo_width()), max(1, zoom_cv.winfo_height())
            sc = zoom_cv.current_scale()
            ix = zoom_cv._cx + (ex - vw / 2.0) / max(0.01, sc)
            iy = zoom_cv._cy + (ey - vh / 2.0) / max(0.01, sc)
            return ix, iy

        def _set_pick_mode(mode_name: str):
            pick_mode[0] = None if pick_mode[0] == mode_name else mode_name
            _refresh_eyedropper_pills()
            if pick_mode[0] == "base":
                compare_orig[0] = True
                split_compare[0] = False
                _rebuild_compare_btns()
                zoom_cv.set_cursor_override(get_eyedropper_cursor_spec())
                pick_hint_var.set("吸管已激活：点击底片原图中的片基/暗场区域")
                _render_preview(False)
            elif pick_mode[0] == "neutral":
                compare_orig[0] = False
                _rebuild_compare_btns()
                zoom_cv.set_cursor_override(get_eyedropper_cursor_spec())
                pick_hint_var.set("白平衡吸管已激活：点击画面中的中性灰/白墙区域")
                _render_preview(False)
            elif pick_mode[0] == "frame_box":
                compare_orig[0] = False
                _rebuild_compare_btns()
                zoom_cv.set_cursor_override("crosshair")
                pick_hint_var.set("手动重框已激活：在左侧画布拖拽框选中间照片")
                _render_preview(False)
            else:
                zoom_cv.set_cursor_override(None)
                pick_hint_var.set("")

        def _on_canvas_right_cancel(_event):
            if pick_mode[0] is not None:
                pick_mode[0] = None
                compare_orig[0] = False
                _rebuild_compare_btns()
                zoom_cv.set_cursor_override(None)
                _refresh_eyedropper_pills()
                pick_hint_var.set("")
                _render_preview(False)
                return "break"

        def _on_canvas_click_sample(event):
            if pick_mode[0] is None or base_pil_cache[0] is None:
                return
            if pick_mode[0] == "frame_box":
                box_drag_start[0] = (event.x, event.y)
                if box_rect_id[0] is not None:
                    zoom_cv.delete(box_rect_id[0])
                box_rect_id[0] = zoom_cv.create_rectangle(event.x, event.y, event.x, event.y, outline="#F59E0B", width=2, dash=(5, 3))
                return "break"
            ix_f, iy_f = _canvas_to_img_xy(event.x, event.y)
            ix, iy = int(round(ix_f)), int(round(iy_f))
            rgb = sample_film_base_from_point(base_pil_cache[0], ix, iy)
            if pick_mode[0] == "base":
                self._darkroom_params.base_rgb = rgb
                compare_orig[0] = False
                _rebuild_compare_btns()
                pick_hint_var.set(f"已吸取片基 RGB ({int(rgb[0])},{int(rgb[1])},{int(rgb[2])})")
            elif pick_mode[0] == "neutral":
                self._darkroom_params.neutral_rgb = rgb
                pick_hint_var.set(f"已吸取白平衡 ({int(rgb[0])},{int(rgb[1])},{int(rgb[2])})")
            pick_mode[0] = None
            zoom_cv.set_cursor_override(None)
            _refresh_eyedropper_pills()
            _render_preview(False)

        def _on_canvas_drag_box(event):
            if pick_mode[0] != "frame_box" or box_drag_start[0] is None or box_rect_id[0] is None:
                return
            sx, sy = box_drag_start[0]
            zoom_cv.coords(box_rect_id[0], sx, sy, event.x, event.y)
            return "break"

        def _on_canvas_release_box(event):
            if pick_mode[0] != "frame_box" or box_drag_start[0] is None or base_pil_cache[0] is None:
                return
            sx, sy = box_drag_start[0]
            box_drag_start[0] = None
            if box_rect_id[0] is not None:
                zoom_cv.delete(box_rect_id[0])
                box_rect_id[0] = None
            if abs(event.x - sx) < 12 or abs(event.y - sy) < 12:
                return
            x0, y0 = _canvas_to_img_xy(sx, sy)
            x1, y1 = _canvas_to_img_xy(event.x, event.y)
            iw, ih = max(1, base_pil_cache[0].width), max(1, base_pil_cache[0].height)
            nx0 = max(0.0, min(1.0, min(x0, x1) / iw))
            ny0 = max(0.0, min(1.0, min(y0, y1) / ih))
            nx1 = max(0.0, min(1.0, max(x0, x1) / iw))
            ny1 = max(0.0, min(1.0, max(y0, y1) / ih))
            if nx1 - nx0 > 0.05 and ny1 - ny0 > 0.05:
                self._darkroom_params.analysis_box = (round(nx0, 4), round(ny0, 4), round(nx1, 4), round(ny1, 4))
                pick_hint_var.set("已手动更新画幅统计区")
            pick_mode[0] = None
            zoom_cv.set_cursor_override(None)
            _refresh_eyedropper_pills()
            _render_preview(False)

        zoom_cv.bind("<Button-1>", _on_canvas_click_sample, add="+")
        zoom_cv.bind("<B1-Motion>", _on_canvas_drag_box, add="+")
        zoom_cv.bind("<ButtonRelease-1>", _on_canvas_release_box, add="+")
        zoom_cv.bind("<Button-3>", _on_canvas_right_cancel, add="+")

        tk.Label(ctrl_inner, textvariable=pick_hint_var, font=self._font(7), bg=dk_panel, fg="#B45309", anchor="w").pack(fill="x", pady=(0, 2))

        slider_widgets: dict[str, tuple[ClassicParamSlider, tk.Label, str]] = {}
        default_params_ref = DarkroomParams()

        def _section_header(title_txt: str, eyedropper_key: str | None = None, eyedropper_tip: str = "吸管", auto_cmd=None, auto_txt: str = "自动"):
            tk.Frame(ctrl_inner, bg="#E2E6EC", height=1).pack(fill="x", pady=(6, 5))
            hdr = tk.Frame(ctrl_inner, bg=dk_panel)
            hdr.pack(fill="x", pady=(0, 4))
            if auto_cmd is not None:
                ClassicPillButton(hdr, text=auto_txt, height=self._px(22), radius=5, font=self._font(8), parent_bg=dk_panel, command=auto_cmd).pack(side="right", padx=(4, 0))
            if eyedropper_key is not None:
                eslot = tk.Frame(hdr, bg=dk_panel)
                eslot.pack(side="right")
                eyedropper_slots[eyedropper_key] = (eslot, eyedropper_tip, lambda ek=eyedropper_key: _set_pick_mode(ek), True)
                _refresh_eyedropper_pills()
            tk.Label(hdr, text=title_txt, font=self._font(8, "bold"), bg=dk_panel, fg="#634B45", anchor="w").pack(side="left", fill="x", expand=True)

        def _add_slider(attr: str, lbl_t: str, lo_v: float, hi_v: float, step_v: float, fmt: str = "{:.0f}", lbl_fg: str = dk_fg):
            row_s = tk.Frame(ctrl_inner, bg=dk_panel)
            row_s.pack(fill="x", pady=1)
            cur_val = float(getattr(self._darkroom_params, attr))
            def_val = float(getattr(default_params_ref, attr))
            tk.Label(row_s, text=lbl_t, font=self._font(8), bg=dk_panel, fg=lbl_fg, width=10, anchor="w").pack(side="left")
            val_lbl = tk.Label(row_s, text=fmt.format(cur_val), font=("Consolas", self._pt(8)), bg=dk_panel, fg=dk_accent, width=6, anchor="e")
            val_lbl.pack(side="right")

            def _on_sc(fv: float, a=attr, vl=val_lbl, fm=fmt):
                setattr(self._darkroom_params, a, fv)
                vl.config(text=fm.format(fv))
                _schedule_preview()

            def _on_sc_rel(_fv: float):
                _render_preview(False, fast=False)

            sc = ClassicParamSlider(
                row_s, from_=lo_v, to=hi_v, value=cur_val, default_val=def_val, resolution=step_v,
                height=self._px(21), command=_on_sc, on_release=_on_sc_rel, parent_bg=dk_panel,
            )
            sc.pack(side="left", fill="x", expand=True, padx=4)
            slider_widgets[attr] = (sc, val_lbl, fmt)

        def _sync_slider_ui(attr: str, val: float):
            setattr(self._darkroom_params, attr, val)
            if attr in slider_widgets:
                sc_w, vl, fm = slider_widgets[attr]
                sc_w.set_value(val)
                vl.config(text=fm.format(val))

        # ---- 分组 A：色调（自动识别画幅 + 拟物吸管 + 拟物开关「保留白齿孔」）----
        def _auto_tone():
            self._darkroom_params.base_rgb = None
            self._darkroom_params.analysis_box = None
            _sync_slider_ui("dmax", 2.0)
            _sync_slider_ui("contrast", 6.0)
            _sync_slider_ui("pivot", 0.50)
            pick_hint_var.set("已恢复自动画幅与片基估算")
            _render_preview(False)

        _section_header("色调", eyedropper_key="base", eyedropper_tip="吸取片基", auto_cmd=_auto_tone)
        frame_row = tk.Frame(ctrl_inner, bg=dk_panel)
        frame_row.pack(fill="x", pady=(0, 4))
        fb_slot = tk.Frame(frame_row, bg=dk_panel)
        fb_slot.pack(side="left")
        eyedropper_slots["frame_box"] = (fb_slot, "▣ 手动重框", lambda: _set_pick_mode("frame_box"), False)
        _refresh_eyedropper_pills()

        keep_sp_var = tk.BooleanVar(value=bool(self._darkroom_params.keep_sprockets))
        ClassicCheckToggle(
            frame_row, text="保留白齿孔", variable=keep_sp_var,
            command=lambda: (setattr(self._darkroom_params, "keep_sprockets", bool(keep_sp_var.get())), _render_preview(False)),
            font=self._font(8), fg=dk_fg, parent_bg=dk_panel,
        ).pack(side="right")

        _add_slider("dmax", "白色色阶", 0.8, 3.5, 0.02, "{:.2f}")
        _add_slider("contrast", "对比度", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("pivot", "中灰平衡", 0.15, 0.85, 0.01, "{:.2f}")

        # ---- 分组 B：白平衡与原色（PS/LR 标准术语）----
        def _auto_chan_exp():
            if base_pil_cache[0] is None:
                return
            er, eg, eb = auto_estimate_channel_exposure(base_pil_cache[0], self._darkroom_params)
            self._darkroom_params.neutral_rgb = None
            _sync_slider_ui("exp_r", er)
            _sync_slider_ui("exp_g", eg)
            _sync_slider_ui("exp_b", eb)
            pick_hint_var.set(f"自动白平衡：R{er:+.2f} G{eg:+.2f} B{eb:+.2f}")
            _render_preview(False)

        _section_header("白平衡与原色", eyedropper_key="neutral", eyedropper_tip="白平衡", auto_cmd=_auto_chan_exp)
        _add_slider("exp_r", "红原色", -1.0, 1.0, 0.01, "{:+.2f}", lbl_fg="#C81E1E")
        _add_slider("exp_g", "绿原色", -1.0, 1.0, 0.01, "{:+.2f}", lbl_fg="#15803D")
        _add_slider("exp_b", "蓝原色", -1.0, 1.0, 0.01, "{:+.2f}", lbl_fg="#1D4ED8")

        # ---- 分组 C：通道校准（Gamma）----
        def _auto_chan_gamma():
            _sync_slider_ui("gamma_r", 1.0)
            _sync_slider_ui("gamma_g", 1.0)
            _sync_slider_ui("gamma_b", 1.0)
            _render_preview(False)

        _section_header("通道校准", auto_cmd=_auto_chan_gamma, auto_txt="复位")
        _add_slider("gamma_r", "红通道伽马", 0.50, 1.80, 0.01, "{:.2f}", lbl_fg="#C81E1E")
        _add_slider("gamma_g", "绿通道伽马", 0.50, 1.80, 0.01, "{:.2f}", lbl_fg="#15803D")
        _add_slider("gamma_b", "蓝通道伽马", 0.50, 1.80, 0.01, "{:.2f}", lbl_fg="#1D4ED8")

        # ---- 分组 D：基础调整与变换（PS/LR 标准术语）----
        _section_header("基础调整与变换")
        _add_slider("exposure", "曝光度", -2.0, 2.0, 0.05, "{:+.2f}")
        _add_slider("highlights", "高光", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("shadows", "阴影", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("temperature", "色温", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("tint", "色调", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("saturation", "饱和度", -50.0, 50.0, 1.0, "{:+.0f}")
        _add_slider("rotate_deg", "旋转角度", -5.0, 5.0, 0.1, "{:+.1f}°")
        _add_slider("border_trim_pct", "裁剪黑边", 0.0, 25.0, 1.0, "{:.0f}%")

        auto_lvl_var = tk.BooleanVar(value=bool(self._darkroom_params.auto_levels))
        ClassicCheckToggle(
            ctrl_inner, text="自动色阶（严重偏色老片再开）", variable=auto_lvl_var,
            command=lambda: (setattr(self._darkroom_params, "auto_levels", bool(auto_lvl_var.get())), _render_preview(False)),
            font=self._font(8), fg=dk_muted, parent_bg=dk_panel,
        ).pack(anchor="w", pady=(6, 6))

        # ---- 右侧底栏固定 4 键（拟物胶囊按钮：预设 / 拷贝设置 / 粘贴设置 / 复位）----
        def _sync_all_ui_from_params():
            """切图 / 粘贴 / 复位时原地同步全部暗房控件，零重建零闪烁。"""
            if mode_seg_bar_ref[0] is not None and mode_seg_bar_ref[0].winfo_exists():
                mode_seg_bar_ref[0].set_active_key(self._darkroom_params.film_mode)
            for attr_k, (sc_w, vl, fm) in slider_widgets.items():
                try:
                    v_now = float(getattr(self._darkroom_params, attr_k))
                    sc_w.set_value(v_now)
                    vl.config(text=fm.format(v_now))
                except Exception:
                    pass
            try:
                keep_sp_var.set(bool(self._darkroom_params.keep_sprockets))
                auto_lvl_var.set(bool(self._darkroom_params.auto_levels))
            except Exception:
                pass
            try:
                _rebuild_crop_btns()
            except Exception:
                pass
            if self._darkroom_params.neutral_rgb is not None or self._darkroom_params.base_rgb is not None:
                _ps = []
                if self._darkroom_params.base_rgb is not None:
                    _b = self._darkroom_params.base_rgb
                    _ps.append(f"片基({int(_b[0])},{int(_b[1])},{int(_b[2])})")
                if self._darkroom_params.neutral_rgb is not None:
                    _n = self._darkroom_params.neutral_rgb
                    _ps.append(f"灰点({int(_n[0])},{int(_n[1])},{int(_n[2])})")
                pick_hint_var.set(f"已锁定手动吸管：{' / '.join(_ps)}（点「复位」恢复自动）")
            elif self._darkroom_params.analysis_box is None and self._darkroom_params.film_mode == "color_neg":
                pick_hint_var.set("已自动识别曝光画幅（无需手动框选）")
            else:
                pick_hint_var.set("")

        sync_ui_hook[0] = _sync_all_ui_from_params

        def _copy_params():
            self._darkroom_clipboard = self._darkroom_params.to_dict()
            pick_hint_var.set("已拷贝当前照片暗房设置（切到目标照片点「粘贴设置」生效）")

        def _paste_params():
            clip = getattr(self, "_darkroom_clipboard", None)
            if not clip:
                pick_hint_var.set("暂无已拷贝设置，请先点「拷贝设置」")
                return
            # 粘贴时保留目标照片自身的裁切框/旋转/翻转（只同步色彩、曝光与去色罩参数），避免把横图裁切套到竖图
            pasted = DarkroomParams.from_dict(clip)
            pasted.crop_box = self._darkroom_params.crop_box
            pasted.crop_aspect = self._darkroom_params.crop_aspect
            pasted.rotate_deg = self._darkroom_params.rotate_deg
            pasted.flip_h = self._darkroom_params.flip_h
            pasted.flip_v = self._darkroom_params.flip_v
            self._darkroom_params = pasted
            _sync_all_ui_from_params()
            _persist_roll_params(force=True)
            pick_hint_var.set("已将拷贝的调色参数粘贴到当前照片")
            _render_preview(False)

        def _reset_all():
            p_now_r = cur_path_ref[0]
            if p_now_r is not None and p_now_r.exists():
                try:
                    self._darkroom_manual_modes.pop(str(p_now_r.resolve()).lower(), None)
                    self.store.set_setting(_photo_param_key(p_now_r), "")
                except Exception:
                    pass
                self._darkroom_params = DarkroomParams(film_mode=_detect_mode_cached(p_now_r))
            else:
                self._darkroom_params = DarkroomParams()
            _sync_all_ui_from_params()
            base_pil_cache[0] = None
            _render_preview(reset_view=True)

        for col_f, (ftxt, fcmd) in enumerate([
            ("预设", _open_presets_menu),
            ("拷贝设置", _copy_params),
            ("粘贴设置", _paste_params),
            ("复位", _reset_all),
        ]):
            fb = ClassicPillButton(ctrl_footer, text=ftxt, height=self._px(25), radius=5, font=self._font(8), parent_bg=dk_bar, command=fcmd)
            fb.grid(row=0, column=col_f, sticky="ew", padx=2)
            ctrl_footer.columnconfigure(col_f, weight=1)

        # ---- 顶栏右侧导出按钮（后台线程 + 实时进度条 + 支持中途取消，彻底杜绝界面卡死未响应）----
        def _run_async_export(targets: list[Path], out_dir: Path, title_txt: str, is_batch: bool):
            import time
            # 主线程先按单张独立快照每张照片的参数（绝不把当前照片的吸管/裁切硬套到整卷，也避免后台线程读 SQLite）
            _persist_roll_params()
            params_snap = DarkroomParams.from_dict(self._darkroom_params.to_dict())
            per_photo_params: dict[Path, DarkroomParams] = {}
            if is_batch:
                cur_p_res = cur_path_ref[0].resolve() if (cur_path_ref[0] is not None and cur_path_ref[0].exists()) else None
                for t_p in targets:
                    if cur_p_res is not None and t_p.resolve() == cur_p_res:
                        per_photo_params[t_p] = params_snap
                    else:
                        per_photo_params[t_p] = _load_photo_params(t_p)
            cancel_flag = [False]
            t_start = time.monotonic()

            dlg = tk.Toplevel(self)
            dlg.title(title_txt)
            dlg.configure(bg=s.bg)
            dlg.transient(self)
            dlg.grab_set()
            dlg.resizable(False, False)
            dlg.geometry(f"{self._px(440)}x{self._px(178)}")
            self.update_idletasks()
            gx = self.winfo_rootx() + max(20, (self.winfo_width() - self._px(440)) // 2)
            gy = self.winfo_rooty() + max(20, (self.winfo_height() - self._px(178)) // 2)
            dlg.geometry(f"+{gx}+{gy}")

            outer_p, card_p = make_classic_card(dlg, s, padx=16, pady=14)
            outer_p.pack(fill="both", expand=True, padx=12, pady=12)

            status_var = tk.StringVar(value=f"正在准备冲洗共 {len(targets)} 张高清底片...")
            tk.Label(card_p, text=title_txt, font=self._font(10, "bold"), bg=s.surface, fg="#634B45", anchor="w").pack(fill="x")
            tk.Label(card_p, textvariable=status_var, font=self._font(8), bg=s.surface, fg=s.text, anchor="w").pack(fill="x", pady=(6, 8))

            pb_mode = "determinate" if len(targets) > 1 else "indeterminate"
            pb = ClassicProgressBar(card_p, height=self._px(18), maximum=max(1, len(targets)), mode=pb_mode, parent_bg=s.surface)
            pb.pack(fill="x", pady=(0, 8))
            if pb_mode == "indeterminate":
                pb.start(35)

            foot_p = tk.Frame(card_p, bg=s.surface)
            foot_p.pack(fill="x")
            timer_lbl = tk.Label(foot_p, text="已耗时 0s", font=("Consolas", self._pt(8)), bg=s.surface, fg=s.muted)
            timer_lbl.pack(side="left")

            def _do_cancel():
                cancel_flag[0] = True
                status_var.set("正在取消，等待当前照片安全结束...")

            ClassicPillButton(foot_p, text="取消导出", variant="silver", height=self._px(25), radius=5, font=self._font(8), parent_bg=s.surface, command=_do_cancel).pack(side="right")
            dlg.protocol("WM_DELETE_WINDOW", _do_cancel)

            done_flag = [False]

            def _tick_timer():
                if done_flag[0] or not dlg.winfo_exists():
                    return
                elapsed = int(time.monotonic() - t_start)
                timer_lbl.config(text=f"已耗时 {elapsed}s")
                dlg.after(500, _tick_timer)

            dlg.after(500, _tick_timer)

            def _on_prog(cur_i: int, tot_i: int, msg: str):
                def _ui():
                    if not dlg.winfo_exists():
                        return
                    status_var.set(msg)
                    if pb_mode == "determinate":
                        pb.set_value(cur_i)
                self._post_ui(_ui)

            def _worker():
                try:
                    outs = batch_develop_photos(
                        targets, params_snap, out_dir,
                        on_progress=_on_prog,
                        cancel_check=lambda: cancel_flag[0],
                        params_resolver=(lambda p_i: per_photo_params.get(p_i, params_snap)) if is_batch else None,
                    )
                    err = None
                except Exception as exc:
                    outs = []
                    err = str(exc)

                def _finish():
                    done_flag[0] = True
                    try:
                        if pb_mode == "indeterminate":
                            pb.stop()
                        if dlg.winfo_exists():
                            dlg.destroy()
                    except Exception:
                        pass
                    if err:
                        messagebox.showerror("导出失败", f"去色罩导出失败：\n{err}")
                        return
                    if cancel_flag[0]:
                        messagebox.showinfo("已取消导出", f"导出已中止，已保存 {len(outs)} 张至：\n{out_dir}")
                        return
                    if not outs:
                        messagebox.showinfo("提示", "未生成输出文件。")
                        return
                    if is_batch:
                        add_album = messagebox.askyesno(
                            "整卷冲洗完成",
                            f"已成功输出 {len(outs)} 张正片至：\n{out_dir}\n\n是否立即将该正片目录导入为新相册？",
                        )
                        if add_album:
                            self.store.import_local_photo_folders(out_dir)
                            self._refresh_view()
                    else:
                        open_dir = messagebox.askyesno(
                            "导出完成",
                            f"已非破坏性冲洗并导出正片至：\n{outs[0]}\n\n是否立即打开输出文件夹？",
                        )
                        if open_dir:
                            os.startfile(str(out_dir))

                self._post_ui(_finish)

            threading.Thread(target=_worker, daemon=True).start()

        def _export_single():
            p_now = cur_path_ref[0]
            if not p_now or not p_now.exists():
                messagebox.showinfo("提示", "请先选择一张底片或照片。")
                return
            out_dir = p_now.parent / "developed"
            _run_async_export([p_now], out_dir, f"导出正片 · {p_now.name}", is_batch=False)

        def _export_roll_batch():
            if not photos:
                messagebox.showinfo("提示", "当前卷尚未关联本地底片文件夹。")
                return
            out_dir = photos[0].parent / "developed"
            ok = messagebox.askyesno(
                "整卷批量冲洗",
                f"将按当前设置把本卷共 {len(photos)} 张底片非破坏性输出到：\n{out_dir}\n\n（原底片绝不被修改）是否开始？",
            )
            if not ok:
                return
            _run_async_export(list(photos), out_dir, f"整卷批量冲洗 ({len(photos)} 张)", is_batch=True)

        ClassicPillButton(exp_grp, text="导出当前正片", variant="blue", height=self._px(26), radius=5, font=self._font(8, "bold"), parent_bg=dk_bar, command=_export_single).pack(side="left", padx=3)
        ClassicPillButton(exp_grp, text=f"批量导出 ({len(photos)}张)", variant="silver", height=self._px(26), radius=5, font=self._font(8), parent_bg=dk_bar, command=_export_roll_batch).pack(side="left", padx=2)

        _render_preview(reset_view=True)

    def _darkroom_open_single_file(self):
        p = filedialog.askopenfilename(
            title="选择翻拍底片或照片（支持 JPG/PNG/TIFF/WEBP 及 ORF/FFF/3FR/DNG/CR2/CR3/NEF/ARW/RAF/RW2）",
            filetypes=[
                ("图像与相机 RAW", "*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.webp;*.orf;*.fff;*.3fr;*.dng;*.cr2;*.cr3;*.nef;*.nrw;*.arw;*.sr2;*.raf;*.rw2;*.pef;*.srw;*.iiq;*.x3f"),
                ("相机 RAW 文件", "*.orf;*.fff;*.3fr;*.dng;*.cr2;*.cr3;*.nef;*.nrw;*.arw;*.sr2;*.raf;*.rw2;*.pef;*.srw;*.iiq;*.x3f"),
                ("所有文件", "*.*"),
            ],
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
        gps_cam = str(rec.get("camera") or "").strip()
        if gps_cam == "待匹配相机":
            gps_cam = ""
        gps_sub_parts = ([f"相机：{gps_cam}"] if gps_cam else []) + [
            f"已标记 GPS：{gps_cnt} / {total_frames} 张",
            "单击定位 · 双击编辑 · 右键地图拾取",
        ]
        tk.Label(col, text="  ·  ".join(gps_sub_parts), font=self._font(8), bg=s.bg, fg=s.muted, anchor="w").pack(anchor="w")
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
        for cid, cname, cw in [("frame", "序号", 48), ("photo", "对应成片", 112), ("lat", "纬度", 82), ("lon", "经度", 82), ("time", "时间", 88), ("note", "备注", 100)]:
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

        # 右半：内置轨迹地图（优先 Edge WebView2 + 本地 Leaflet GPU 60fps 丝滑渲染；无 WebView2 环境自动回退本地底图）
        map_outer, map_box = make_classic_card(split, s, padx=6, pady=6)
        split.add(map_outer, minsize=380)

        webview_map: WebViewMapWidget | None = None
        map_widget = None
        offline_cv = None
        map_bar = tk.Frame(map_box, bg=s.surface)
        map_bar.pack(fill="x", pady=(0, 6))
        map_bar.columnconfigure(0, weight=1)
        map_title_var = tk.StringVar(value="轨迹地图")
        tk.Label(map_bar, textvariable=map_title_var, font=self._font(8, "bold"), bg=s.surface, fg="#634B45", anchor="w").grid(row=0, column=0, sticky="ew", padx=(0, 6))

        tile_sources = {
            "gaode": ("高德", "https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}"),
            "sat": ("卫星", "https://webst01.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}"),
            "osm": ("OSM", "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"),
            "offline": ("本地世界", None),
        }
        saved_tile = self.store.get_setting("map_tile_source", "")
        cur_tile = [saved_tile if saved_tile in tile_sources else "gaode"]

        map_stage = tk.Frame(map_box, bg=s.surface)
        map_stage.pack(fill="both", expand=True)

        def _pick_coord_for_selected_xy(lat: float, lon: float):
            rid = self._record_remote_id(rec)
            if rid is None:
                return
            fno = self.selected_frame_no or 1
            self.store.set_frame_gps(rid, fno, float(lat), float(lon), camera=str(rec.get("camera") or ""))
            self._refresh_view()

        def _select_frame_from_map(fno: int):
            if tree.winfo_exists() and tree.exists(str(fno)):
                tree.selection_set(str(fno))
                tree.see(str(fno))
            _on_sel(from_map=True)

        use_wv2 = is_webview2_available()

        def _mount_map(mode_key: str):
            nonlocal webview_map, map_widget, offline_cv
            if use_wv2 and webview_map is not None and webview_map.winfo_exists():
                map_title_var.set(f"轨迹地图（{tile_sources[mode_key][0]} · GPU 60fps · 右键拾取坐标）")
                webview_map.set_layer(mode_key)
                return

            for ch in map_stage.winfo_children():
                ch.destroy()
            webview_map = None
            map_widget = None
            offline_cv = None
            self._active_map_widget = None

            if use_wv2:
                try:
                    map_title_var.set(f"轨迹地图（{tile_sources[mode_key][0]} · GPU 60fps · 右键拾取坐标）")
                    webview_map = WebViewMapWidget(
                        map_stage,
                        source=mode_key,
                        gps_points=gps_points,
                        selected_fno=self.selected_frame_no,
                        on_select_frame=lambda fno: self._post_ui(lambda f=fno: _select_frame_from_map(f)),
                        on_pick_coord=lambda la, lo: self._post_ui(lambda a=la, b=lo: _pick_coord_for_selected_xy(a, b)),
                        lang=self.ui_lang,
                    )
                    webview_map.pack(fill="both", expand=True)
                    self._active_map_widget = webview_map
                    return
                except Exception:
                    webview_map = None

            if mode_key == "offline":
                map_title_var.set("轨迹地图（本地世界底图 · 0ms 离线交互）")
                offline_cv = OfflineVectorMapCanvas(
                    map_stage,
                    gps_points=gps_points,
                    selected_fno=self.selected_frame_no,
                    on_select_frame=_select_frame_from_map,
                    on_pick_coord=_pick_coord_for_selected_xy,
                    font_fn=self._font,
                    px_fn=self._px,
                )
                offline_cv.pack(fill="both", expand=True)
                self._active_map_widget = offline_cv
                return

            map_title_var.set(f"轨迹地图（{tile_sources[mode_key][0]} · 右键拾取坐标）")
            try:
                import tkintermapview

                map_widget = tkintermapview.TkinterMapView(map_stage, corner_radius=4, max_zoom=18)
                map_widget.pack(fill="both", expand=True)
                map_widget.set_tile_server(tile_sources[mode_key][1], max_zoom=18)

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

                map_widget.add_right_click_menu_command(
                    label="将此坐标设为当前照片 GPS",
                    command=lambda coords: _pick_coord_for_selected_xy(coords[0], coords[1]),
                    pass_coords=True,
                )
                self._active_map_widget = map_widget
            except Exception as exc:
                self._active_map_widget = None
                tk.Label(
                    map_stage,
                    text=f"在线地图初始化失败（可切回「本地世界」或点底部「地图」在浏览器打开）：\n{exc}",
                    font=self._font(9),
                    bg=s.surface,
                    fg=s.muted,
                    justify="center",
                ).pack(expand=True)

        tile_grp = tk.Frame(map_bar, bg=s.surface)
        tile_grp.grid(row=0, column=1, sticky="e")

        def _render_tile_buttons():
            for ch in tile_grp.winfo_children():
                ch.destroy()
            for tk_k, (tk_lbl, _) in tile_sources.items():
                ClassicPillButton(
                    tile_grp, text=tk_lbl, height=self._px(23), radius=5, font=self._font(8),
                    variant=("blue" if cur_tile[0] == tk_k else "silver"),
                    parent_bg=s.surface, command=lambda k=tk_k: _switch_tile(k),
                ).pack(side="left", padx=2)

        def _switch_tile(key_t: str):
            cur_tile[0] = key_t
            self.store.set_setting("map_tile_source", key_t)
            _render_tile_buttons()
            _mount_map(key_t)

        _render_tile_buttons()
        _mount_map(cur_tile[0])

        def _edit_sel(_e=None):
            sel = tree.selection()
            if sel:
                fno = int(sel[0])
                self.selected_frame_no = fno
                self._edit_single_frame_gps_dialog(rec, fno, exif_by_frame.get(fno))

        def _on_sel(_e=None, from_map: bool = False):
            sel = tree.selection()
            if sel:
                fno = int(sel[0])
                self.selected_frame_no = fno
                fm = exif_by_frame.get(fno)
                p = photos[fno - 1] if fno <= len(photos) else None
                self._update_blue_bar_and_tray(rec, fno, p, fm, frame_map.get(fno, []))
                if webview_map is not None and webview_map.winfo_exists():
                    if not from_map:
                        webview_map.select_frame(fno, fly=True)
                elif offline_cv is not None and offline_cv.winfo_exists():
                    offline_cv.set_selected_frame(fno, center_on_pin=True)
                elif map_widget is not None and fm and fm.get("latitude") is not None and fm.get("longitude") is not None:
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
        ic = self.assets.get_classic_icon("film_stock", self._px(30))
        if ic:
            self._ui_refs.append(ic)
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"在库胶卷总览（共 {len(films)} 卷）", font=self._font(13, "bold", family="Georgia"), bg=s.bg, fg=s.text).pack(side="left")

        if not films:
            tk.Label(wrap, text="暂无在库胶卷", font=self._font(10), bg=s.bg, fg=s.muted).pack(expand=True)
            return

        # 按 (型号, 画幅, 位置) 合并为清晰的拟物胶卷卡片，每张左侧展示自制矢量胶卷盒封面
        grouped: dict[tuple[str, str, str], dict] = {}
        for f in films:
            fn = str(f.get("name") or "").strip()
            fmt = str(f.get("format") or "135").strip()
            loc = str(f.get("location") or "—").strip()
            gkey = (fn, fmt, loc)
            if gkey not in grouped:
                grouped[gkey] = {
                    "name": fn,
                    "format": fmt,
                    "location": loc,
                    "count": 0,
                    "min_expiry": f.get("expiryDateMillis"),
                    "price": f.get("purchasePrice"),
                    "notes": [],
                }
            g = grouped[gkey]
            g["count"] += 1
            exp = f.get("expiryDateMillis")
            if exp and (not g["min_expiry"] or exp < g["min_expiry"]):
                g["min_expiry"] = exp
            if g["price"] is None and f.get("purchasePrice") is not None:
                g["price"] = f.get("purchasePrice")
            nt = str(f.get("note") or "").strip()
            if nt and nt not in g["notes"]:
                g["notes"].append(nt)

        st_cv = tk.Canvas(wrap, bg=s.bg, highlightthickness=0, bd=0)
        st_sb = ClassicScrollbar(wrap, command=st_cv.yview, width=self._px(15), parent_bg=s.bg)
        list_host = tk.Frame(st_cv, bg=s.bg)
        st_win = st_cv.create_window((0, 0), window=list_host, anchor="nw")
        list_host.bind("<Configure>", lambda _e: st_cv.configure(scrollregion=st_cv.bbox("all")))
        st_cv.bind("<Configure>", lambda e: st_cv.itemconfig(st_win, width=e.width))
        st_cv.configure(yscrollcommand=st_sb.set)
        st_cv.pack(side="left", fill="both", expand=True)
        st_sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(st_cv)

        for g in sorted(grouped.values(), key=lambda x: (x["min_expiry"] or 9e18, x["name"].lower())):
            outer, card = make_classic_card(list_host, s, padx=self._px(12), pady=self._px(9))
            outer.pack(fill="x", pady=self._px(4))

            cover_ic = self.assets.get_film_icon(g["name"], self._px(44)) or self.assets.get_classic_icon("film_stock", self._px(36))
            if cover_ic is not None:
                self._ui_refs.append(cover_ic)
                tk.Label(card, image=cover_ic, bg=s.surface).pack(side="left", padx=(0, self._px(12)))

            # 右侧醒目卷数徽章
            cnt_txt = f"× {g['count']} 卷"
            tk.Label(
                card, text=cnt_txt, font=self._font(9, "bold"),
                bg="#EDF4FB", fg="#25648B", padx=self._px(10), pady=self._px(4),
                highlightbackground="#C3D7EA", highlightthickness=1,
            ).pack(side="right", padx=(self._px(10), 0))

            info = tk.Frame(card, bg=s.surface)
            info.pack(side="left", fill="x", expand=True)

            row1 = tk.Frame(info, bg=s.surface)
            row1.pack(fill="x")
            tk.Label(row1, text=g["name"], font=self._font(11, "bold"), bg=s.surface, fg=s.text, anchor="w").pack(side="left")
            tk.Label(
                row1, text=g["format"], font=self._font(7, "bold"),
                bg="#F1F3F6", fg="#4B5563", padx=self._px(6), pady=self._px(1),
                highlightbackground="#D1D5DB", highlightthickness=1,
            ).pack(side="left", padx=(self._px(8), 0))
            meta = self.assets.resolve_film_meta(g["name"])
            if meta:
                cat_txt = str(meta.get("category") or "").strip()
                iso_txt = str(meta.get("iso") or "").strip()
                parts_m = [tx(cat_txt) if cat_txt else ""] + ([f"ISO {iso_txt}"] if iso_txt else [])
                badge_m = " · ".join(p for p in parts_m if p)
                if badge_m:
                    tk.Label(row1, text=badge_m, font=self._font(8), bg=s.surface, fg=s.muted).pack(side="left", padx=(self._px(8), 0))

            price_str = f"¥{g['price']}" if g["price"] is not None else "—"
            sub_parts = [f"存放位置: {g['location']}", f"有效期至: {fmt_date(g['min_expiry'])}", f"单价: {price_str}"]
            if g["notes"]:
                sub_parts.append(" / ".join(g["notes"]))
            tk.Label(info, text="   ·   ".join(sub_parts), font=self._font(8), bg=s.surface, fg=s.muted, anchor="w").pack(fill="x", pady=(self._px(3), 0))

    def _render_cameras_tab(self):
        s = self.skin
        cams = self.store.get_cameras()
        wrap = tk.Frame(self.stage_host, bg=s.bg, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        hdr = tk.Frame(wrap, bg=s.bg)
        hdr.pack(fill="x", pady=(0, 10))
        ic = self.assets.get_classic_icon("camera", self._px(30))
        if ic:
            self._ui_refs.append(ic)
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"我的相机库（共 {len(cams)} 台）", font=self._font(13, "bold", family="Georgia"), bg=s.bg, fg=s.text).pack(side="left")

        for cam in cams:
            outer, card = make_classic_card(wrap, s, padx=14, pady=10)
            outer.pack(fill="x", pady=4)
            ck = self.assets.resolve_cam_logo_key(cam.get("name"), explicit_key=cam.get("logoKey"))
            logo = self.assets.get_cam_logo(ck, self._px(24)) if ck else None
            if logo:
                self._ui_refs.append(logo)
                tk.Label(card, image=logo, bg=s.surface).pack(side="left", padx=(0, 12))
            tk.Label(card, text=f"{cam['name']}   [{cam['format']}]", font=self._font(11, "bold"), bg=s.surface, fg=s.text).pack(side="left")
            if cam.get("note"):
                tk.Label(card, text=f"·  {cam['note']}", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left", padx=10)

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
        tk.Label(hdr, text="局域网 Wi-Fi 扫码自动同步（免注册、不经云端）", font=self._font(11, "bold"), bg=s.surface, fg=s.text).pack(side="left")
        tk.Label(hdr, text=f"上次同步：{self._format_last_sync_time()}", font=self._font(8, "bold"), bg="#EDF4FB", fg="#25648B", padx=8, pady=2).pack(side="right")
        tk.Label(lan_card, text="开启后，用手机「不胶虑 → 设置 → 局域网扫码同步」或系统相机一扫下方二维码，即可自动双向合并胶卷库存、相机、装拍记录与逐张 GPS。", font=self._font(8), bg=s.surface, fg=s.muted).pack(anchor="w", pady=(0, 10))

        lan_row = tk.Frame(lan_card, bg=s.surface)
        lan_row.pack(fill="x")
        running = self.lan_server.is_running
        ClassicPillButton(
            lan_row, text="停止局域网服务" if running else "启动局域网扫码同步",
            variant="silver" if running else "green", height=self._px(30), radius=7, font=self._font(9, "bold"), parent_bg=s.surface, command=self._toggle_lan_sync,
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
                    "3. 自动合并胶卷库存、相机库、装拍记录与全部逐张 GPS 坐标\n"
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
        dlg.withdraw()
        dlg.title(f"底片页自动对齐 — {rec.get('filmName', '')}")
        dlg.configure(bg=s.bg)
        dlg.transient(self)

        state: dict = {
            "sheet_path": None,
            "matches": [],
            "thumbs": [],
            "swap_idx": None,
            "busy": False,
        }

        top_outer, top_card = make_classic_card(dlg, s, padx=12, pady=10)
        top_outer.pack(fill="x", padx=12, pady=(10, 6))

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
                _update_grid_preview()

        ClassicPillButton(r1, text="选择整页底片照", variant="blue", height=28, radius=6, parent_bg=s.surface, command=_pick_sheet).pack(side="left")
        tk.Label(r1, textvariable=sheet_lbl_var, font=self._font(9), bg=s.surface, fg=s.text, anchor="w").pack(side="left", fill="x", expand=True, padx=10)

        r2 = tk.Frame(top_card, bg=s.surface)
        r2.pack(fill="x", pady=(8, 0))
        rows_var = tk.IntVar(value=6)
        cols_var = tk.IntVar(value=6)
        margin_var = tk.DoubleVar(value=2.0)
        mode_map = {"彩负反相": "color_neg", "黑白负片": "bw_neg", "正片/印样": "positive"}
        mode_var = tk.StringVar(value="彩负反相")
        row_ord_map = {"从上到下": "top_to_bottom", "从下到上": "bottom_to_top"}
        row_ord_var = tk.StringVar(value="从上到下")
        col_ord_map = {"从左到右": "left_to_right", "从右到左": "right_to_left"}
        col_ord_var = tk.StringVar(value="从左到右")

        tk.Label(r2, text="行:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        tk.Spinbox(r2, from_=1, to=12, width=3, textvariable=rows_var, font=self._font(9), command=lambda: _update_grid_preview()).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="列:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        tk.Spinbox(r2, from_=1, to=12, width=3, textvariable=cols_var, font=self._font(9), command=lambda: _update_grid_preview()).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="留白%:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        tk.Spinbox(r2, from_=0, to=20, increment=1, width=3, textvariable=margin_var, font=self._font(9), command=lambda: _update_grid_preview()).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="类型:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=mode_var, values=list(mode_map.keys()), state="readonly", width=9).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="行序:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=row_ord_var, values=list(row_ord_map.keys()), state="readonly", width=7).pack(side="left", padx=(2, 6))
        tk.Label(r2, text="列序:", font=self._font(9), bg=s.surface, fg=s.muted).pack(side="left")
        ttk.Combobox(r2, textvariable=col_ord_var, values=list(col_ord_map.keys()), state="readonly", width=7).pack(side="left", padx=(2, 8))

        status_var = tk.StringVar(value=f"当前相册共 {len(photos)} 张照片。选择整页底片照可实时预览绿色网格切分框，再点「开始智能对齐」。")

        # 中部：左可视化网格框预览 + 右滚动匹配校对表
        body_wrap = tk.Frame(dlg, bg=s.bg)
        body_wrap.pack(fill="both", expand=True, padx=12, pady=4)

        grid_prev_card = tk.Frame(body_wrap, bg="#181B20", width=270, highlightbackground=s.border, highlightthickness=1)
        grid_prev_card.pack(side="left", fill="y", padx=(0, 8))
        grid_prev_card.pack_propagate(False)
        tk.Label(grid_prev_card, text="可视化切分网格预览", font=self._font(8, "bold"), bg="#181B20", fg="#E6EAF0", pady=6).pack(fill="x")
        grid_prev_lbl = tk.Label(grid_prev_card, text="选择底片照后\n在此实时预览\n绿框切分区域", font=self._font(8), bg="#181B20", fg="#94A0B2", justify="center")
        grid_prev_lbl.pack(fill="both", expand=True, padx=6, pady=6)

        def _update_grid_preview():
            sp = state.get("sheet_path")
            if not sp or not Path(sp).exists():
                return
            try:
                mg = float(margin_var.get())
                ov = render_contact_sheet_grid_overlay(
                    Path(sp), rows=max(1, int(rows_var.get())), cols=max(1, int(cols_var.get())),
                    margin_left_pct=mg, margin_right_pct=mg, margin_top_pct=mg, margin_bottom_pct=mg, max_side=250,
                )
                ov_tk = ImageTk.PhotoImage(ov)
                state["grid_ov_tk"] = ov_tk
                grid_prev_lbl.config(image=ov_tk, text="")
            except Exception:
                pass

        cv = tk.Canvas(body_wrap, bg="#FFFFFF", highlightthickness=1, highlightbackground=s.border)
        sb = ClassicScrollbar(body_wrap, command=cv.yview, width=self._px(15), parent_bg=s.bg)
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
                ClassicPillButton(rf, text=swap_txt, height=24, radius=5, parent_bg=row_bg, command=lambda i=idx: _toggle_swap(i)).pack(side="right", padx=(4, 0))
                if item.photo_path is not None:
                    def _mark_blank(i=idx):
                        matches[i].photo_path = None
                        matches[i].score = 0.0
                        status_var.set(f"已将 #{i + 1:02d} 标为空位/跳过（不影响其余顺序对齐）。")
                        _render_matches()
                    ClassicPillButton(rf, text="空位跳过", height=24, radius=5, parent_bg=row_bg, command=_mark_blank).pack(side="right", padx=(4, 0))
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
                        self._post_ui(lambda a=cur, b=tot: status_var.set(f"正在比对第 {a}/{b} 张冲扫照片（测试 8 种方向）...") if dlg.winfo_exists() else None)
                    matches = match_photos_to_sheet(cells, photos, progress_cb=_prog)
                    def _done():
                        if not dlg.winfo_exists():
                            return
                        state["busy"] = False
                        state["matches"] = matches
                        state["swap_idx"] = None
                        matched_cnt = sum(1 for m in matches if m.photo_path is not None)
                        status_var.set(f"匹配完成：{matched_cnt}/{len(photos)} 张已按底片页对齐（点击「交换」可手动微调）。")
                        _render_matches()
                    self._post_ui(_done)
                except Exception as exc:
                    err_s = str(exc)
                    self._post_ui(lambda: (state.__setitem__("busy", False), status_var.set(f"对齐失败：{err_s}"), messagebox.showerror("对齐失败", err_s, parent=dlg)) if dlg.winfo_exists() else None)

            threading.Thread(target=_worker, daemon=True).start()

        ClassicPillButton(r2, text="开始智能对齐", variant="blue", height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.surface, command=_run_align).pack(side="right")

        # 底部操作条
        foot = tk.Frame(dlg, bg=s.bg)
        foot.pack(fill="x", padx=12, pady=(6, 10))
        tk.Label(foot, textvariable=status_var, font=self._font(9), bg=s.bg, fg=s.muted, anchor="w").pack(side="left", fill="x", expand=True)

        def _apply_order():
            matches: list[SheetMatchItem] = state["matches"]
            ordered = [m.photo_path.name for m in matches if m.photo_path is not None]
            frame_map_out = {m.frame_no: m.photo_path.name for m in matches if m.photo_path is not None}
            skipped_cnt = sum(1 for m in matches if m.photo_path is None)
            if not ordered:
                messagebox.showwarning("暂无结果", "请先运行「开始智能对齐」。", parent=dlg)
                return
            save_album_frame_order(album_dir, ordered, frame_map=frame_map_out)
            extra = (
                f"\n\n提示：本次包含 {skipped_cnt} 个空位占位，已按显式序号映射保存；如需让其他看图软件也严格保留空号，建议同时点击「导出重命名副本」。"
                if skipped_cnt > 0
                else ""
            )
            messagebox.showinfo(
                "已应用底片顺序",
                f"已将 {len(ordered)} 张照片的顺序写入 {ORDER_FILE_NAME}（未修改原文件名）。\n相册缩略图、逐张拍摄笔记与 GPS 坐标现已按新顺序自动对齐！{extra}",
                parent=dlg,
            )
            dlg.destroy()
            self._refresh_view()

        def _reset_order():
            removed = clear_album_frame_order(album_dir)
            messagebox.showinfo("已还原", "已清除自定义底片对齐排序，恢复按文件名自然排序。" if removed else "当前未启用自定义排序。", parent=dlg)
            dlg.destroy()
            self._refresh_view()

        def _export_renamed():
            matches: list[SheetMatchItem] = state["matches"]
            pairs = [(m.frame_no, m.photo_path) for m in matches if m.photo_path is not None]
            if not pairs:
                messagebox.showwarning("暂无结果", "请先运行「开始智能对齐」。", parent=dlg)
                return
            out_dir = album_dir / "aligned_ordered"
            outs = export_ordered_copies(pairs, out_dir)
            messagebox.showinfo("导出成功", f"已按真实底片序号非破坏性导出 {len(outs)} 张重命名副本至：\n{out_dir}", parent=dlg)

        ClassicPillButton(foot, text="还原默认顺序", height=self._px(30), radius=6, font=self._font(9), parent_bg=s.bg, command=_reset_order).pack(side="right", padx=(6, 0))
        ClassicPillButton(foot, text="导出重命名副本", variant="silver", height=self._px(30), radius=6, font=self._font(9), parent_bg=s.bg, command=_export_renamed).pack(side="right", padx=(6, 0))
        ClassicPillButton(foot, text="应用排序到相册", variant="blue", height=self._px(30), radius=6, font=self._font(9, "bold"), parent_bg=s.bg, command=_apply_order).pack(side="right", padx=(6, 0))
        self._center_dialog(dlg, min_w=1040, min_h=720)

    def _action_export_contact_sheet_current(self):
        rec = self._current_record()
        if not rec:
            return
        d = self.store.resolve_album_dir(rec.get("albumRelPath"))
        ps = list_roll_photos(d) if d else []
        if not ps:
            messagebox.showinfo("提示", "当前卷尚未关联本地成片文件夹。")
            return
        self._export_contact_sheet_dialog(rec, ps)

    def _export_contact_sheet_dialog(self, rec: dict, photos: list[Path]):
        """导出整卷高清 35mm 齿孔接触印样大图（暗房黑底 / 浅色白底 · 实时预览 + 竖图横排 + 负片去色罩 + 文件名开关）。"""
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"导出 35mm 接触印样 — {rec.get('filmName', '')}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"导出 35mm 接触印样 — {rec.get('filmName', '')}",
            subtitle="实时预览 35mm 齿孔接触印样，支持竖图自动横排与负片去色罩",
            icon_name="roll_folder",
        )

        theme_var = tk.StringVar(value="dark")
        cols_var = tk.IntVar(value=6)
        show_fn_var = tk.BooleanVar(value=True)
        auto_rot_var = tk.BooleanVar(value=True)
        auto_inv_var = tk.BooleanVar(value=False)
        date_txt = fmt_date(rec.get("loadedDateMillis"))

        # 顶部参数控制栏（全部采用统一拟物分段条与勾选框，告别 Win95 原生圆点）
        ctrl = tk.Frame(card, bg="#F8F9FB", highlightbackground="#E0E4EA", highlightthickness=1, padx=self._px(14), pady=self._px(10))
        ctrl.pack(fill="x", pady=(0, 12))

        r1 = tk.Frame(ctrl, bg="#F8F9FB")
        r1.pack(fill="x", pady=(0, 8))
        tk.Label(r1, text="风格主题：", font=self._font(9, "bold"), bg="#F8F9FB", fg="#3A4452").pack(side="left", padx=(0, 6))
        theme_slot = tk.Frame(r1, bg="#F8F9FB")
        theme_slot.pack(side="left", padx=(0, 18))

        def _render_theme_seg():
            for ch in theme_slot.winfo_children():
                ch.destroy()
            ClassicSegmentedBar(
                theme_slot,
                items=[
                    ("dark", "暗房黑底", None, theme_var.get() == "dark", lambda: (theme_var.set("dark"), _render_theme_seg(), _schedule_preview(10))),
                    ("light", "浅色白底", None, theme_var.get() == "light", lambda: (theme_var.set("light"), _render_theme_seg(), _schedule_preview(10))),
                ],
                height=self._px(26), radius=5, font=self._font(8), parent_bg="#F8F9FB",
            ).pack(side="left")

        _render_theme_seg()

        tk.Label(r1, text="竖图摆放：", font=self._font(9, "bold"), bg="#F8F9FB", fg="#3A4452").pack(side="left", padx=(0, 6))
        rot_slot = tk.Frame(r1, bg="#F8F9FB")
        rot_slot.pack(side="left", padx=(0, 18))

        def _render_rot_seg():
            for ch in rot_slot.winfo_children():
                ch.destroy()
            ClassicSegmentedBar(
                rot_slot,
                items=[
                    ("rot", "竖图横排（35mm 铺满）", None, bool(auto_rot_var.get()), lambda: (auto_rot_var.set(True), _render_rot_seg(), _schedule_preview(10))),
                    ("keep", "竖图保持竖放", None, not bool(auto_rot_var.get()), lambda: (auto_rot_var.set(False), _render_rot_seg(), _schedule_preview(10))),
                ],
                height=self._px(26), radius=5, font=self._font(8), parent_bg="#F8F9FB",
            ).pack(side="left")

        _render_rot_seg()

        tk.Label(r1, text="每行张数：", font=self._font(9, "bold"), bg="#F8F9FB", fg="#3A4452").pack(side="left", padx=(0, 4))
        sp_cols = tk.Spinbox(
            r1, from_=2, to=8, width=3, textvariable=cols_var, font=self._font(9),
            command=lambda: _schedule_preview(80),
        )
        sp_cols.pack(side="left")
        sp_cols.bind("<Return>", lambda _e: _schedule_preview(20))
        sp_cols.bind("<FocusOut>", lambda _e: _schedule_preview(20))

        r2 = tk.Frame(ctrl, bg="#F8F9FB")
        r2.pack(fill="x")
        ClassicCheckToggle(
            r2,
            text="显示文件名（取消勾选后仅保留 01A 底片编号）",
            variable=show_fn_var,
            font=self._font(9),
            parent_bg="#F8F9FB",
            command=lambda: _schedule_preview(10),
        ).pack(side="left", padx=(0, 20))
        ClassicCheckToggle(
            r2,
            text="负片自动去色罩（翻拍底片直接出正片印样）",
            variable=auto_inv_var,
            font=self._font(9),
            parent_bg="#F8F9FB",
            command=lambda: _schedule_preview(10),
        ).pack(side="left")

        # 中央实时预览画布（经典凹陷框 + 自动等比缩放居中显示）
        pv_outer, pv_inner = make_classic_sunken_pane(card, inner_bg="#1C1E22")
        pv_outer.pack(fill="both", expand=True)
        pv_canvas = tk.Canvas(pv_inner, bg="#1C1E22", highlightthickness=0, bd=0)
        pv_canvas.pack(fill="both", expand=True)

        pv_state: dict = {"gen": 0, "after_id": None, "pil": None, "tk_img": None}
        info_var = tk.StringVar(value=f"共 {len(photos)} 张 · 正在生成实时预览…")

        def _draw_fitted_preview():
            if not dlg.winfo_exists():
                return
            pil_img = pv_state.get("pil")
            cw = max(120, pv_canvas.winfo_width())
            ch = max(120, pv_canvas.winfo_height())
            pv_canvas.delete("all")
            if pil_img is None:
                pv_canvas.create_text(
                    cw // 2, ch // 2,
                    text="正在渲染接触印样实时预览…",
                    fill="#C8CDD5",
                    font=self._font(10),
                )
                return
            iw, ih = pil_img.size
            pad_xy = 16
            ratio = min((cw - pad_xy * 2) / max(1, iw), (ch - pad_xy * 2) / max(1, ih))
            tw = max(1, int(iw * ratio))
            th = max(1, int(ih * ratio))
            disp = pil_img.resize((tw, th), Image.Resampling.LANCZOS)
            tk_img = ImageTk.PhotoImage(disp)
            pv_state["tk_img"] = tk_img
            pv_canvas.create_image(cw // 2, ch // 2, image=tk_img, anchor="center")

        def _render_preview_now():
            pv_state["after_id"] = None
            if not dlg.winfo_exists():
                return
            pv_state["gen"] += 1
            my_gen = pv_state["gen"]
            try:
                cur_cols = max(2, min(8, int(cols_var.get())))
            except Exception:
                cur_cols = 6
            cur_theme = theme_var.get()
            cur_show_fn = bool(show_fn_var.get())
            cur_auto_rot = bool(auto_rot_var.get())
            cur_auto_inv = bool(auto_inv_var.get())
            theme_lbl = "暗房黑底" if cur_theme != "light" else "浅色白底"
            fn_lbl = "显示文件名" if cur_show_fn else "仅编号"
            rot_lbl = "竖图横排" if cur_auto_rot else "竖图竖放"
            info_var.set(f"正在渲染预览（共 {len(photos)} 张 · {cur_cols} 列 · {theme_lbl} · {fn_lbl}）…")

            def _worker():
                try:
                    img = render_contact_sheet_image(
                        rec, photos,
                        theme=cur_theme,
                        cols=cur_cols,
                        date_text=date_txt,
                        show_filename=cur_show_fn,
                        scale=0.38,
                        auto_rotate_portrait=cur_auto_rot,
                        auto_invert_negative=cur_auto_inv,
                    )
                    def _done():
                        if not dlg.winfo_exists() or pv_state["gen"] != my_gen:
                            return
                        pv_state["pil"] = img
                        info_var.set(f"实时预览 · 共 {len(photos)} 张 · 每行 {cur_cols} 张 · {theme_lbl} · {fn_lbl} · {rot_lbl}")
                        _draw_fitted_preview()
                    self._post_ui(_done)
                except Exception as exc:
                    def _fail():
                        if not dlg.winfo_exists() or pv_state["gen"] != my_gen:
                            return
                        info_var.set(f"预览渲染失败：{exc}")
                    self._post_ui(_fail)

            threading.Thread(target=_worker, daemon=True).start()

        def _schedule_preview(delay_ms: int = 40):
            if pv_state["after_id"] is not None:
                try:
                    dlg.after_cancel(pv_state["after_id"])
                except Exception:
                    pass
            pv_state["after_id"] = dlg.after(delay_ms, _render_preview_now)

        pv_canvas.bind("<Configure>", lambda _e: _draw_fitted_preview())

        # 底部状态与操作按钮
        tk.Label(foot, textvariable=info_var, font=self._font(8), bg="#F5F7FA", fg="#5D6876", anchor="w").pack(side="left", fill="x", expand=True)

        def _do_export():
            out_p = filedialog.asksaveasfilename(
                parent=dlg, title="保存高清接触印样大图", defaultextension=".jpg",
                initialfile=f"{rec.get('filmName', 'RollEase')}_ContactSheet.jpg",
                filetypes=[("JPEG 图像", "*.jpg")],
            )
            if not out_p:
                return
            try:
                cur_cols = max(2, min(8, int(cols_var.get())))
            except Exception:
                cur_cols = 6
            export_contact_sheet_poster(
                rec, photos, Path(out_p),
                theme=theme_var.get(),
                cols=cur_cols,
                date_text=date_txt,
                show_filename=bool(show_fn_var.get()),
                auto_rotate_portrait=bool(auto_rot_var.get()),
                auto_invert_negative=bool(auto_inv_var.get()),
            )
            messagebox.showinfo("导出成功", f"已生成高清 35mm 接触印样：\n{out_p}", parent=dlg)
            dlg.destroy()

        ClassicPillButton(foot, text="导出高清接触印样", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_do_export).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))

        self._center_dialog(dlg, min_w=960, min_h=700)
        _schedule_preview(30)

    def _action_export_exif_cards_current(self):
        rec = self._current_record()
        if not rec:
            return
        d = self.store.resolve_album_dir(rec.get("albumRelPath"))
        ps = list_roll_photos(d) if d else []
        if not ps:
            messagebox.showinfo("提示", "当前卷尚未关联本地成片文件夹。")
            return
        self._export_exif_cards_dialog(rec, ps)

    def _export_exif_cards_dialog(self, rec: dict, photos: list[Path]):
        """导出精选照片或整卷的「底部留白 EXIF 参数白边卡」。"""
        starred_set = self.store.get_starred_photos()
        starred_pairs = [(i + 1, p) for i, p in enumerate(photos) if str(p.resolve()).lower() in starred_set]
        if starred_pairs:
            only_starred = messagebox.askyesno(
                "导出 EXIF 参数白边卡",
                f"当前卷已标星 {len(starred_pairs)} 张精选照片。\n\n点「是」仅导出这 {len(starred_pairs)} 张精选白边卡；\n点「否」导出整卷全部 {len(photos)} 张白边卡。",
            )
            targets = starred_pairs if only_starred else [(i + 1, p) for i, p in enumerate(photos)]
        else:
            targets = [(i + 1, p) for i, p in enumerate(photos)]

        out_dir = photos[0].parent / "exif_cards"
        frame_map, _ = parse_notes_by_frame(rec.get("shootNote"))
        exif_by_frame = {int(e["frame"]): e for e in self.store.get_frame_exif_for_record(rec)}
        outs = []
        for fno, pp in targets:
            specs = extract_frame_shooting_specs(frame_map.get(fno, []), exif_by_frame.get(fno))
            dst = out_dir / f"{fno:02d}_{pp.stem}_card.jpg"
            outs.append(export_exif_border_card(pp, rec, fno, specs, dst))
        messagebox.showinfo("导出完成", f"已生成 {len(outs)} 张 EXIF 参数白边分享卡至：\n{out_dir}")

    def _action_edit_current_frame_note(self):
        rec = self._current_record()
        if not rec:
            return
        self._edit_frame_note_dialog(rec, self.selected_frame_no or 1)

    def _edit_frame_note_dialog(self, rec: dict, frame_no: int):
        """桌面端就地编辑单帧拍摄参数（焦段/光圈/快门/ISO/笔记），保存后可反向同步回手机。"""
        s = self.skin
        frame_map, _ = parse_notes_by_frame(rec.get("shootNote"))
        specs = extract_frame_shooting_specs(frame_map.get(frame_no, []), None)

        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"编辑第 #{frame_no:02d} 张拍摄参数与笔记 — {rec.get('filmName', '')}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"编辑第 #{frame_no:02d} 张拍摄参数与笔记 — {rec.get('filmName', '')}",
            subtitle="保存后支持局域网同步回手机「不胶虑」",
            icon_name="exif",
        )

        ents: dict[str, tk.Entry] = {}
        for k, lbl, val in [
            ("focal", "镜头焦段 (如 50mm)", specs.get("focal") or ""),
            ("aperture", "光圈 (如 f/2)", specs.get("aperture") or ""),
            ("shutter", "快门 (如 1/500s)", specs.get("shutter") or ""),
            ("iso", "ISO (如 400)", specs.get("iso") or ""),
            ("note", "文字笔记", specs.get("note") or ""),
        ]:
            row = tk.Frame(card, bg="#FFFFFF")
            row.pack(fill="x", pady=5)
            tk.Label(row, text=lbl, width=18, anchor="w", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(side="left", padx=(0, 8))
            box, ent = self._make_styled_entry(row, font=self._font(9))
            ent.insert(0, val)
            box.pack(side="left", fill="x", expand=True)
            ents[k] = ent

        def _save_fn():
            self.store.upsert_frame_note_line(
                rec["syncId"], frame_no,
                focal=ents["focal"].get(), aperture=ents["aperture"].get(),
                shutter=ents["shutter"].get(), iso=ents["iso"].get(),
                note_text=ents["note"].get(),
            )
            dlg.destroy()
            self._refresh_view()

        ClassicPillButton(foot, text="保存照片笔记（同步回手机）", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_save_fn).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=560, min_h=430)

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
                f"已无损合并（按 syncId Last-Write-Wins）：\n胶卷 {summary['in_stock']} 卷 · 相机 {summary['cameras']} 台 · 装拍 {summary['records']} 条 · EXIF/GPS {summary['exif_frames']} 条",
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
    # 防止 tkintermapview 等第三方非 daemon 后台网络线程在关窗后拖住 pythonw.exe 进程残留
    os._exit(0)
