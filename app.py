# -*- coding: utf-8 -*-
"""
RollEase Desktop V0.1.0（不胶虑桌面端 · 纯正 Google Picasa 3 经典圆润银白胶片相册）
专注单一 Picasa 3 经典风格（无多余换肤干扰）：
  1. 顶部原生菜单栏 + 40px 银白工具条（圆角银白胶囊按钮 + 筛选开关 + 宽白搜索框）
  2. 左侧 224px Picasa 折叠目录树（圆润金属银分组标题条 + 按年份分组的黄文件夹胶卷 + 暗房工具）
  3. 右侧 #EFEFEF 经典中性灰相册画布（大号黄文件夹胶卷抬头 + 圆润小方按钮条 + 右上同步开关 + 干净缩略图）
  4. 底部标志性 Picasa 蓝色渐变信息条（#6B9BD2 → #4675B0）
  5. 底部 78px 白色照片托盘 + 7 枚 34×34 2010 光泽拟物大图标 + 圆润立体圆珠缩放滑块
"""
from __future__ import annotations

import datetime
import json
import os
import queue
import re
import subprocess
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageOps, ImageTk

from glass_theme import (
    PICASA_SKIN,
    PicasaPillButton,
    PicasaScrollbar,
    PicasaSectionHeader,
    PicasaSegmentedBar,
    PicasaZoomSlider,
    apply_windows_glass,
    enable_windows_dpi_awareness,
    make_picasa_card,
    make_picasa_sunken_pane,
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

PICASA_ICON_DIR = Path(__file__).resolve().parent / "assets" / "picasa"


def fmt_date(ms: int | None) -> str:
    if not ms:
        return "—"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y年%m月%d日")


def fmt_year(ms: int | None) -> str:
    if not ms:
        return "未归档年份"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y")


def render_picasa_blue_bar(width: int, height: int = 24) -> ImageTk.PhotoImage:
    """Picasa 3 标志性底部蓝色渐变信息条（#6B9BD2 → #4675B0）。"""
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
    """加载 Picasa 3 光泽拟物桌面图标 + Android 矢量胶卷图标 + 相机 LOGO。"""

    def __init__(self):
        self._film_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._cam_logos: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._picasa_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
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

    def get_picasa_icon(self, name: str, size: int = 34) -> ImageTk.PhotoImage | None:
        ck = (name, size)
        if ck in self._picasa_icons:
            return self._picasa_icons[ck]
        p = PICASA_ICON_DIR / f"{name}.png"
        if not p.exists():
            return None
        im = Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        self._picasa_icons[ck] = tk_im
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

        self.skin = PICASA_SKIN
        self.store = DesktopStore()
        self.assets = AssetCache()
        self.current_tab = "albums"
        self.selected_roll_id: str | None = None
        self.selected_frame_no: int | None = None
        self.selected_photo_path: Path | None = None
        self.view_mode: str = "split"  # "split"（左缩略图+右大预览）| "grid"（全宽大图平铺）| "full"（内嵌全屏看图）
        self._last_non_full_mode: str = "split"
        self._thumb_refs: list[ImageTk.PhotoImage] = []
        self._tray_thumb_ref: ImageTk.PhotoImage | None = None
        self._right_preview_ref: ImageTk.PhotoImage | None = None
        self._full_preview_ref: ImageTk.PhotoImage | None = None
        self._ui_refs: list[ImageTk.PhotoImage] = []
        self._blue_bar_ref: ImageTk.PhotoImage | None = None
        self._zoom_refresh_job: str | None = None
        self._lan_logs: list[str] = []
        self._search_var = tk.StringVar(value="")
        self._thumb_size_var = tk.IntVar(value=156)
        self._filter_only_gps = False
        self._filter_only_linked = False
        self._filter_only_starred = False
        self._filter_only_notes = False
        self._full_zoom: float = 0.0  # 0.0 = 适应窗口；>0 = 实际倍率（1.0 / 1.5 / 2.0）
        self._filmstrip_refs: list[ImageTk.PhotoImage] = []
        self._collapsed_sections: set[str] = set()
        self._thumb_cache: dict[tuple[str, int, int, int, int], ImageTk.PhotoImage] = {}
        self._lan_event_queue: queue.Queue = queue.Queue()
        self._lan_log_lbl: tk.Label | None = None
        self._active_wheel_canvas: tk.Canvas | None = None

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
        self.bind("<MouseWheel>", self._dispatch_mousewheel)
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

    def _apply_theme_root(self):
        s = self.skin
        self.configure(bg=s.bg)
        apply_windows_glass(self, dark_mode=False, frosted=False)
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
            rowheight=27,
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "RollEase.Treeview.Heading",
            background=s.surface_alt,
            foreground=s.text,
            relief="flat",
            font=("Microsoft YaHei UI", 9, "bold"),
        )
        style.map(
            "RollEase.Treeview",
            background=[("selected", s.accent_soft)],
            foreground=[("selected", s.text)],
        )

    def _build_menu(self):
        menubar = tk.Menu(self)

        m_file = tk.Menu(menubar, tearoff=0)
        m_file.add_command(label="📂 导入本地照片文件夹（支持单卷或成片总目录）...", command=self._import_local_photo_folder)
        m_file.add_command(label="关联当前卷本地文件夹...", command=self._action_link_current_roll)
        m_file.add_separator()
        m_file.add_command(label="导入手机拍摄信息（JSON 备份）...", command=self._import_json_file)
        m_file.add_command(label="导出 Sync v4 JSON...", command=self._export_json_file)
        m_file.add_separator()
        m_file.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件(F)", menu=m_file)

        m_view = tk.Menu(menubar, tearoff=0)
        m_view.add_command(label="胶卷相册库", command=lambda: self._switch_tab("albums"))
        m_view.add_command(label="GPS 坐标台", command=lambda: self._switch_tab("gps"))
        m_view.add_command(label="胶卷库存", command=lambda: self._switch_tab("stock"))
        m_view.add_command(label="我的相机库", command=lambda: self._switch_tab("cameras"))
        m_view.add_command(label="局域网扫码同步", command=lambda: self._switch_tab("sync"))
        menubar.add_cascade(label="视图(V)", menu=m_view)

        m_tools = tk.Menu(menubar, tearoff=0)
        m_tools.add_command(label="批量写入当前卷 EXIF + GPS", command=self._action_write_current_exif)
        m_tools.add_command(label="批量设置整卷 / 区间 GPS...", command=self._action_batch_gps_current)
        m_tools.add_separator()
        m_tools.add_command(label="导入 GPX 轨迹...", command=self._action_import_gpx_current)
        m_tools.add_command(label="导入手机 CSV...", command=self._action_import_csv_current)
        m_tools.add_command(label="导出 Lightroom GPX...", command=self._action_export_gpx_current)
        menubar.add_cascade(label="工具(T)", menu=m_tools)

        self.config(menu=menubar)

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
    # 纯正 Picasa 3 经典整体架构（全圆润银白微立体胶囊控件）
    # =========================================================================
    def _build_layout(self):
        s = self.skin
        self._ui_refs.clear()

        # 1. 顶部 Picasa 3 经典工具条（左侧导入+视图分段；右侧「过滤器」叠排+宽白搜索框，1:1 还原 Picasa 3 顶栏）
        self.top_bar = tk.Frame(self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1, height=54, padx=10)
        self.top_bar.pack(side="top", fill="x")
        self.top_bar.pack_propagate(False)
        self._populate_top_bar()

        # 2. 中部左右双沉孔立体框架（Picasa 3 标志性 6px 银灰槽沟 + 双内阴影框）
        mid_shell = tk.Frame(self, bg="#E6E8EC", padx=6, pady=6)
        mid_shell.pack(side="top", fill="both", expand=True)

        pane = tk.PanedWindow(mid_shell, orient="horizontal", bg="#E6E8EC", sashwidth=6, relief="flat")
        pane.pack(fill="both", expand=True)

        left_frame_outer, self.left_host = make_picasa_sunken_pane(pane, inner_bg=s.sidebar_bg)
        left_frame_outer.configure(width=278)
        pane.add(left_frame_outer, minsize=240)

        right_frame_outer, self.stage_host = make_picasa_sunken_pane(pane, inner_bg=s.bg)
        pane.add(right_frame_outer, minsize=640)

        # 3. Picasa 3 标志性蓝色渐变信息条（28px）
        self.blue_cv = tk.Canvas(self, height=28, bg="#4F80BC", highlightthickness=0)
        self.blue_cv.pack(side="top", fill="x")
        self._blue_bar_ref = render_picasa_blue_bar(2400, 28)
        self.blue_cv.create_image(0, 0, anchor="nw", image=self._blue_bar_ref)
        self.blue_text_id = self.blue_cv.create_text(
            18, 14, anchor="w", text=f"RollEase Desktop {APP_VERSION} · 单击任意照片查看 EXIF 与 GPS 信息，双击全屏看图",
            font=("Microsoft YaHei UI", 9, "bold"), fill="#FFFFFF",
        )

        # 4. Picasa 3 标志性底部 94px 照片托盘 + 7 枚 44×44 2010 光泽拟物大图标 + 圆珠滑块
        dock = tk.Frame(self, bg=s.chrome_bg, highlightbackground=s.border, highlightthickness=1, height=94, padx=12, pady=6)
        dock.pack(side="bottom", fill="x")
        dock.pack_propagate(False)

        # 左：白色沉孔「照片托盘 Photo Tray」（固定像素 72×56 预览框）
        tray_box = tk.Frame(dock, bg="#FFFFFF", highlightbackground="#AEB5BF", highlightthickness=1, width=260, height=74, padx=8, pady=6)
        tray_box.pack(side="left")
        tray_box.pack_propagate(False)

        thumb_holder = tk.Frame(tray_box, bg="#E8EAEE", width=72, height=58, highlightbackground="#C5CBD4", highlightthickness=1)
        thumb_holder.pack(side="left", padx=(2, 10))
        thumb_holder.pack_propagate(False)
        self.tray_thumb_lbl = tk.Label(thumb_holder, bg="#E8EAEE", text="🖼", font=("Segoe UI Emoji", 14), fg="#9AA2AE")
        self.tray_thumb_lbl.pack(fill="both", expand=True)

        self.tray_info_lbl = tk.Label(
            tray_box, text="照片托盘\n单击缩略图预览", font=("Microsoft YaHei UI", 9),
            bg="#FFFFFF", fg=s.muted, justify="left", anchor="w",
        )
        self.tray_info_lbl.pack(side="left", fill="both", expand=True)

        # 中：Picasa 标志性 7 枚 44×44 2010 光泽拟物大图标 + 底部标签
        icon_dock = tk.Frame(dock, bg=s.chrome_bg)
        icon_dock.pack(side="left", padx=18)

        for ic_name, lbl_txt, cmd in [
            ("sync", "扫码同步", lambda: self._switch_tab("sync")),
            ("exif", "写 EXIF", self._action_write_current_exif),
            ("gps", "设 GPS", self._edit_selected_tray_gps),
            ("import_gpx", "导入 GPX", self._action_import_gpx_current),
            ("export_gpx", "导出 GPX", self._action_export_gpx_current),
            ("film_stock", "胶卷库存", lambda: self._switch_tab("stock")),
            ("camera", "相机库", lambda: self._switch_tab("cameras")),
        ]:
            im = self.assets.get_picasa_icon(ic_name, 44)
            tk.Button(
                icon_dock,
                text=lbl_txt,
                image=im,
                compound="top",
                font=("Microsoft YaHei UI", 9),
                bg=s.chrome_bg,
                fg=s.text,
                activebackground="#DCE7F5",
                relief="flat",
                padx=10,
                pady=2,
                cursor="hand2",
                command=cmd,
            ).pack(side="left", padx=4)

        # 右：Picasa 圆润沉孔 + 立体圆珠缩放滑块 + 圆角辅助按钮
        right_dock = tk.Frame(dock, bg=s.chrome_bg)
        right_dock.pack(side="right")

        zoom_row = tk.Frame(right_dock, bg=s.chrome_bg)
        zoom_row.pack(anchor="e", pady=(4, 6))
        tk.Label(zoom_row, text="缩略图", font=("Microsoft YaHei UI", 9), bg=s.chrome_bg, fg=s.muted).pack(side="left", padx=(0, 6))
        PicasaZoomSlider(
            zoom_row, variable=self._thumb_size_var, min_val=116, max_val=224, width=140, height=24,
            command=self._on_zoom_changed, parent_bg=s.chrome_bg,
        ).pack(side="left")

        mini_row = tk.Frame(right_dock, bg=s.chrome_bg)
        mini_row.pack(anchor="e")
        PicasaPillButton(mini_row, text="地图定位", icon=self.assets.get_picasa_icon("gps", 16), command=self._open_selected_tray_map, height=29, radius=14, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg).pack(side="left", padx=3)
        PicasaPillButton(mini_row, text="GPS表", command=lambda: self._switch_tab("gps"), height=29, radius=14, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg).pack(side="left", padx=3)

        self._build_picasa_left_tree()

    def _populate_top_bar(self):
        """1:1 Picasa 3 顶栏：左侧「导入」+ 相连视图分段；右侧「过滤器」小标题+迷你筛选条紧邻宽白搜索框。"""
        s = self.skin
        for w in self.top_bar.winfo_children():
            w.destroy()

        # 左：经典银白「导入」胶囊按钮 + 视图分段栏
        PicasaPillButton(
            self.top_bar, text="导入照片", icon=self.assets.get_picasa_icon("roll_folder", 18),
            variant="silver", command=self._import_local_photo_folder, height=32, radius=6,
            font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.chrome_bg,
        ).pack(side="left", pady=10)

        tk.Frame(self.top_bar, bg=s.border, width=1, height=24).pack(side="left", padx=8, pady=14)

        PicasaSegmentedBar(
            self.top_bar,
            items=[
                ("albums", "相册", self.assets.get_picasa_icon("roll_folder", 18), self.current_tab == "albums", lambda: self._switch_tab("albums")),
                ("gps", "GPS", self.assets.get_picasa_icon("gps", 18), self.current_tab == "gps", lambda: self._switch_tab("gps")),
                ("stock", "库存", self.assets.get_picasa_icon("film_stock", 18), self.current_tab == "stock", lambda: self._switch_tab("stock")),
                ("cameras", "相机", self.assets.get_picasa_icon("camera", 18), self.current_tab == "cameras", lambda: self._switch_tab("cameras")),
                ("sync", "同步", self.assets.get_picasa_icon("sync", 18), self.current_tab == "sync", lambda: self._switch_tab("sync")),
            ],
            height=32,
            radius=6,
            parent_bg=s.chrome_bg,
        ).pack(side="left", pady=10)

        # 右侧组合：宽白搜索框在最右，紧邻左侧是 Picasa 标志性的「过滤器」叠排筛选条
        search_box = tk.Frame(self.top_bar, bg="#FFFFFF", highlightbackground="#A9B0BA", highlightthickness=1, padx=8, pady=4)
        search_box.pack(side="right", pady=10, padx=(8, 2))
        tk.Label(search_box, text="🔍", font=("Segoe UI Emoji", 9), bg="#FFFFFF", fg=s.muted).pack(side="left")
        ent = tk.Entry(search_box, textvariable=self._search_var, width=28, font=("Microsoft YaHei UI", 9), bg="#FFFFFF", fg=s.text, relief="flat")
        ent.pack(side="left", padx=(4, 2))
        ent.bind("<Return>", lambda _e: self._refresh_view())

        # 紧挨搜索框左侧：Picasa 3「过滤器」小字在上方，下面紧贴相连的筛选图标条
        flt_wrap = tk.Frame(self.top_bar, bg=s.chrome_bg)
        flt_wrap.pack(side="right", pady=(2, 4), padx=(6, 4))
        tk.Label(flt_wrap, text="过滤器", font=("Microsoft YaHei UI", 7), bg=s.chrome_bg, fg="#7A828E").pack(anchor="w", padx=2)
        PicasaSegmentedBar(
            flt_wrap,
            items=[
                ("star", "★ 星标", None, self._filter_only_starred, self._toggle_filter_starred),
                ("gps", "GPS", self.assets.get_picasa_icon("gps", 14), self._filter_only_gps, self._toggle_filter_gps),
                ("notes", "笔记", None, self._filter_only_notes, self._toggle_filter_notes),
                ("linked", "已关联", self.assets.get_picasa_icon("roll_folder", 14), self._filter_only_linked, self._toggle_filter_linked),
            ],
            height=26,
            radius=5,
            font=("Microsoft YaHei UI", 8),
            parent_bg=s.chrome_bg,
        ).pack(anchor="w")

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
        cv = self._active_wheel_canvas
        if cv is not None and cv.winfo_exists():
            cv.yview_scroll(-1 * (event.delta // 120), "units")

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

    def _get_cached_thumb(self, path: Path, thumb_w: int, thumb_h: int) -> ImageTk.PhotoImage:
        key_str = str(path.resolve()).lower()
        mtime_ns = path.stat().st_mtime_ns
        rot = self.store.get_photo_rotations().get(key_str, 0)
        ck = (key_str, mtime_ns, thumb_w, thumb_h, rot)
        cached = self._thumb_cache.get(ck)
        if cached is not None:
            return cached
        im = self._load_preview_pil(path)
        im.thumbnail((thumb_w, thumb_h), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        if len(self._thumb_cache) > 400:
            self._thumb_cache.clear()
        self._thumb_cache[ck] = tk_im
        return tk_im

    def _shortcut_star_selected(self):
        if isinstance(self.focus_get(), tk.Entry) or not self.selected_photo_path:
            return
        self.store.toggle_photo_star(self.selected_photo_path)
        if self.current_tab == "albums":
            self._render_picasa_album_wall()

    def _shortcut_rotate_selected(self, delta_deg: int):
        if isinstance(self.focus_get(), tk.Entry) or not self.selected_photo_path:
            return
        self.store.rotate_photo_preview(self.selected_photo_path, delta_deg)
        if self.current_tab == "albums":
            self._render_picasa_album_wall()

    def _show_roll_context_menu(self, event, rec: dict):
        bucket = classify_roll_bucket(rec)
        album_dir = self.store.resolve_album_dir(rec.get("albumRelPath"))
        menu = tk.Menu(self, tearoff=0)
        if album_dir:
            menu.add_command(label="📂 在资源管理器中打开文件夹", command=lambda d=album_dir: os.startfile(str(d)))
        if bucket == "unsynced_album":
            menu.add_command(label="🔗 匹配手机拍摄信息 → 归入胶卷相册", command=lambda r=rec: self._match_phone_roll_dialog(r))
        elif bucket == "unsynced_info":
            menu.add_command(label="📂 匹配本地相册 → 归入胶卷相册", command=lambda r=rec: self._match_local_album_dialog(r))
        elif bucket == "matched":
            menu.add_command(label="✨ 手动写入 EXIF + GPS", command=lambda r=rec: self._run_write_exif(r, self.store.get_frame_exif_for_record(r)))
            menu.add_command(label="🔄 解除相册与手机信息绑定", command=lambda r=rec: self._confirm_unbind_roll(r))
        menu.add_command(label="✏️ 编辑卷信息...", command=lambda r=rec: self._edit_roll_meta_dialog(r))
        menu.add_separator()
        menu.add_command(label="🗑 从相册库移除（不删硬盘原图）", command=lambda r=rec: self._confirm_delete_roll(r))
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
        menu.add_command(label="🔍 全屏看图", command=lambda: (setattr(self, "selected_frame_no", frame_no), setattr(self, "selected_photo_path", path), self._set_view_mode("full")))
        menu.add_command(label=("☆ 取消星标" if starred else "⭐ 标星精选 (S)"), command=lambda p=path: (self.store.toggle_photo_star(p), self._render_picasa_album_wall()))
        menu.add_separator()
        menu.add_command(label="↺ 左转 90°（仅预览）", command=lambda p=path: (self.store.rotate_photo_preview(p, -90), self._render_picasa_album_wall()))
        menu.add_command(label="↻ 右转 90°（仅预览 · R）", command=lambda p=path: (self.store.rotate_photo_preview(p, 90), self._render_picasa_album_wall()))
        menu.add_separator()
        menu.add_command(label="📍 编辑本帧 GPS...", command=lambda: self._edit_single_frame_gps_dialog(rec, frame_no, fmeta))
        if fmeta and fmeta.get("latitude") is not None and fmeta.get("longitude") is not None:
            menu.add_command(label="🌐 在地图中查看", command=lambda: self._open_gps_in_map(float(fmeta["latitude"]), float(fmeta["longitude"])))
        menu.add_command(label="📂 在资源管理器中定位此照片", command=lambda p=path: subprocess.run(["explorer", "/select,", str(p)], check=False))
        menu.tk_popup(event.x_root, event.y_root)

    def _on_zoom_changed(self, _val=None):
        if self.current_tab != "albums":
            return
        if self._zoom_refresh_job is not None:
            try:
                self.after_cancel(self._zoom_refresh_job)
            except Exception:
                pass
        self._zoom_refresh_job = self.after(100, self._render_picasa_album_wall)

    # =========================================================================
    # 左侧 Picasa 3 目录树（纯净只放照片文件夹分类，工具全在顶栏/底栏；支持右键菜单）
    # =========================================================================
    def _build_picasa_left_tree(self):
        s = self.skin
        sel_bg = s.accent  # 官方 Picasa 3 #25648B 深海青蓝选中条

        for w in self.left_host.winfo_children():
            w.destroy()

        cv = tk.Canvas(self.left_host, bg=s.sidebar_bg, highlightthickness=0)
        sb = PicasaScrollbar(self.left_host, command=cv.yview, width=12, parent_bg=s.sidebar_bg)
        inner = tk.Frame(cv, bg=s.sidebar_bg)
        win_id = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfig(win_id, width=e.width))
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._bind_canvas_wheel(cv)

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
            self._build_picasa_left_tree()

        def _render_roll_rows(items: list[tuple[dict, int]], icon_name: str, group_by_year: bool = False):
            ic = self.assets.get_picasa_icon(icon_name, 20)
            last_year = None
            for r, g_cnt in items:
                if group_by_year:
                    yr = fmt_year(r.get("loadedDateMillis"))
                    if yr != last_year:
                        last_year = yr
                        # Picasa 3 经典年份横线分隔条（2026 ──────────────）
                        yr_row = tk.Frame(inner, bg=s.sidebar_bg, padx=8, pady=3)
                        yr_row.pack(fill="x")
                        tk.Label(yr_row, text=yr, font=("Segoe UI", 8), bg=s.sidebar_bg, fg="#858C96").pack(side="left", padx=(0, 6))
                        tk.Frame(yr_row, bg="#D4D7DD", height=1).pack(side="left", fill="x", expand=True, pady=6)
                is_sel = (self.current_tab == "albums" and r["syncId"] == self.selected_roll_id)
                row_bg = sel_bg if is_sel else s.sidebar_bg
                row_fg = "#FFFFFF" if is_sel else s.text
                row = tk.Frame(inner, bg=row_bg, padx=12, pady=4, cursor="hand2")
                row.pack(fill="x")
                if ic:
                    ic_lbl = tk.Label(row, image=ic, bg=row_bg)
                    ic_lbl.pack(side="left", padx=(0, 6))
                else:
                    ic_lbl = None
                cnt_txt = f"({r.get('shotCount', 0)})"
                gps_dot = " 📍" if g_cnt > 0 else ""
                disp_name = r["filmName"] if len(r["filmName"]) <= 15 else (r["filmName"][:14] + "…")
                lbl = tk.Label(row, text=f"{disp_name} {cnt_txt}{gps_dot}", font=("Microsoft YaHei UI", 9), bg=row_bg, fg=row_fg, anchor="w")
                lbl.pack(side="left", fill="x", expand=True)

                def _pick(_e=None, sid=r["syncId"]):
                    self.selected_roll_id = sid
                    self.selected_frame_no = None
                    self.selected_photo_path = None
                    self._full_zoom = 0.0
                    self._switch_tab("albums")

                targets = [w for w in (row, lbl, ic_lbl) if w is not None]
                for w in targets:
                    w.bind("<Button-1>", _pick)
                    w.bind("<Button-3>", lambda e, rec_item=r: self._show_roll_context_menu(e, rec_item))
                    if not is_sel:
                        w.bind("<Enter>", lambda _e, rw=row, lb=lbl, icl=ic_lbl: (rw.config(bg="#DCE6F0"), lb.config(bg="#DCE6F0"), icl.config(bg="#DCE6F0") if icl else None))
                        w.bind("<Leave>", lambda _e, rw=row, lb=lbl, icl=ic_lbl: (rw.config(bg=s.sidebar_bg), lb.config(bg=s.sidebar_bg), icl.config(bg=s.sidebar_bg) if icl else None))

        # 左侧 3 个 100% 全宽贴边相连的可折叠 Picasa 3 分组标题栏（带白银圆纽+绿三角）
        for sec_key, sec_title, sec_items, sec_ic, by_year in [
            ("matched", f"胶卷相册 ({len(matched_list)})", matched_list, "roll_folder", True),
            ("unsynced_album", f"未同步相册 ({len(unsynced_albums)})", unsynced_albums, "roll_folder", False),
            ("unsynced_info", f"未同步信息 ({len(unsynced_infos)})", unsynced_infos, "sync", False),
        ]:
            is_col = sec_key in self._collapsed_sections
            PicasaSectionHeader(
                inner,
                text=sec_title,
                collapsed=is_col,
                on_toggle=lambda k=sec_key: _toggle_sec(k),
                height=29,
            ).pack(fill="x")
            if not is_col:
                _render_roll_rows(sec_items, sec_ic, group_by_year=by_year)

    def _refresh_view(self):
        self._build_picasa_left_tree()
        self._switch_tab(self.current_tab)

    def _switch_tab(self, tab_id: str):
        self.current_tab = tab_id
        if hasattr(self, "top_bar"):
            self._populate_top_bar()
        for w in self.stage_host.winfo_children():
            w.destroy()
        self._thumb_refs.clear()
        self._build_picasa_left_tree()

        if tab_id == "albums":
            self._render_picasa_album_wall()
        elif tab_id == "gps":
            self._render_gps_tab()
        elif tab_id == "stock":
            self._render_stock_tab()
        elif tab_id == "cameras":
            self._render_cameras_tab()
        elif tab_id == "sync":
            self._render_sync_tab()

    # =========================================================================
    # 1. Google Picasa 3 右侧相册墙
    # =========================================================================
    def _update_blue_bar_and_tray(self, rec: dict | None, frame_no: int | None, path: Path | None, fmeta: dict | None, notes: list[str]):
        s = self.skin
        res_txt = ""
        size_txt = ""
        if path and path.exists():
            try:
                size_mb = path.stat().st_size / (1024 * 1024)
                size_txt = f"{size_mb:.1f} MB"
                im = self._load_preview_pil(path)
                res_txt = f"{im.width}×{im.height} 像素"
                im.thumbnail((62, 48), Image.LANCZOS)
                self._tray_thumb_ref = ImageTk.PhotoImage(im)
                self.tray_thumb_lbl.config(image=self._tray_thumb_ref, text="", bg="#FFFFFF")
            except Exception:
                self.tray_thumb_lbl.config(image="", text="🖼", bg="#E8EAEE")
        else:
            self.tray_thumb_lbl.config(image="", text="🖼", bg="#E8EAEE")

        if rec and frame_no:
            specs = extract_frame_shooting_specs(notes, fmeta)
            spec_bits = [b for b in (specs["lens"], specs["aperture"], specs["shutter"], specs["iso"]) if b]
            spec_str = " · ".join(spec_bits)
            gps_txt = f"📍 {specs['gps']}" if specs["gps"] else "无 GPS"
            name_txt = path.name if path else f"第 #{frame_no:02d} 帧"
            bar_parts = [f"#{frame_no:02d} {name_txt}"]
            if spec_str:
                bar_parts.append(f"⚙ {spec_str}")
            if res_txt:
                bar_parts.append(res_txt)
            bar_parts.append(gps_txt)
            bar_parts.append("（预览匹配 · 未写入EXIF）")
            self.blue_cv.itemconfig(self.blue_text_id, text="    |    ".join(bar_parts))

            second_line = spec_str or (specs["note"][:20] if specs["note"] else gps_txt)
            self.tray_info_lbl.config(text=f"#{frame_no:02d} · {name_txt[:14]}\n{second_line}", fg=s.text)
        else:
            self.blue_cv.itemconfig(self.blue_text_id, text=f"RollEase Desktop {APP_VERSION} · 单击照片按文件名顺序预览快门/镜头/笔记/GPS（不自动改写原图 EXIF）")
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
        if self.current_tab == "albums":
            self._render_picasa_album_wall()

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
                self._render_picasa_album_wall()
            elif hasattr(self, "_active_select_cb") and self._active_select_cb:
                self._active_select_cb(nxt, photos[nxt - 1])

    def _render_picasa_album_wall(self):
        s = self.skin
        self._active_select_cb = None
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
                text="像 Picasa 一样，先导入电脑里存放冲洗好胶片照片的文件夹吧！\n\n支持选择单卷照片目录，或直接选择整个「胶片成片总目录」（自动识别所有子卷）。\n导入后，随时可通过「扫码同步」或「导入手机拍摄信息」把相机、胶卷型号、笔记与 GPS 匹配写入 EXIF。",
                font=("Microsoft YaHei UI", 10),
                bg=s.bg,
                fg=s.muted,
                justify="center",
            ).pack(pady=(0, 16))
            btn_bar = tk.Frame(empty, bg=s.bg)
            btn_bar.pack()
            PicasaPillButton(
                btn_bar, text="导入本地照片文件夹", icon=self.assets.get_picasa_icon("roll_folder", 20),
                variant="green", height=38, radius=9, font=("Microsoft YaHei UI", 10, "bold"), parent_bg=s.bg,
                command=self._import_local_photo_folder,
            ).pack(side="left", padx=6)
            PicasaPillButton(
                btn_bar, text="局域网扫码导入手机信息", icon=self.assets.get_picasa_icon("sync", 20),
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

        hdr = tk.Frame(self.stage_host, bg=s.bg, padx=22, pady=12)
        hdr.pack(fill="x")

        top_row = tk.Frame(hdr, bg=s.bg)
        top_row.pack(fill="x")

        big_folder = self.assets.get_picasa_icon("roll_folder", 44)
        if big_folder:
            tk.Label(top_row, image=big_folder, bg=s.bg).pack(side="left", padx=(0, 12))

        title_col = tk.Frame(top_row, bg=s.bg)
        title_col.pack(side="left", fill="x", expand=True)
        # 官方 Picasa 3 constants.ui: alayout_titleFont=Georgia, alayout_titleColor=#634B45
        tk.Label(title_col, text=rec["filmName"], font=("Georgia", 17, "bold"), bg=s.bg, fg="#634B45").pack(anchor="w")
        sub_txt = f"{fmt_date(rec.get('loadedDateMillis'))}  ·  {rec['camera']}  ·  {len(photos) if photos else rec.get('shotCount', 0)} 张  ·  📍 GPS {gps_count} 帧"
        tk.Label(title_col, text=sub_txt, font=("Microsoft YaHei UI", 9), bg=s.bg, fg=s.muted).pack(anchor="w", pady=(1, 0))

        # 右上角：Picasa 相连分段看图模式切换栏（分栏预览 | 大图平铺 | 全屏看图）
        mode_box = tk.Frame(top_row, bg=s.bg)
        mode_box.pack(side="right", anchor="ne")
        tk.Label(mode_box, text="看图模式", font=("Microsoft YaHei UI", 8), bg=s.bg, fg=s.muted).pack(anchor="e")
        PicasaSegmentedBar(
            mode_box,
            items=[
                ("split", "分栏预览", None, self.view_mode == "split", lambda: self._set_view_mode("split")),
                ("grid", "大图平铺", None, self.view_mode == "grid", lambda: self._set_view_mode("grid")),
                ("full", "全屏看图", None, self.view_mode == "full", lambda: self._set_view_mode("full") if photos else messagebox.showinfo("提示", "请先关联成片文件夹")),
            ],
            height=30,
            radius=6,
            parent_bg=s.bg,
        ).pack(anchor="e", pady=(3, 0))

        bucket = classify_roll_bucket(rec)
        btn_strip = tk.Frame(hdr, bg=s.bg)
        btn_strip.pack(fill="x", pady=(10, 0))
        if bucket == "unsynced_album":
            PicasaPillButton(btn_strip, text="匹配手机信息 → 归入胶卷相册", icon=self.assets.get_picasa_icon("sync", 16), variant="green", command=lambda: self._match_phone_roll_dialog(rec), height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.bg).pack(side="left", padx=(0, 6))
        elif bucket == "unsynced_info":
            PicasaPillButton(btn_strip, text="匹配本地相册 → 归入胶卷相册", icon=self.assets.get_picasa_icon("roll_folder", 16), variant="green", command=lambda: self._match_local_album_dialog(rec), height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.bg).pack(side="left", padx=(0, 6))
        else:
            PicasaPillButton(btn_strip, text="手动写入 EXIF+GPS", icon=self.assets.get_picasa_icon("exif", 16), variant="green", command=lambda: self._run_write_exif(rec, frame_exif), height=28, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.bg).pack(side="left", padx=(0, 4))

        PicasaPillButton(btn_strip, text="编辑卷信息", command=lambda: self._edit_roll_meta_dialog(rec), height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.bg).pack(side="left", padx=3)
        PicasaPillButton(btn_strip, text="批量设GPS", icon=self.assets.get_picasa_icon("gps", 16), command=lambda: self._batch_set_gps_dialog(rec), height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.bg).pack(side="left", padx=3)
        PicasaPillButton(btn_strip, text="导入GPX", icon=self.assets.get_picasa_icon("import_gpx", 16), command=lambda: self._import_gpx_for_roll(rec), height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.bg).pack(side="left", padx=3)
        if album_dir:
            PicasaPillButton(btn_strip, text="打开目录", command=lambda d=album_dir: os.startfile(str(d)), height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.bg).pack(side="right")

        desc_txt = "  |  ".join(roll_notes) if roll_notes else (f"目录：{album_dir}" if album_dir else "尚未关联冲扫成片目录")
        tk.Label(hdr, text=desc_txt, font=("Microsoft YaHei UI", 8), bg=s.bg, fg=s.muted, anchor="w").pack(fill="x", pady=(6, 0))
        tk.Frame(self.stage_host, bg="#D8DADF", height=1).pack(fill="x", padx=20)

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

        self.stage_host.update_idletasks()
        avail_w = max(920, self.stage_host.winfo_width() - 36)

        if self.view_mode == "split":
            # 模式 1：分栏预览（左缩略图列表 + 右侧大预览与拍摄参数卡片，充分利用宽屏！）
            split_pane = tk.PanedWindow(self.stage_host, orient="horizontal", bg=s.border, sashwidth=5, relief="flat")
            split_pane.pack(fill="both", expand=True, padx=12, pady=(6, 6))

            left_grid_wrap = tk.Frame(split_pane, bg=s.bg, width=int(avail_w * 0.44))
            split_pane.add(left_grid_wrap, minsize=360)

            right_preview_wrap = tk.Frame(split_pane, bg=s.surface, highlightbackground=s.border, highlightthickness=1)
            split_pane.add(right_preview_wrap, minsize=420)

            thumb_w = max(112, min(176, int(self._thumb_size_var.get()) - 18))
            cols = max(2, min(4, int(avail_w * 0.43) // (thumb_w + 22)))
            self._build_photo_grid_into(
                left_grid_wrap, rec, photos, exif_by_frame, frame_map, thumb_w, cols,
                right_preview_host=right_preview_wrap,
            )
        else:
            # 模式 2：全宽大图平铺（不锁列数，自动铺满整块 2K/4K 屏幕！）
            thumb_w = max(124, min(260, int(self._thumb_size_var.get()) + 24))
            cols = max(3, avail_w // (thumb_w + 24))
            self._build_photo_grid_into(
                self.stage_host, rec, photos, exif_by_frame, frame_map, thumb_w, cols,
                right_preview_host=None,
            )

    def _build_photo_grid_into(
        self,
        parent: tk.Misc,
        rec: dict,
        photos: list[Path],
        exif_by_frame: dict[int, dict],
        frame_map: dict[int, list[str]],
        thumb_w: int,
        cols: int,
        right_preview_host: tk.Frame | None = None,
    ):
        s = self.skin
        thumb_h = int(thumb_w * 0.72)

        scroll_cv = tk.Canvas(parent, bg=s.bg, highlightthickness=0)
        vsb = PicasaScrollbar(parent, command=scroll_cv.yview, width=12, parent_bg=s.bg)
        grid_host = tk.Frame(scroll_cv, bg=s.bg, padx=10, pady=8)
        grid_host.bind("<Configure>", lambda _e: scroll_cv.configure(scrollregion=scroll_cv.bbox("all")))
        scroll_cv.create_window((0, 0), window=grid_host, anchor="nw")
        scroll_cv.configure(yscrollcommand=vsb.set)
        scroll_cv.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self._bind_canvas_wheel(scroll_cv)

        cell_frames: dict[int, tk.Frame] = {}
        starred_set = self.store.get_starred_photos()
        display_items = [
            (idx, p)
            for idx, p in enumerate(photos, start=1)
            if not self._filter_only_starred or str(p.resolve()).lower() in starred_set
        ]
        if not display_items:
            tk.Label(grid_host, text="本卷暂无星标照片（选中照片按 S 或右键标星）。", font=("Microsoft YaHei UI", 10), bg=s.bg, fg=s.muted, pady=30).pack()
            return

        def _select_photo(fno: int, path: Path):
            self.selected_frame_no = fno
            self.selected_photo_path = path
            for k, cf in cell_frames.items():
                # 官方 Picasa 3 constants.ui: thumbsel_color1=#009EFF 外亮天蓝选框
                cf.config(highlightbackground="#009EFF" if k == fno else "#C8CCD2", highlightthickness=2 if k == fno else 1)
            fm = exif_by_frame.get(fno)
            notes = frame_map.get(fno, [])
            self._update_blue_bar_and_tray(rec, fno, path, fm, notes)
            if right_preview_host is not None and right_preview_host.winfo_exists():
                self._render_right_preview_panel(right_preview_host, rec, photos, fno, path, fm, notes)

        self._active_select_cb = _select_photo

        for pos, (idx, p) in enumerate(display_items):
            r_i = pos // cols
            c_i = pos % cols
            # 官方 Picasa 3 constants.ui: thumbsel_color1=#009EFF 外圈 + thumbsel_color2=#FFFFFF 照片白边底衬
            card = tk.Frame(grid_host, bg="#FFFFFF", highlightbackground="#D4D8DF", highlightthickness=1, padx=4, pady=4, cursor="hand2")
            card.grid(row=r_i, column=c_i, padx=8, pady=8, sticky="n")
            cell_frames[idx] = card

            try:
                tk_im = self._get_cached_thumb(p, thumb_w, thumb_h)
                self._thumb_refs.append(tk_im)
                img_lbl = tk.Label(card, image=tk_im, bg="#FFFFFF", width=thumb_w, height=thumb_h)
            except Exception:
                img_lbl = tk.Label(card, text="无法预览", bg="#F0F2F5", fg="#8A929E", width=16, height=6)
            img_lbl.pack()

            fm = exif_by_frame.get(idx)
            is_star = str(p.resolve()).lower() in starred_set
            star_tag = " ★" if is_star else ""
            gps_tag = " 📍" if (fm and fm.get("latitude") is not None) else ""
            cap = tk.Label(card, text=f"#{idx:02d}{star_tag}{gps_tag} {p.name[:11]}", font=("Consolas", 8), bg="#FFFFFF", fg="#C78A00" if is_star else s.muted)
            cap.pack(anchor="w", pady=(2, 0))

            for w in (card, img_lbl, cap):
                w.bind("<Button-1>", lambda _e, fno=idx, path=p: _select_photo(fno, path))
                w.bind("<Double-Button-1>", lambda _e, fno=idx, path=p: (_select_photo(fno, path), self._set_view_mode("full")))
                w.bind("<Button-3>", lambda e, fno=idx, path=p, fmeta=fm: (_select_photo(fno, path), self._show_photo_context_menu(e, rec, fno, path, fmeta)))

        valid_ids = [idx for idx, _ in display_items]
        init_fno = self.selected_frame_no if (self.selected_frame_no in valid_ids) else valid_ids[0]
        _select_photo(init_fno, photos[init_fno - 1])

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
        """分栏模式右侧实时大预览窗 + 拍摄参数/笔记/GPS 信息卡片（零弹窗）。"""
        s = self.skin
        for w in host.winfo_children():
            w.destroy()

        # 顶栏：帧号 + 标星/旋转 + 上一张/下一张 + 全屏看图
        is_star = str(path.resolve()).lower() in self.store.get_starred_photos()
        bar = tk.Frame(host, bg=s.chrome_bg, padx=12, pady=6)
        bar.pack(fill="x")
        tk.Label(bar, text=f"#{frame_no:02d} / {len(photos)}  ·  {path.name}", font=("Microsoft YaHei UI", 9, "bold"), bg=s.chrome_bg, fg=s.text).pack(side="left")
        PicasaPillButton(bar, text="全屏看图", variant="blue", height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=lambda: self._set_view_mode("full")).pack(side="right", padx=2)
        PicasaPillButton(bar, text="下一张 ›", height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(1)).pack(side="right", padx=2)
        PicasaPillButton(bar, text="‹ 上一张", height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=lambda: self._step_selected_photo(-1)).pack(side="right", padx=2)
        PicasaPillButton(bar, text="↻ 90°", height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(90)).pack(side="right", padx=2)
        PicasaPillButton(bar, text="↺ 90°", height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=lambda: self._shortcut_rotate_selected(-90)).pack(side="right", padx=2)
        PicasaPillButton(bar, text=("★ 已标星" if is_star else "☆ 标星"), active=is_star, height=26, radius=6, font=("Microsoft YaHei UI", 8), parent_bg=s.chrome_bg, command=self._shortcut_star_selected).pack(side="right", padx=2)

        # 中间大图区（点击图片可进入全屏看图）
        img_wrap = tk.Frame(host, bg="#1C2026")
        img_wrap.pack(fill="both", expand=True, padx=10, pady=8)
        host.update_idletasks()
        pw = max(480, host.winfo_width() - 40)
        ph = max(320, host.winfo_height() - 210)
        try:
            im = self._load_preview_pil(path)
            res_str = f"{im.width}×{im.height}"
            im.thumbnail((pw, ph), Image.LANCZOS)
            self._right_preview_ref = ImageTk.PhotoImage(im)
            lbl = tk.Label(img_wrap, image=self._right_preview_ref, bg="#1C2026", cursor="hand2")
            lbl.pack(expand=True)
            lbl.bind("<Double-Button-1>", lambda _e: self._set_view_mode("full"))
        except Exception:
            res_str = ""
            tk.Label(img_wrap, text="无法加载预览图", bg="#1C2026", fg="#9AA2AF").pack(expand=True)

        # 底部拍摄参数信息面板（按文件名顺序只读预览，不自动改写 EXIF）
        specs = extract_frame_shooting_specs(notes, fmeta)
        info = tk.Frame(host, bg=s.surface, padx=14, pady=10)
        info.pack(fill="x")
        spec_items = [
            f"🎞 {rec['filmName']}",
            f"📷 {rec['camera']}",
        ]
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
        tk.Label(info, text="   ·   ".join(spec_items), font=("Microsoft YaHei UI", 9, "bold"), bg=s.surface, fg=s.text, anchor="w").pack(fill="x")

        gps_str = f"📍 GPS：{specs['gps']}" if specs["gps"] else "📍 暂无 GPS 坐标"
        note_str = f"   |   📝 笔记：{specs['note']}" if specs["note"] else ""
        tk.Label(info, text=f"{gps_str}{note_str}", font=("Microsoft YaHei UI", 9), bg=s.surface, fg=s.muted, anchor="w", wraplength=max(420, pw)).pack(fill="x", pady=(4, 6))

        act = tk.Frame(info, bg=s.surface)
        act.pack(fill="x")
        PicasaPillButton(
            act, text="编辑本帧 GPS", icon=self.assets.get_picasa_icon("gps", 15), height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg=s.surface,
            command=lambda: self._edit_single_frame_gps_dialog(rec, frame_no, fmeta),
        ).pack(side="left")
        if specs["gps"] and fmeta:
            PicasaPillButton(
                act, text="在地图中查看", variant="blue", height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg=s.surface,
                command=lambda: self._open_gps_in_map(float(fmeta["latitude"]), float(fmeta["longitude"])),
            ).pack(side="left", padx=6)
        tk.Label(act, text="仅预览匹配 · 点击「手动写入 EXIF+GPS」才写入原图", font=("Microsoft YaHei UI", 8), bg=s.surface, fg="#88909A").pack(side="right")

    def _render_inline_fullscreen_viewer(
        self,
        rec: dict,
        photos: list[Path],
        frame_no: int,
        frame_map: dict[int, list[str]],
        exif_by_frame: dict[int, dict],
    ):
        """模式 3：Picasa 3 风格内嵌全屏暗房看图（支持滚轮缩放 / 100% 检视颗粒 / 旋转 / 标星 / 底部胶片条 / ←→ 翻页）。"""
        path = photos[frame_no - 1]
        fmeta = exif_by_frame.get(frame_no)
        notes = frame_map.get(frame_no, [])
        is_star = str(path.resolve()).lower() in self.store.get_starred_photos()
        self._update_blue_bar_and_tray(rec, frame_no, path, fmeta, notes)

        dark = tk.Frame(self.stage_host, bg="#15181D")
        dark.pack(fill="both", expand=True)

        # 顶部暗房控制条
        top = tk.Frame(dark, bg="#20242B", padx=14, pady=8)
        top.pack(fill="x")
        PicasaPillButton(top, text="← 返回相册 (Esc)", height=28, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg="#20242B", command=self._exit_fullscreen_mode).pack(side="left")
        tk.Label(top, text=f"  #{frame_no:02d} / {len(photos)}   ·   {path.name}   ({rec['filmName']} · {rec['camera']})", font=("Microsoft YaHei UI", 10, "bold"), bg="#20242B", fg="#F0F3F8").pack(side="left", padx=8)

        def _set_zoom(z: float):
            self._full_zoom = z
            self._render_picasa_album_wall()

        PicasaPillButton(top, text="下一张 ›", height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg="#20242B", command=lambda: self._step_selected_photo(1)).pack(side="right", padx=2)
        PicasaPillButton(top, text="‹ 上一张", height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg="#20242B", command=lambda: self._step_selected_photo(-1)).pack(side="right", padx=2)
        PicasaPillButton(top, text="分栏预览", height=28, radius=7, font=("Microsoft YaHei UI", 9), parent_bg="#20242B", command=lambda: self._set_view_mode("split")).pack(side="right", padx=4)
        PicasaPillButton(top, text="200%", active=(self._full_zoom == 2.0), height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: _set_zoom(2.0)).pack(side="right", padx=2)
        PicasaPillButton(top, text="100%", active=(self._full_zoom == 1.0), height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: _set_zoom(1.0)).pack(side="right", padx=2)
        PicasaPillButton(top, text="适应窗口", active=(self._full_zoom == 0.0), height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: _set_zoom(0.0)).pack(side="right", padx=2)
        PicasaPillButton(top, text="↻ 90°", height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: self._shortcut_rotate_selected(90)).pack(side="right", padx=2)
        PicasaPillButton(top, text=("★ 已标星" if is_star else "☆ 标星(S)"), active=is_star, height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=self._shortcut_star_selected).pack(side="right", padx=4)

        # 全屏大图画布（支持鼠标滚轮在 适应 / 100% / 150% / 200% 之间缩放）
        img_box = tk.Frame(dark, bg="#15181D")
        img_box.pack(fill="both", expand=True, padx=14, pady=6)
        self.stage_host.update_idletasks()
        fw = max(840, self.stage_host.winfo_width() - 60)
        fh = max(420, self.stage_host.winfo_height() - 210)
        try:
            im = self._load_preview_pil(path)
            if self._full_zoom == 0.0:
                im.thumbnail((fw, fh), Image.LANCZOS)
            else:
                zw = max(1, int(im.width * self._full_zoom))
                zh = max(1, int(im.height * self._full_zoom))
                # 居中裁切显示放大区域（高速检视胶片颗粒与对焦锐度）
                im = im.resize((zw, zh), Image.LANCZOS)
                if zw > fw or zh > fh:
                    cx, cy = zw // 2, zh // 2
                    im = im.crop((max(0, cx - fw // 2), max(0, cy - fh // 2), min(zw, cx + fw // 2), min(zh, cy + fh // 2)))
            self._full_preview_ref = ImageTk.PhotoImage(im)
            lbl = tk.Label(img_box, image=self._full_preview_ref, bg="#15181D")
            lbl.pack(expand=True)

            def _on_wheel_zoom(e):
                levels = [0.0, 1.0, 1.5, 2.0]
                idx = levels.index(self._full_zoom) if self._full_zoom in levels else 0
                nxt = max(0, min(len(levels) - 1, idx + (1 if e.delta > 0 else -1)))
                if levels[nxt] != self._full_zoom:
                    _set_zoom(levels[nxt])

            lbl.bind("<MouseWheel>", _on_wheel_zoom)
        except Exception:
            tk.Label(img_box, text="无法加载照片", bg="#15181D", fg="#9AA2AF").pack(expand=True)

        # Picasa 3 标志性底部胶片条（显示当前帧前后相邻 11 帧，点击即切）
        strip = tk.Frame(dark, bg="#1B1F26", height=64, pady=5)
        strip.pack(fill="x")
        strip.pack_propagate(False)
        strip_inner = tk.Frame(strip, bg="#1B1F26")
        strip_inner.pack(anchor="center")
        self._filmstrip_refs.clear()
        lo = max(1, frame_no - 5)
        hi = min(len(photos), lo + 10)
        lo = max(1, hi - 10)
        for idx in range(lo, hi + 1):
            p = photos[idx - 1]
            is_cur = idx == frame_no
            holder = tk.Frame(strip_inner, bg="#009EFF" if is_cur else "#303642", padx=2 if is_cur else 1, pady=2 if is_cur else 1, cursor="hand2")
            holder.pack(side="left", padx=3)
            try:
                tk_ti = self._get_cached_thumb(p, 68, 46)
                self._filmstrip_refs.append(tk_ti)
                tl = tk.Label(holder, image=tk_ti, bg="#101216", width=68, height=46)
            except Exception:
                tl = tk.Label(holder, text=f"#{idx}", bg="#101216", fg="#9AA2AF", width=8, height=3)
            tl.pack()
            tl.bind("<Button-1>", lambda _e, f=idx, fp=p: (setattr(self, "selected_frame_no", f), setattr(self, "selected_photo_path", fp), self._render_picasa_album_wall()))

        # 底部拍摄参数 + GPS 暗房信息条
        specs = extract_frame_shooting_specs(notes, fmeta)
        spec_parts = [f"第 #{frame_no:02d} 张（按文件名顺序匹配）", f"🎞 {rec['filmName']}", f"📷 {rec['camera']}"]
        for k, pre in [("lens", "镜头 "), ("aperture", "光圈 "), ("shutter", "快门 "), ("iso", "")]:
            if specs[k]:
                spec_parts.append(f"{pre}{specs[k]}")
        if specs["gps"]:
            spec_parts.append(f"📍 {specs['gps']}")
        if specs["note"]:
            spec_parts.append(f"📝 {specs['note']}")

        foot = tk.Frame(dark, bg="#20242B", padx=16, pady=7)
        foot.pack(fill="x")
        tk.Label(foot, text="   ·   ".join(spec_parts), font=("Microsoft YaHei UI", 9), bg="#20242B", fg="#E6EBF2", anchor="w").pack(side="left", fill="x", expand=True)
        PicasaPillButton(foot, text="编辑本帧 GPS", icon=self.assets.get_picasa_icon("gps", 15), height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: self._edit_single_frame_gps_dialog(rec, frame_no, fmeta)).pack(side="right", padx=4)
        if specs["gps"] and fmeta:
            PicasaPillButton(foot, text="看地图", variant="blue", height=28, radius=7, font=("Microsoft YaHei UI", 8), parent_bg="#20242B", command=lambda: self._open_gps_in_map(float(fmeta["latitude"]), float(fmeta["longitude"]))).pack(side="right", padx=4)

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

        outer, card = make_picasa_card(dlg, s, padx=16, pady=14)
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
        PicasaPillButton(row, text="保存卷信息", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_save).pack(side="left")
        PicasaPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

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

        outer, card = make_picasa_card(dlg, s, padx=14, pady=12)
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
        PicasaPillButton(row, text="确认归入胶卷相册", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        PicasaPillButton(row, text="直接浏览其他文件夹...", variant="blue", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._link_folder_for_roll(phone_rec))).pack(side="left", padx=8)
        PicasaPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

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

        outer, card = make_picasa_card(dlg, s, padx=14, pady=12)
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
        PicasaPillButton(row, text="确认绑定到此文件夹", variant="green", height=30, radius=7, font=("Microsoft YaHei UI", 9, "bold"), parent_bg=s.surface, command=_bind).pack(side="left")
        PicasaPillButton(row, text="去扫码同步新记录", variant="blue", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=lambda: (dlg.destroy(), self._switch_tab("sync"))).pack(side="left", padx=8)
        PicasaPillButton(row, text="取消", height=30, radius=7, font=("Microsoft YaHei UI", 9), parent_bg=s.surface, command=dlg.destroy).pack(side="right")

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
        if preview["mismatch"]:
            messagebox.showwarning(
                "帧数不匹配 · 已中止写入",
                f"当前目录共有 {preview['jpg_count']} 张 JPG，但记录了 {preview['exif_entry_count']} 帧（最大帧号 #{preview['max_frame']}）。\n\n"
                "为防止 GPS 坐标与拍摄时间错标到错误照片，系统已拒绝自动写入。",
            )
            return
        gps_cnt = sum(1 for e in frame_exif if e.get("latitude") is not None)
        sample_pairs = preview.get("sample") or []
        sample_txt = "，".join(f"#{fno:02d} → {fname}" for fno, fname in sample_pairs) if sample_pairs else "（无）"
        ok = messagebox.askyesno(
            "写入前预览 · 确认批量写入 EXIF + GPS？",
            f"目标目录：{album_dir}\n将原子替换写入：{preview['jpg_count']} 张 JPG（含 GPS {gps_cnt} 帧）\n示例映射：{sample_txt}\n\n是否继续？",
        )
        if not ok:
            return
        written, gps_written, skipped, failed = write_roll_exif(album_dir, rec, frame_exif)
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

        card_outer, card = make_picasa_card(dlg, s, padx=16, pady=14)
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
        PicasaPillButton(btn_row, text="保存 GPS", variant="green", height=28, radius=7, parent_bg=s.surface, command=_do_save).pack(side="left")
        PicasaPillButton(btn_row, text="清除本帧 GPS", height=28, radius=7, parent_bg=s.surface, command=_do_clear).pack(side="left", padx=8)
        PicasaPillButton(btn_row, text="取消", height=28, radius=7, parent_bg=s.surface, command=dlg.destroy).pack(side="right")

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

        card_outer, card = make_picasa_card(dlg, s, padx=16, pady=14)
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
        PicasaPillButton(btn_row, text="批量应用 GPS", variant="green", height=28, radius=7, parent_bg=s.surface, command=_apply).pack(side="left")
        PicasaPillButton(btn_row, text="取消", height=28, radius=7, parent_bg=s.surface, command=dlg.destroy).pack(side="right")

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

        hdr = tk.Frame(self.stage_host, bg=s.bg, padx=20, pady=12)
        hdr.pack(fill="x")
        ic = self.assets.get_picasa_icon("gps", 36)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 12))
        col = tk.Frame(hdr, bg=s.bg)
        col.pack(side="left", fill="x", expand=True)
        tk.Label(col, text=f"{rec['filmName']} — GPS 帧级坐标工作台", font=("Georgia", 13, "bold"), bg=s.bg, fg=s.text).pack(anchor="w")
        tk.Label(col, text=f"相机：{rec['camera']}  ·  已标记 GPS：{gps_cnt} / {total_frames} 帧  ·  双击任意帧编辑或粘贴地图链接", font=("Microsoft YaHei UI", 8), bg=s.bg, fg=s.muted).pack(anchor="w")
        PicasaPillButton(hdr, text="批量设GPS", icon=self.assets.get_picasa_icon("gps", 14), command=lambda: self._batch_set_gps_dialog(rec), height=26, radius=6, parent_bg=s.bg).pack(side="right", padx=3)
        PicasaPillButton(hdr, text="导入GPX", icon=self.assets.get_picasa_icon("import_gpx", 14), command=lambda: self._import_gpx_for_roll(rec), height=26, radius=6, parent_bg=s.bg).pack(side="right", padx=3)

        tbl_outer, tbl_box = make_picasa_card(self.stage_host, s, padx=6, pady=6)
        tbl_outer.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        cols = ("frame", "photo", "lat", "lon", "time", "note")
        tree = ttk.Treeview(tbl_box, columns=cols, show="headings", style="RollEase.Treeview")
        for cid, cname, cw in [("frame", "帧号", 62), ("photo", "对应成片文件", 170), ("lat", "纬度 (Lat)", 112), ("lon", "经度 (Lon)", 112), ("time", "拍摄时间", 140), ("note", "帧备注", 220)]:
            tree.heading(cid, text=cname)
            tree.column(cid, width=cw, anchor="center" if cid in ("frame", "lat", "lon") else "w")
        vsb = PicasaScrollbar(tbl_box, command=tree.yview, width=12, parent_bg=s.surface)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        for fno in range(1, total_frames + 1):
            fm = exif_by_frame.get(fno)
            photo_name = photos[fno - 1].name if fno <= len(photos) else "（未关联成片）"
            lat_s = f"{float(fm['latitude']):.6f}" if (fm and fm.get("latitude") is not None) else "—"
            lon_s = f"{float(fm['longitude']):.6f}" if (fm and fm.get("longitude") is not None) else "—"
            ts_s = datetime.datetime.fromtimestamp(int(fm["timestampMs"]) / 1000.0).strftime("%Y-%m-%d %H:%M") if (fm and fm.get("timestampMs")) else "—"
            notes_txt = " ; ".join(([str(fm["note"])] if (fm and fm.get("note")) else []) + frame_map.get(fno, []))
            tree.insert("", "end", iid=str(fno), values=(f"#{fno:02d}", photo_name, lat_s, lon_s, ts_s, notes_txt))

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
                p = photos[fno - 1] if fno <= len(photos) else None
                self._update_blue_bar_and_tray(rec, fno, p, exif_by_frame.get(fno), frame_map.get(fno, []))

        tree.bind("<<TreeviewSelect>>", _on_sel)
        tree.bind("<Double-1>", _edit_sel)

    def _render_stock_tab(self):
        s = self.skin
        films = self.store.get_films(in_stock_only=True)
        wrap = tk.Frame(self.stage_host, bg=s.bg, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        hdr = tk.Frame(wrap, bg=s.bg)
        hdr.pack(fill="x", pady=(0, 10))
        ic = self.assets.get_picasa_icon("film_stock", 32)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"在库胶卷总览（共 {len(films)} 卷）", font=("Georgia", 13, "bold"), bg=s.bg, fg=s.text).pack(side="left")

        outer, box = make_picasa_card(wrap, s, padx=6, pady=6)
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
        ic = self.assets.get_picasa_icon("camera", 32)
        if ic:
            tk.Label(hdr, image=ic, bg=s.bg).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text=f"我的相机库（共 {len(cams)} 台）", font=("Georgia", 13, "bold"), bg=s.bg, fg=s.text).pack(side="left")

        for cam in cams:
            outer, card = make_picasa_card(wrap, s, padx=14, pady=10)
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
        wrap = tk.Frame(self.stage_host, bg=s.bg, padx=20, pady=14)
        wrap.pack(fill="both", expand=True)

        lan_outer, lan_card = make_picasa_card(wrap, s, padx=18, pady=14)
        lan_outer.pack(fill="x", pady=(0, 12))
        hdr = tk.Frame(lan_card, bg=s.surface)
        hdr.pack(fill="x", pady=(0, 6))
        ic = self.assets.get_picasa_icon("sync", 28)
        if ic:
            tk.Label(hdr, image=ic, bg=s.surface).pack(side="left", padx=(0, 10))
        tk.Label(hdr, text="局域网 Wi-Fi 扫码自动同步（免注册、不经云端）", font=("Microsoft YaHei UI", 11, "bold"), bg=s.surface, fg=s.text).pack(side="left")
        tk.Label(lan_card, text="开启后，用手机「不胶虑 → 设置 → 局域网扫码同步」或系统相机一扫下方二维码，即可自动双向合并胶卷库存、相机、装拍记录与帧级 GPS。", font=("Microsoft YaHei UI", 8), bg=s.surface, fg=s.muted).pack(anchor="w", pady=(0, 10))

        lan_row = tk.Frame(lan_card, bg=s.surface)
        lan_row.pack(fill="x")
        running = self.lan_server.is_running
        PicasaPillButton(
            lan_row, text="停止局域网服务" if running else "启动局域网扫码同步",
            variant="silver" if running else "green", height=30, radius=7, parent_bg=s.surface, command=self._toggle_lan_sync,
        ).pack(side="left")

        if running:
            tk.Label(lan_row, text=f"  地址：{self.lan_server.url}    |    6 位动态 PIN：{self.lan_server.pin}", font=("Consolas", 10, "bold"), bg=s.surface, fg=s.text).pack(side="left", padx=12)
            PicasaPillButton(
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
            tk.Label(qr_info, text="📷 手机一扫自动双向同步", font=("Microsoft YaHei UI", 11, "bold"), bg=s.surface_alt, fg=s.text).pack(anchor="w")
            tk.Label(
                qr_info,
                text=(
                    "1. 确保手机与电脑连接同一个 Wi-Fi 局域网\n"
                    "2. 打开手机「不胶虑 → 设置 → 局域网扫码同步」或直接用系统相机扫码\n"
                    "3. 自动合并胶卷库存、相机库、装拍记录与全部帧级 GPS 坐标\n"
                    f"4. 动态配对 PIN：{self.lan_server.pin}（输错 5 次自动重置）"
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

        wd_outer, card = make_picasa_card(wrap, s, padx=18, pady=14)
        wd_outer.pack(fill="x")
        tk.Label(card, text="☁ 个人 WebDAV 云盘（坚果云 / NAS）与本地成片总根目录", font=("Microsoft YaHei UI", 10, "bold"), bg=s.surface, fg=s.text).pack(anchor="w", pady=(0, 8))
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
                PicasaPillButton(row, text="选择目录", height=25, radius=6, parent_bg=s.surface, command=lambda e=ent: self._pick_dir_into(e)).pack(side="left", padx=(6, 0))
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
        PicasaPillButton(btn_row, text="保存配置", height=28, radius=7, parent_bg=s.surface, command=lambda: _save_cfg(False)).pack(side="left")
        PicasaPillButton(btn_row, text="WebDAV 双向合并", variant="blue", height=28, radius=7, parent_bg=s.surface, command=lambda: (_save_cfg(True), self._sync_webdav())).pack(side="left", padx=8)
        PicasaPillButton(btn_row, text="导出本地 JSON", height=28, radius=7, parent_bg=s.surface, command=self._export_json_file).pack(side="right")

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
