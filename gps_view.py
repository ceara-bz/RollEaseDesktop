# -*- coding: utf-8 -*-
"""
RollEase Desktop — GPS 地图坐标台与 GPX/CSV 批量写入 Mixin。
"""
from __future__ import annotations

import datetime
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import (
    filedialog,
    messagebox,
    ttk,
)
from glass_theme import (
    ClassicPillButton,
    ClassicScrollbar,
    apply_windows_glass,
    make_classic_card,
)
from offline_map import OfflineVectorMapCanvas
from sync_store import (
    export_roll_gpx,
    import_exif_csv_for_record,
    import_gpx_for_record,
    list_roll_photos,
    parse_gps_text,
    parse_notes_by_frame,
)
from webview_map import (
    WebViewMapWidget,
    is_webview2_available,
)


class GpsMixin:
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
