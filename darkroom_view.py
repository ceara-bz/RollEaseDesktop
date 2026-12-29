# -*- coding: utf-8 -*-
"""
RollEase Desktop — 翻拍冲扫暗房工作台 Mixin（负片去色罩、吸管、直方图、裁切、批量导出）。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import tkinter as tk
from collections import OrderedDict
from pathlib import Path
from tkinter import (
    filedialog,
    messagebox,
)
from typing import Callable
import numpy as np
from PIL import (
    Image,
    ImageDraw,
    ImageTk,
)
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
from glass_theme import (
    ClassicCheckToggle,
    ClassicHScrollbar,
    ClassicParamSlider,
    ClassicPillButton,
    ClassicProgressBar,
    ClassicScrollbar,
    ClassicSegmentedBar,
    ZoomPanCanvas,
    get_eyedropper_cursor_spec,
    make_classic_card,
    make_eyedropper_icon,
)
from sync_store import DB_PATH, list_roll_photos


class DarkroomMixin:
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
