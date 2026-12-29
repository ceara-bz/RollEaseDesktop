# -*- coding: utf-8 -*-
"""
RollEase Desktop — 相册弹窗与导出工具 Mixin（卷信息、关联、底片页对齐、接触印样、EXIF 卡片、帧笔记、关于）。
"""
from __future__ import annotations

import json
import threading
import tkinter as tk
import urllib.request
import webbrowser
from pathlib import Path
from tkinter import (
    filedialog,
    messagebox,
    ttk,
)
from PIL import (
    Image,
    ImageOps,
    ImageTk,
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
from desktop_assets import fmt_date
from export_sheets import (
    export_contact_sheet_poster,
    export_exif_border_card,
    render_contact_sheet_image,
)
from glass_theme import (
    ClassicCheckToggle,
    ClassicPillButton,
    ClassicScrollbar,
    ClassicSegmentedBar,
    apply_windows_glass,
    make_classic_card,
    make_classic_sunken_pane,
)
from sync_store import (
    APP_VERSION,
    classify_roll_bucket,
    extract_frame_shooting_specs,
    list_roll_photos,
    parse_notes_by_frame,
    preview_roll_exif_mapping,
    write_roll_exif,
)


class AlbumDialogsMixin:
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

    def _edit_roll_meta_dialog(self, rec: dict):
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(f"编辑卷信息 — {rec['filmName']}")
        dlg.transient(self)
        apply_windows_glass(dlg)

        card, foot = self._build_dialog_chrome(
            dlg,
            title=f"编辑卷信息 — {rec['filmName']}",
            subtitle="编辑本卷胶卷型号、画幅、相机、状态、冲扫店、费用与整卷备注",
            icon_name="roll_folder",
        )

        raw_cam_edit = str(rec.get("camera") or "").strip()
        v_film = tk.StringVar(value=rec.get("filmName") or "")
        v_fmt = tk.StringVar(value=rec.get("filmFormat") or "135")
        v_cam = tk.StringVar(value="" if raw_cam_edit == "待匹配相机" else raw_cam_edit)
        v_lab = tk.StringVar(value=rec.get("labName") or "")
        v_proc = tk.StringVar(value=rec.get("processType") or "")
        v_cost = tk.StringVar(value="" if rec.get("developCost") is None else str(rec.get("developCost")))
        v_pp = tk.StringVar(value=rec.get("pushPull") or "")
        v_note = tk.StringVar(value=rec.get("shootNote") or "")
        v_stage = tk.IntVar(value=int(rec.get("stage") or (2 if rec.get("finished") else 0)))

        tk.Label(card, text="胶卷型号", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        b0, e0 = self._make_styled_entry(card, textvariable=v_film, font=self._font(10))
        b0.pack(fill="x")
        e0.focus_set()

        r_cf = tk.Frame(card, bg="#FFFFFF")
        r_cf.pack(fill="x", pady=(8, 0))
        r_cf.columnconfigure(0, weight=3)
        r_cf.columnconfigure(1, weight=1)
        f_cam = tk.Frame(r_cf, bg="#FFFFFF")
        f_cam.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        tk.Label(f_cam, text="拍摄相机", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        self._make_styled_entry(f_cam, textvariable=v_cam, font=self._font(10))[0].pack(fill="x")
        f_fmt = tk.Frame(r_cf, bg="#FFFFFF")
        f_fmt.grid(row=0, column=1, sticky="ew")
        tk.Label(f_fmt, text="画幅", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        ttk.Combobox(f_fmt, textvariable=v_fmt, values=["135", "120", "4×5", "半格"], state="normal", font=self._font(9)).pack(fill="x", ipady=2)

        r_st = tk.Frame(card, bg="#FFFFFF")
        r_st.pack(fill="x", pady=(8, 0))
        tk.Label(r_st, text="当前阶段", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(side="left", padx=(0, 10))
        for st_val, st_lbl in ((0, "在拍"), (1, "冲扫中"), (2, "已成片")):
            tk.Radiobutton(r_st, text=st_lbl, variable=v_stage, value=st_val, bg="#FFFFFF", fg="#2A3038", font=self._font(9), activebackground="#FFFFFF").pack(side="left", padx=6)

        tk.Label(card, text="冲扫店", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(8, 3))
        labs = self.store.get_lab_profiles()
        if labs:
            lab_cb = ttk.Combobox(card, textvariable=v_lab, values=[l["name"] for l in labs], font=self._font(9))
            lab_cb.pack(fill="x", ipady=2)
        else:
            self._make_styled_entry(card, textvariable=v_lab, font=self._font(10))[0].pack(fill="x")

        r_lp = tk.Frame(card, bg="#FFFFFF")
        r_lp.pack(fill="x", pady=(8, 0))
        for col_i in range(3):
            r_lp.columnconfigure(col_i, weight=1)
        for col_i, (lbl_t, var_t, hint_vals) in enumerate([
            ("冲洗工艺", v_proc, ["C-41", "ECN-2", "B&W", "E-6"]),
            ("冲扫费用", v_cost, None),
            ("迫冲/减冲", v_pp, ["+1", "+2", "-1"]),
        ]):
            fc = tk.Frame(r_lp, bg="#FFFFFF")
            fc.grid(row=0, column=col_i, sticky="ew", padx=(0 if col_i == 0 else 6, 0))
            tk.Label(fc, text=lbl_t, font=self._font(8, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
            if hint_vals:
                ttk.Combobox(fc, textvariable=var_t, values=hint_vals, font=self._font(9)).pack(fill="x", ipady=2)
            else:
                self._make_styled_entry(fc, textvariable=var_t, font=self._font(9))[0].pack(fill="x")

        tk.Label(card, text="整卷备注", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(8, 3))
        self._make_styled_entry(card, textvariable=v_note, font=self._font(10))[0].pack(fill="x")

        def _save():
            cost_val = None
            cs = v_cost.get().strip()
            if cs:
                try:
                    cost_val = float(cs)
                except ValueError:
                    cost_val = None
            self.store.update_roll_metadata(
                rec["syncId"],
                v_film.get(),
                v_cam.get(),
                v_lab.get(),
                v_note.get(),
                stage=int(v_stage.get()),
                process_type=v_proc.get(),
                develop_cost=cost_val,
                push_pull=v_pp.get(),
                film_format=v_fmt.get(),
            )
            dlg.destroy()
            self._refresh_view()

        ClassicPillButton(foot, text="保存卷信息", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_save).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=560, min_h=520)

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
