# -*- coding: utf-8 -*-
"""
RollEase Desktop — 胶卷库存、相机库、局域网扫码同步与 WebDAV 云同步 Mixin。
"""
from __future__ import annotations

import datetime
import json
import threading
import tkinter as tk
from pathlib import Path
from tkinter import (
    filedialog,
    messagebox,
    ttk,
)
from PIL import (
    Image,
    ImageTk,
)
from desktop_assets import fmt_date
from glass_theme import (
    ClassicPillButton,
    ClassicScrollbar,
    apply_windows_glass,
    make_classic_card,
)
from i18n import tx
from lan_sync import list_lan_ipv4_candidates
from sync_store import (
    DesktopStore,
    FILM_ICON_DIR,
    protect_secret,
    unprotect_secret,
)


class SyncStockMixin:
    def _add_film_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title("新增胶卷库存")
        dlg.transient(self)
        apply_windows_glass(dlg)
        card, foot = self._build_dialog_chrome(dlg, title="新增胶卷库存", subtitle="新增批次自动生成稳定同步 ID，并随下次同步回流手机", icon_name="film_stock")

        catalog_names = sorted(getattr(self.assets, "_name_to_key", {}).keys())
        v_name = tk.StringVar()
        v_fmt = tk.StringVar(value="135")
        v_cnt = tk.StringVar(value="1")
        v_loc = tk.StringVar(value="冰箱")
        v_exp = tk.StringVar(value=(datetime.date.today() + datetime.timedelta(days=365)).strftime("%Y-%m-%d"))
        v_price = tk.StringVar()
        v_note = tk.StringVar()

        tk.Label(card, text="胶卷型号", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        ttk.Combobox(card, textvariable=v_name, values=catalog_names, font=self._font(9)).pack(fill="x", ipady=2)

        r1 = tk.Frame(card, bg="#FFFFFF")
        r1.pack(fill="x", pady=(8, 0))
        for ci, (lt, vv, vals) in enumerate([("画幅", v_fmt, ["135", "120", "4×5"]), ("数量(卷)", v_cnt, None), ("存放位置", v_loc, ["冰箱", "防潮箱", "常温"])]):
            r1.columnconfigure(ci, weight=1)
            fc = tk.Frame(r1, bg="#FFFFFF")
            fc.grid(row=0, column=ci, sticky="ew", padx=(0 if ci == 0 else 6, 0))
            tk.Label(fc, text=lt, font=self._font(8, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
            if vals:
                ttk.Combobox(fc, textvariable=vv, values=vals, font=self._font(9)).pack(fill="x", ipady=2)
            else:
                self._make_styled_entry(fc, textvariable=vv, font=self._font(9))[0].pack(fill="x")

        r2 = tk.Frame(card, bg="#FFFFFF")
        r2.pack(fill="x", pady=(8, 0))
        for ci, (lt, vv) in enumerate([("有效期 (YYYY-MM-DD)", v_exp), ("单价", v_price)]):
            r2.columnconfigure(ci, weight=1)
            fc = tk.Frame(r2, bg="#FFFFFF")
            fc.grid(row=0, column=ci, sticky="ew", padx=(0 if ci == 0 else 6, 0))
            tk.Label(fc, text=lt, font=self._font(8, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
            self._make_styled_entry(fc, textvariable=vv, font=self._font(9))[0].pack(fill="x")

        tk.Label(card, text="备注", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(8, 3))
        self._make_styled_entry(card, textvariable=v_note, font=self._font(9))[0].pack(fill="x")

        def _save():
            nm = v_name.get().strip()
            if not nm:
                messagebox.showwarning("提示", "请填写胶卷型号。", parent=dlg)
                return
            try:
                cnt = max(1, int(v_cnt.get().strip() or "1"))
            except ValueError:
                cnt = 1
            exp_ms = None
            es = v_exp.get().strip()
            if es:
                try:
                    dt = datetime.datetime.strptime(es, "%Y-%m-%d")
                    exp_ms = int(dt.timestamp() * 1000)
                except ValueError:
                    pass
            price_val = None
            ps = v_price.get().strip()
            if ps:
                try:
                    price_val = float(ps)
                except ValueError:
                    pass
            self.store.add_film_batch(nm, v_fmt.get(), cnt, exp_ms, v_loc.get(), price_val, v_note.get())
            dlg.destroy()
            self._refresh_view()

        ClassicPillButton(foot, text="保存入库", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_save).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=540, min_h=430)

    def _add_camera_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title("添加相机")
        dlg.transient(self)
        apply_windows_glass(dlg)
        card, foot = self._build_dialog_chrome(dlg, title="添加相机", subtitle="支持自动匹配 36 款原厂品牌 LOGO", icon_name="camera")

        v_name = tk.StringVar()
        v_fmt = tk.StringVar(value="135")
        v_logo = tk.StringVar(value="")
        v_note = tk.StringVar()
        logo_keys = [""] + sorted(p.stem[4:] for p in FILM_ICON_DIR.glob("cam_*.webp"))

        tk.Label(card, text="相机名称", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        self._make_styled_entry(card, textvariable=v_name, font=self._font(10))[0].pack(fill="x")

        r1 = tk.Frame(card, bg="#FFFFFF")
        r1.pack(fill="x", pady=(8, 0))
        r1.columnconfigure(0, weight=1)
        r1.columnconfigure(1, weight=1)
        fc1 = tk.Frame(r1, bg="#FFFFFF")
        fc1.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        tk.Label(fc1, text="画幅", font=self._font(8, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        ttk.Combobox(fc1, textvariable=v_fmt, values=["135", "120", "4×5", "半格"], font=self._font(9)).pack(fill="x", ipady=2)
        fc2 = tk.Frame(r1, bg="#FFFFFF")
        fc2.grid(row=0, column=1, sticky="ew")
        tk.Label(fc2, text="品牌 LOGO（可留空自动识别）", font=self._font(8, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(0, 3))
        ttk.Combobox(fc2, textvariable=v_logo, values=logo_keys, font=self._font(9)).pack(fill="x", ipady=2)

        tk.Label(card, text="备注", font=self._font(9, "bold"), bg="#FFFFFF", fg="#475362").pack(anchor="w", pady=(8, 3))
        self._make_styled_entry(card, textvariable=v_note, font=self._font(9))[0].pack(fill="x")

        def _save():
            nm = v_name.get().strip()
            if not nm:
                messagebox.showwarning("提示", "请填写相机名称。", parent=dlg)
                return
            lk = v_logo.get().strip() or self.assets.resolve_cam_logo_key(nm)
            self.store.add_camera(nm, v_fmt.get(), lk, v_note.get())
            dlg.destroy()
            self._refresh_view()

        ClassicPillButton(foot, text="保存相机", variant="blue", height=self._px(32), radius=7, font=self._font(9, "bold"), parent_bg="#F5F7FA", command=_save).pack(side="right")
        ClassicPillButton(foot, text="取消", height=self._px(32), radius=7, font=self._font(9), parent_bg="#F5F7FA", command=dlg.destroy).pack(side="right", padx=(0, 8))
        self._center_dialog(dlg, min_w=500, min_h=380)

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
        ClassicPillButton(hdr, text="+ 新增胶卷", variant="blue", height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg, command=self._add_film_dialog).pack(side="right")

        if not films:
            tk.Label(wrap, text="暂无在库胶卷", font=self._font(10), bg=s.bg, fg=s.muted).pack(expand=True)
            return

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
                    "icon_b64": f.get("iconBase64"),
                    "notes": [],
                }
            g = grouped[gkey]
            g["count"] += 1
            if not g["icon_b64"] and f.get("iconBase64"):
                g["icon_b64"] = f.get("iconBase64")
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

            cover_ic = self.assets.get_film_icon(g["name"], self._px(44), icon_base64=g.get("icon_b64")) or self.assets.get_classic_icon("film_stock", self._px(36))
            if cover_ic is not None:
                self._ui_refs.append(cover_ic)
                tk.Label(card, image=cover_ic, bg=s.surface).pack(side="left", padx=(0, self._px(12)))

            # 右侧：快速 -1 / 卷数徽章 / +1
            ctrl_r = tk.Frame(card, bg=s.surface)
            ctrl_r.pack(side="right", padx=(self._px(10), 0))
            ClassicPillButton(
                ctrl_r, text="−", width=self._px(26), height=self._px(24), radius=5, font=self._font(9, "bold"), parent_bg=s.surface,
                command=lambda n=g["name"], fm=g["format"], lo=g["location"]: (self.store.adjust_film_group_count(n, fm, lo, -1), self._refresh_view()),
            ).pack(side="left")
            tk.Label(
                ctrl_r, text=f"× {g['count']} 卷", font=self._font(9, "bold"),
                bg="#EDF4FB", fg="#25648B", padx=self._px(10), pady=self._px(3),
                highlightbackground="#C3D7EA", highlightthickness=1,
            ).pack(side="left", padx=4)
            ClassicPillButton(
                ctrl_r, text="+", width=self._px(26), height=self._px(24), radius=5, font=self._font(9, "bold"), parent_bg=s.surface,
                command=lambda n=g["name"], fm=g["format"], lo=g["location"]: (self.store.adjust_film_group_count(n, fm, lo, 1), self._refresh_view()),
            ).pack(side="left")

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
        ClassicPillButton(hdr, text="+ 添加相机", variant="blue", height=self._px(28), radius=6, font=self._font(9, "bold"), parent_bg=s.bg, command=self._add_camera_dialog).pack(side="right")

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
            ClassicPillButton(
                card, text="删除", height=self._px(24), radius=5, font=self._font(8), parent_bg=s.surface,
                command=lambda c=cam: (self.store.delete_camera(c["syncId"]), self._refresh_view()) if messagebox.askyesno("确认删除", f"确定删除相机「{c['name']}」？\n（删除会同步到手机端）") else None,
            ).pack(side="right")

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

            # 多网卡 IP 选择器（避开 Clash/TUN 虚拟网卡导致手机扫完连不上）
            cands = list_lan_ipv4_candidates()
            ip_labels = [lbl for _, lbl in cands]
            cur_ip_idx = 0
            for idx_ip, (ip_v, _lbl) in enumerate(cands):
                if ip_v == self.lan_server.display_ip:
                    cur_ip_idx = idx_ip
                    break
            nic_row = tk.Frame(qr_info, bg=s.surface_alt)
            nic_row.pack(anchor="w", fill="x", pady=(8, 0))
            tk.Label(nic_row, text="广播网卡：", font=self._font(8), bg=s.surface_alt, fg=s.muted).pack(side="left")
            nic_var = tk.StringVar(value=ip_labels[cur_ip_idx])
            nic_cb = ttk.Combobox(nic_row, textvariable=nic_var, values=ip_labels, state="readonly", width=30, font=("Consolas", 8))
            nic_cb.pack(side="left", padx=(4, 0))

            def _on_nic_pick(_e=None):
                sel_lbl = nic_var.get()
                for ip_v, lbl_v in cands:
                    if lbl_v == sel_lbl:
                        self.lan_server.set_display_ip(ip_v)
                        self._switch_tab("sync")
                        break

            nic_cb.bind("<<ComboboxSelected>>", _on_nic_pick)

        log_text = "\n".join(self._lan_logs[-4:]) if self._lan_logs else "等待手机扫码连接..."
        self._lan_log_lbl = tk.Label(
            lan_card, text=log_text, font=("Consolas", 8), bg=s.surface_alt, fg=s.muted,
            justify="left", anchor="w", padx=10, pady=6,
        )
        if running or self._lan_logs:
            self._lan_log_lbl.pack(fill="x", pady=(10, 0))

        wd_outer, card = make_classic_card(wrap, s, padx=18, pady=14)
        wd_outer.pack(fill="x")
        wd_hdr = tk.Frame(card, bg=s.surface)
        wd_hdr.pack(fill="x", pady=(0, 8))
        tk.Label(wd_hdr, text="个人 WebDAV 云盘（坚果云 / NAS）与本地成片总根目录", font=("Microsoft YaHei UI", 10, "bold"), bg=s.surface, fg=s.text).pack(side="left")
        last_wd_ms = int(self.store.get_setting("last_webdav_sync_ms", "0") or 0)
        last_wd_txt = datetime.datetime.fromtimestamp(last_wd_ms / 1000.0).strftime("%Y-%m-%d %H:%M") if last_wd_ms > 0 else "从未同步"
        tk.Label(wd_hdr, text=f"上次云同步：{last_wd_txt}", font=self._font(8), bg="#EDF4FB", fg="#25648B", padx=8, pady=2).pack(side="right")
        fields = [
            ("wd_url", "WebDAV 服务器地址", "https://dav.jianguoyun.com/dav/"),
            ("wd_user", "WebDAV 账号 / 邮箱", ""),
            ("wd_pass", "WebDAV 应用密码", ""),
            ("wd_path", "同步文件名", "FilmStock/filmstock_backup.json"),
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

        wd_status_var = tk.StringVar(value="")
        btn_row = tk.Frame(card, bg=s.surface)
        btn_row.pack(fill="x", pady=(12, 0))
        ClassicPillButton(btn_row, text="保存配置", height=28, radius=7, parent_bg=s.surface, command=lambda: _save_cfg(False)).pack(side="left")
        ClassicPillButton(btn_row, text="测试连接", height=28, radius=7, parent_bg=s.surface, command=lambda: (_save_cfg(True), self._test_webdav(wd_status_var))).pack(side="left", padx=(8, 0))
        ClassicPillButton(btn_row, text="WebDAV 双向合并", variant="blue", height=28, radius=7, parent_bg=s.surface, command=lambda: (_save_cfg(True), self._sync_webdav(wd_status_var))).pack(side="left", padx=8)
        ClassicPillButton(btn_row, text="导出本地 JSON", height=28, radius=7, parent_bg=s.surface, command=self._export_json_file).pack(side="right")
        tk.Label(card, textvariable=wd_status_var, font=self._font(8), bg=s.surface, fg="#25648B", anchor="w").pack(fill="x", pady=(6, 0))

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

    def _test_webdav(self, status_var: tk.StringVar | None = None):
        url = self.store.get_setting("wd_url", "").rstrip("/")
        user = self.store.get_setting("wd_user", "")
        pwd = unprotect_secret(self.store.get_setting("wd_pass", ""))
        if status_var is not None:
            status_var.set("正在测试 WebDAV 连接…")

        def _worker():
            ok, msg = DesktopStore.webdav_test_connection(url, user, pwd)
            def _done():
                if status_var is not None:
                    status_var.set(msg)
                if ok:
                    messagebox.showinfo("WebDAV 测试成功", msg)
                else:
                    messagebox.showerror("WebDAV 测试失败", msg)
            self._post_ui(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _sync_webdav(self, status_var: tk.StringVar | None = None):
        url = self.store.get_setting("wd_url", "").rstrip("/")
        user = self.store.get_setting("wd_user", "")
        pwd = unprotect_secret(self.store.get_setting("wd_pass", ""))
        rel = self.store.get_setting("wd_path", "FilmStock/filmstock_backup.json").lstrip("/")
        if not url or not user or not pwd:
            messagebox.showwarning("配置不完整", "请先填写 WebDAV 地址、账号与应用密码。")
            return
        if status_var is not None:
            status_var.set("正在后台与 WebDAV 双向合并…")
        db_p = self.store.db_path

        def _worker():
            try:
                bg_store = DesktopStore(db_p)
                try:
                    res = bg_store.webdav_bidirectional_sync(url, user, pwd, rel)
                finally:
                    bg_store.conn.close()
                err = None
            except Exception as e:
                res = None
                err = str(e)

            def _done():
                if err:
                    if status_var is not None:
                        status_var.set(f"同步失败：{err}")
                    messagebox.showerror("WebDAV 同步失败", err)
                    return
                diff_txt = f"新增记录 {res.get('added_records', 0)} · 更新 {res.get('updated_records', 0)} · 删除 {res.get('deleted_records', 0)}"
                if status_var is not None:
                    status_var.set(f"同步完成（{diff_txt}）")
                messagebox.showinfo(
                    "WebDAV 双向合并成功",
                    f"已完成云端拉取合并并上传最新 Sync v4：\n{url}/{rel}\n"
                    f"在库胶卷 {res['in_stock']} 卷 · 装拍记录 {res['records']} 条 · 相机 {res['cameras']} 台 · 冲扫店 {res.get('labs', 0)} 家 · GPS 帧 {res.get('exif_frames', 0)}\n"
                    f"本次变动：{diff_txt}",
                )
                self._refresh_view()
            self._post_ui(_done)

        threading.Thread(target=_worker, daemon=True).start()
