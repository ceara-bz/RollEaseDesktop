# -*- coding: utf-8 -*-
"""
RollEase Desktop — 本地 SQLite 存储、Sync v4 双向合并引擎与 WebDAV 同步模块。
帧号笔记 / GPX / CSV / EXIF 纯函数已拆分至 exif_gpx.py 并在此处重新导出以保持向后兼容。
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from version import APP_VERSION

SYNC_FORMAT_VERSION = 4

# 源码运行时数据放脚本目录；PyInstaller 打包后 __file__ 在临时解包目录，
# 必须把数据库放在 exe 同目录，否则退出后数据丢失。
BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DB_PATH = BASE_DIR / "rollease_desktop.db"
_BUNDLED_ICON_DIR = RESOURCE_DIR / "assets" / "icons"
_LOCAL_ICON_DIR = BASE_DIR / "assets" / "icons"
_SIBLING_ICON_DIR = BASE_DIR.parent / "FilmStock" / "app" / "src" / "main" / "res" / "drawable-nodpi"
FILM_ICON_DIR = (
    _BUNDLED_ICON_DIR
    if _BUNDLED_ICON_DIR.exists()
    else (_LOCAL_ICON_DIR if _LOCAL_ICON_DIR.exists() else _SIBLING_ICON_DIR)
)

from exif_gpx import (
    PHOTO_EXTS,
    _GPS_NOTE_RE,
    _deg_to_dms_rational,
    _natural_sort_key,
    classify_roll_bucket,
    current_camera_name,
    export_roll_gpx,
    extract_frame_shooting_specs,
    extract_gps_entries_from_shoot_note,
    has_shooting_record,
    import_exif_csv_for_record,
    import_gpx_for_record,
    list_roll_frame_pairs,
    list_roll_photos,
    parse_gps_text,
    parse_notes_by_frame,
    preview_roll_exif_mapping,
    resolve_camera_for_frame,
    write_roll_exif,
)


def protect_secret(plain: str) -> str:
    """使用 Windows DPAPI（CryptProtectData）加密敏感密码；非 Windows 环境安全回退。"""
    if not plain:
        return ""
    if plain.startswith("dpapi:"):
        return plain
    if os.name != "nt":
        return plain
    try:
        import base64
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = plain.encode("utf-8")
        buf = ctypes.create_string_buffer(raw, len(raw))
        blob_in = DATA_BLOB(len(raw), buf)
        blob_out = DATA_BLOB()
        if ctypes.windll.crypt32.CryptProtectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
            try:
                enc = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                return "dpapi:" + base64.b64encode(enc).decode("ascii")
            finally:
                ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    except Exception:
        pass
    return plain


def unprotect_secret(stored: str) -> str:
    """解密 Windows DPAPI 密文；兼容旧版明文存储平滑迁移。"""
    if not stored:
        return ""
    if not stored.startswith("dpapi:"):
        return stored
    if os.name != "nt":
        return ""
    try:
        import base64
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        raw = base64.b64decode(stored[6:])
        buf = ctypes.create_string_buffer(raw, len(raw))
        blob_in = DATA_BLOB(len(raw), buf)
        blob_out = DATA_BLOB()
        if ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
            try:
                return ctypes.string_at(blob_out.pbData, blob_out.cbData).decode("utf-8")
            finally:
                ctypes.windll.kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return ""
    return ""


def now_ms() -> int:
    return int(time.time() * 1000)


_SCHEMA_LOCK = threading.Lock()


class DesktopStore:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path), timeout=10.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout=8000")
        with _SCHEMA_LOCK:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema()

    def _init_schema(self):
        c = self.conn.cursor()
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS films (
                syncId TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                format TEXT,
                storedDateMillis INTEGER NOT NULL,
                expiryDateMillis INTEGER NOT NULL,
                location TEXT NOT NULL,
                note TEXT,
                addedAtMillis INTEGER NOT NULL,
                status INTEGER NOT NULL DEFAULT 0,
                purchasePrice REAL,
                updatedAtMillis INTEGER NOT NULL,
                productionDateMillis INTEGER,
                iconBase64 TEXT,
                deletedAtMillis INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS cameras (
                syncId TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                format TEXT NOT NULL DEFAULT '135',
                note TEXT,
                logoKey TEXT,
                createdAtMillis INTEGER NOT NULL,
                updatedAtMillis INTEGER NOT NULL,
                deletedAtMillis INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS load_records (
                syncId TEXT PRIMARY KEY,
                filmId INTEGER NOT NULL DEFAULT 0,
                filmName TEXT NOT NULL,
                expiryDateMillis INTEGER NOT NULL,
                loadedDateMillis INTEGER NOT NULL,
                camera TEXT NOT NULL,
                finished INTEGER NOT NULL DEFAULT 0,
                finishedDateMillis INTEGER,
                createdAtMillis INTEGER NOT NULL,
                stage INTEGER NOT NULL DEFAULT 0,
                labName TEXT,
                sentToLabDateMillis INTEGER,
                processType TEXT,
                developCost REAL,
                shotCount INTEGER NOT NULL DEFAULT 0,
                totalFrames INTEGER NOT NULL DEFAULT 36,
                pushPull TEXT,
                shootNote TEXT,
                filmPrice REAL,
                updatedAtMillis INTEGER NOT NULL,
                albumRelPath TEXT,
                filmFormat TEXT,
                remoteId INTEGER,
                deletedAtMillis INTEGER NOT NULL DEFAULT 0,
                albumUpdatedAtMillis INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS kv_settings (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS frame_exif_logs (
                recordId INTEGER NOT NULL,
                frame INTEGER NOT NULL,
                timestampMs INTEGER NOT NULL DEFAULT 0,
                latitude REAL,
                longitude REAL,
                camera TEXT NOT NULL DEFAULT '',
                note TEXT,
                updatedAtMillis INTEGER NOT NULL DEFAULT 0,
                recordSyncId TEXT,
                deletedAtMillis INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (recordId, frame)
            );

            CREATE TABLE IF NOT EXISTS lab_profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                scanner TEXT,
                priceText TEXT,
                updatedAtMillis INTEGER NOT NULL DEFAULT 0,
                deletedAtMillis INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # 兼容旧库平滑迁移：补充 filmFormat / remoteId / updatedAtMillis 字段（幂等防并发重复加列）
        existing_cols = {r["name"] for r in c.execute("PRAGMA table_info(load_records)").fetchall()}
        if "filmFormat" not in existing_cols:
            try:
                c.execute("ALTER TABLE load_records ADD COLUMN filmFormat TEXT")
            except sqlite3.OperationalError:
                pass
        if "remoteId" not in existing_cols:
            try:
                c.execute("ALTER TABLE load_records ADD COLUMN remoteId INTEGER")
            except sqlite3.OperationalError:
                pass
        if "deletedAtMillis" not in existing_cols:
            try:
                c.execute("ALTER TABLE load_records ADD COLUMN deletedAtMillis INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        if "albumUpdatedAtMillis" not in existing_cols:
            try:
                c.execute("ALTER TABLE load_records ADD COLUMN albumUpdatedAtMillis INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        if "standaloneArchive" not in existing_cols:
            try:
                c.execute("ALTER TABLE load_records ADD COLUMN standaloneArchive INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        exif_cols = {r["name"] for r in c.execute("PRAGMA table_info(frame_exif_logs)").fetchall()}
        if "updatedAtMillis" not in exif_cols:
            try:
                c.execute("ALTER TABLE frame_exif_logs ADD COLUMN updatedAtMillis INTEGER NOT NULL DEFAULT 0")
                c.execute("UPDATE frame_exif_logs SET updatedAtMillis = timestampMs WHERE updatedAtMillis = 0")
            except sqlite3.OperationalError:
                pass
        film_cols = {r["name"] for r in c.execute("PRAGMA table_info(films)").fetchall()}
        if "productionDateMillis" not in film_cols:
            try:
                c.execute("ALTER TABLE films ADD COLUMN productionDateMillis INTEGER")
            except sqlite3.OperationalError:
                pass
        if "iconBase64" not in film_cols:
            try:
                c.execute("ALTER TABLE films ADD COLUMN iconBase64 TEXT")
            except sqlite3.OperationalError:
                pass
        if "deletedAtMillis" not in film_cols:
            try:
                c.execute("ALTER TABLE films ADD COLUMN deletedAtMillis INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        cam_cols = {r["name"] for r in c.execute("PRAGMA table_info(cameras)").fetchall()}
        if "deletedAtMillis" not in cam_cols:
            try:
                c.execute("ALTER TABLE cameras ADD COLUMN deletedAtMillis INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        if "recordSyncId" not in exif_cols:
            try:
                c.execute("ALTER TABLE frame_exif_logs ADD COLUMN recordSyncId TEXT")
                c.execute(
                    """
                    UPDATE frame_exif_logs
                       SET recordSyncId = (
                           SELECT lr.syncId FROM load_records lr
                            WHERE lr.remoteId = frame_exif_logs.recordId
                            LIMIT 1
                       )
                     WHERE recordSyncId IS NULL
                    """
                )
            except sqlite3.OperationalError:
                pass
        if "deletedAtMillis" not in exif_cols:
            try:
                c.execute("ALTER TABLE frame_exif_logs ADD COLUMN deletedAtMillis INTEGER NOT NULL DEFAULT 0")
            except sqlite3.OperationalError:
                pass
        self.conn.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT v FROM kv_settings WHERE k = ?", (key,)).fetchone()
        return row["v"] if row else default

    def set_setting(self, key: str, value: str):
        self.conn.execute(
            "INSERT INTO kv_settings(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
            (key, value),
        )
        self.conn.commit()

    def get_films(self, in_stock_only: bool = True, include_deleted: bool = False) -> list[dict[str, Any]]:
        clauses = []
        if in_stock_only:
            clauses.append("status = 0")
        if not include_deleted:
            clauses.append("COALESCE(deletedAtMillis, 0) = 0")
        sql = "SELECT * FROM films" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY expiryDateMillis ASC"
        return [dict(r) for r in self.conn.execute(sql).fetchall()]

    def get_cameras(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM cameras"
        if not include_deleted:
            sql += " WHERE COALESCE(deletedAtMillis, 0) = 0"
        sql += " ORDER BY createdAtMillis DESC"
        rows = self.conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def get_lab_profiles(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM lab_profiles"
        if not include_deleted:
            sql += " WHERE COALESCE(deletedAtMillis, 0) = 0"
        sql += " ORDER BY updatedAtMillis DESC, name ASC"
        return [dict(r) for r in self.conn.execute(sql).fetchall()]

    def get_load_records(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        if include_deleted:
            sql = "SELECT * FROM load_records ORDER BY COALESCE(finishedDateMillis, loadedDateMillis) DESC"
        else:
            sql = "SELECT * FROM load_records WHERE COALESCE(deletedAtMillis, 0) = 0 ORDER BY COALESCE(finishedDateMillis, loadedDateMillis) DESC"
        rows = self.conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def get_all_frame_exif_logs(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM frame_exif_logs"
        if not include_deleted:
            sql += " WHERE COALESCE(deletedAtMillis, 0) = 0"
        sql += " ORDER BY recordId ASC, frame ASC"
        rows = self.conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def get_frame_exif_for_record(self, record: dict[str, Any], include_deleted: bool = False) -> list[dict[str, Any]]:
        sid = str(record.get("syncId") or "").strip()
        rid = record.get("remoteId")
        del_clause = "" if include_deleted else "COALESCE(deletedAtMillis, 0) = 0 AND "
        if sid and rid is not None:
            rows = self.conn.execute(
                f"""
                SELECT * FROM frame_exif_logs
                 WHERE {del_clause}(recordSyncId = ? OR (COALESCE(recordSyncId, '') = '' AND recordId = ?))
                 ORDER BY frame ASC
                """,
                (sid, int(rid)),
            ).fetchall()
            return [dict(r) for r in rows]
        if sid:
            rows = self.conn.execute(
                f"SELECT * FROM frame_exif_logs WHERE {del_clause}recordSyncId = ? ORDER BY frame ASC",
                (sid,),
            ).fetchall()
            return [dict(r) for r in rows]
        if rid is None:
            return []
        rows = self.conn.execute(
            f"SELECT * FROM frame_exif_logs WHERE {del_clause}recordId = ? ORDER BY frame ASC",
            (int(rid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def _sync_gps_into_shoot_note(self, record_id: int, frame: int, lat: float | None, lon: float | None, record_sync_id: str | None = None, ts_ms: int | None = None) -> None:
        """将桌面端写入/清除的帧级 GPS 双向同步回 load_records.shootNote（手机端笔记页直接可见）。"""
        cur = self.conn.cursor()
        row = None
        if record_sync_id:
            row = cur.execute("SELECT syncId, shootNote FROM load_records WHERE syncId = ?", (record_sync_id,)).fetchone()
        if row is None:
            row = cur.execute("SELECT syncId, shootNote FROM load_records WHERE remoteId = ?", (int(record_id),)).fetchone()
        if row is None:
            return
        sid = str(row["syncId"])
        old_note = str(row["shootNote"] or "")
        lines = old_note.splitlines()
        target_tag = f"第{int(frame)}张"
        upd_ts = int(ts_ms or now_ms())
        gps_str = f"GPS {lat:.6f},{lon:.6f}" if (lat is not None and lon is not None) else ""
        replaced = False
        new_lines: list[str] = []
        for ln in lines:
            if not replaced and target_tag in ln and ln.strip().startswith("["):
                replaced = True
                # 先剥离旧的 GPS 标记
                cleaned = re.sub(r"\s*[·|]\s*GPS[:\s]+-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?", "", ln, flags=re.IGNORECASE)
                cleaned = re.sub(r"GPS[:\s]+-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*[·|]?\s*", "", cleaned, flags=re.IGNORECASE)
                if gps_str:
                    cleaned = cleaned.replace("]", f" · {gps_str}]", 1)
                new_lines.append(cleaned)
            else:
                new_lines.append(ln)
        if not replaced and gps_str:
            date_s = datetime.datetime.fromtimestamp(upd_ts / 1000.0).strftime("%m/%d")
            new_lines.append(f"[{date_s} · {target_tag} · {gps_str}]")
        new_note = "\n".join(new_lines)
        if new_note != old_note:
            cur.execute(
                "UPDATE load_records SET shootNote = ?, updatedAtMillis = ? WHERE syncId = ?",
                (new_note.strip() or None, upd_ts, sid),
            )

    def upsert_frame_exif_entries(self, entries: list[dict[str, Any]], sync_to_note: bool = False) -> int:
        cur = self.conn.cursor()
        # 预建 syncId <-> remoteId 双向映射，彻底防止 recordId 漂移导致 GPS 脱钩
        sid_to_rid: dict[str, int] = {}
        rid_to_sid: dict[int, str] = {}
        for lr in cur.execute("SELECT syncId, remoteId FROM load_records").fetchall():
            lr_sid = str(lr["syncId"])
            if lr["remoteId"] is not None:
                lr_rid = int(lr["remoteId"])
                sid_to_rid[lr_sid] = lr_rid
                rid_to_sid[lr_rid] = lr_sid

        changed = 0
        for e in entries:
            rec_sid = (str(e.get("recordSyncId") or "").strip()) or None
            raw_rid = e.get("recordId", -1)
            rid = int(raw_rid) if raw_rid is not None else -1
            if rec_sid and rec_sid in sid_to_rid:
                rid = sid_to_rid[rec_sid]
            elif not rec_sid and rid in rid_to_sid:
                rec_sid = rid_to_sid[rid]
            frame = int(e.get("frame", 0))
            if rid < 0 or frame <= 0:
                continue
            ts = int(e.get("timestampMs") or 0)
            lat = e.get("latitude")
            lon = e.get("longitude")
            cam = (e.get("camera") or "").strip()
            note = (e.get("note") or "").strip() or None
            del_ts = int(e.get("deletedAtMillis") or 0)
            existing = cur.execute(
                "SELECT timestampMs, updatedAtMillis, deletedAtMillis, recordSyncId FROM frame_exif_logs WHERE recordId = ? AND frame = ?",
                (rid, frame),
            ).fetchone()
            upd = int(e.get("updatedAtMillis") or del_ts or ts or now_ms())
            existing_ver = max(
                int(existing["updatedAtMillis"] or 0),
                int(existing["timestampMs"] or 0),
                int(existing["deletedAtMillis"] or 0),
            ) if existing else -1
            if existing is None or upd >= existing_ver:
                cur.execute(
                    """
                    INSERT INTO frame_exif_logs(recordId, frame, timestampMs, latitude, longitude, camera, note, updatedAtMillis, recordSyncId, deletedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(recordId, frame) DO UPDATE SET
                        timestampMs=excluded.timestampMs,
                        latitude=excluded.latitude,
                        longitude=excluded.longitude,
                        camera=excluded.camera,
                        note=excluded.note,
                        updatedAtMillis=excluded.updatedAtMillis,
                        recordSyncId=COALESCE(excluded.recordSyncId, frame_exif_logs.recordSyncId),
                        deletedAtMillis=excluded.deletedAtMillis
                    """,
                    (rid, frame, ts, lat, lon, cam, note, upd, rec_sid, del_ts),
                )
                if sync_to_note:
                    self._sync_gps_into_shoot_note(
                        rid, frame,
                        None if del_ts > 0 else (float(lat) if lat is not None else None),
                        None if del_ts > 0 else (float(lon) if lon is not None else None),
                        record_sync_id=rec_sid,
                        ts_ms=upd,
                    )
                changed += 1
            elif rec_sid and not existing["recordSyncId"]:
                cur.execute(
                    "UPDATE frame_exif_logs SET recordSyncId = ? WHERE recordId = ? AND frame = ?",
                    (rec_sid, rid, frame),
                )
        self.conn.commit()
        return changed

    def set_frame_gps(
        self,
        record_id: int,
        frame: int,
        latitude: float,
        longitude: float,
        camera: str = "",
        timestamp_ms: int | None = None,
        note: str | None = None,
        record_sync_id: str | None = None,
    ) -> None:
        """写入或更新单帧 GPS 坐标（关联 recordSyncId 并双向回写 shootNote）。"""
        cur = self.conn.cursor()
        rec_sid = record_sync_id
        if not rec_sid:
            lr = cur.execute("SELECT syncId FROM load_records WHERE remoteId = ?", (int(record_id),)).fetchone()
            if lr:
                rec_sid = str(lr["syncId"])
        row = cur.execute(
            "SELECT timestampMs, camera, note FROM frame_exif_logs WHERE recordId = ? AND frame = ?",
            (int(record_id), int(frame)),
        ).fetchone()
        ts = timestamp_ms if timestamp_ms is not None else (row["timestampMs"] if row else now_ms())
        upd = now_ms()
        cam = camera or (row["camera"] if row else "")
        final_note = note if note is not None else (row["note"] if row else None)
        cur.execute(
            """
            INSERT INTO frame_exif_logs(recordId, frame, timestampMs, latitude, longitude, camera, note, updatedAtMillis, recordSyncId, deletedAtMillis)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            ON CONFLICT(recordId, frame) DO UPDATE SET
                timestampMs=excluded.timestampMs,
                latitude=excluded.latitude,
                longitude=excluded.longitude,
                camera=CASE WHEN excluded.camera != '' THEN excluded.camera ELSE frame_exif_logs.camera END,
                note=COALESCE(excluded.note, frame_exif_logs.note),
                updatedAtMillis=excluded.updatedAtMillis,
                recordSyncId=COALESCE(excluded.recordSyncId, frame_exif_logs.recordSyncId),
                deletedAtMillis=0
            """,
            (int(record_id), int(frame), int(ts), float(latitude), float(longitude), cam, final_note, upd, rec_sid),
        )
        self._sync_gps_into_shoot_note(int(record_id), int(frame), float(latitude), float(longitude), record_sync_id=rec_sid, ts_ms=upd)
        self.conn.commit()

    def batch_set_roll_gps(
        self,
        record_id: int,
        frame_start: int,
        frame_end: int,
        latitude: float,
        longitude: float,
        camera: str = "",
    ) -> int:
        """为整卷或指定帧区间（含首尾）批量写入 GPS 坐标。"""
        lo = max(1, min(int(frame_start), int(frame_end)))
        hi = max(lo, int(frame_end))
        count = 0
        for fno in range(lo, hi + 1):
            self.set_frame_gps(record_id, fno, latitude, longitude, camera=camera)
            count += 1
        return count

    def clear_frame_gps(self, record_id: int, frame: int, record_sync_id: str | None = None) -> None:
        """清除单帧 GPS 坐标（写入墓碑 deletedAtMillis 并移除 shootNote 中的 GPS 标记，防止跨端复活）。"""
        upd = now_ms()
        cur = self.conn.cursor()
        rec_sid = record_sync_id
        if not rec_sid:
            lr = cur.execute("SELECT syncId FROM load_records WHERE remoteId = ?", (int(record_id),)).fetchone()
            if lr:
                rec_sid = str(lr["syncId"])
        cur.execute(
            "UPDATE frame_exif_logs SET latitude = NULL, longitude = NULL, updatedAtMillis = ?, deletedAtMillis = ?, recordSyncId = COALESCE(recordSyncId, ?) WHERE recordId = ? AND frame = ?",
            (upd, upd, rec_sid, int(record_id), int(frame)),
        )
        self._sync_gps_into_shoot_note(int(record_id), int(frame), None, None, record_sync_id=rec_sid, ts_ms=upd)
        self.conn.commit()

    # ---------------- 桌面端库存 / 相机 / 冲扫店 CRUD（完整墓碑支持双向同步） ----------------

    def add_film_batch(
        self,
        name: str,
        fmt: str = "135",
        count: int = 1,
        expiry_ms: int | None = None,
        location: str = "冰箱",
        price: float | None = None,
        note: str | None = None,
    ) -> int:
        """新增 N 卷库存胶卷，生成稳定 syncId 供双端同步。"""
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("请输入胶卷型号")
        n = max(1, min(100, int(count)))
        ts = now_ms()
        exp = int(expiry_ms) if expiry_ms else (ts + 365 * 24 * 3600 * 1000)
        loc = (location or "冰箱").strip()
        nt = (note or "").strip() or None
        for i in range(n):
            sid = f"film-{uuid.uuid4().hex[:16]}"
            self.conn.execute(
                """
                INSERT INTO films(syncId, name, format, storedDateMillis, expiryDateMillis, location,
                                  note, addedAtMillis, status, purchasePrice, updatedAtMillis, deletedAtMillis)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, 0)
                """,
                (sid, clean_name, (fmt or "135").strip(), ts, exp, loc, nt, ts + i, price, ts + i),
            )
        self.conn.commit()
        return n

    def adjust_film_group_count(self, name: str, fmt: str, location: str, delta: int) -> int:
        """按 (型号, 画幅, 位置) 快捷 +1 / -1 调整在库卷数；减卷写 deletedAtMillis 墓碑防止同步复活。"""
        cur = self.conn.cursor()
        ts = now_ms()
        if delta > 0:
            sample = cur.execute(
                "SELECT expiryDateMillis, purchasePrice, note, iconBase64 FROM films WHERE name = ? AND COALESCE(format,'135') = ? AND location = ? AND status = 0 AND COALESCE(deletedAtMillis,0) = 0 ORDER BY expiryDateMillis ASC LIMIT 1",
                (name, fmt, location),
            ).fetchone()
            exp = int(sample["expiryDateMillis"]) if sample else (ts + 365 * 24 * 3600 * 1000)
            price = sample["purchasePrice"] if sample else None
            note = sample["note"] if sample else None
            icon_b64 = sample["iconBase64"] if sample else None
            for i in range(int(delta)):
                sid = f"film-{uuid.uuid4().hex[:16]}"
                cur.execute(
                    """
                    INSERT INTO films(syncId, name, format, storedDateMillis, expiryDateMillis, location,
                                      note, addedAtMillis, status, purchasePrice, updatedAtMillis, iconBase64, deletedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, 0)
                    """,
                    (sid, name, fmt, ts, exp, location, note, ts + i, price, ts + i, icon_b64),
                )
            self.conn.commit()
            return int(delta)
        elif delta < 0:
            rows = cur.execute(
                "SELECT syncId FROM films WHERE name = ? AND COALESCE(format,'135') = ? AND location = ? AND status = 0 AND COALESCE(deletedAtMillis,0) = 0 ORDER BY expiryDateMillis ASC LIMIT ?",
                (name, fmt, location, abs(int(delta))),
            ).fetchall()
            for r in rows:
                cur.execute(
                    "UPDATE films SET deletedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?",
                    (ts, ts, r["syncId"]),
                )
            self.conn.commit()
            return -len(rows)
        return 0

    def add_camera(self, name: str, fmt: str = "135", logo_key: str | None = None, note: str | None = None) -> str:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("请输入相机名称")
        ts = now_ms()
        sid = f"cam-{uuid.uuid4().hex[:16]}"
        self.conn.execute(
            """
            INSERT INTO cameras(syncId, name, format, note, logoKey, createdAtMillis, updatedAtMillis, deletedAtMillis)
            VALUES(?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (sid, clean_name, (fmt or "135").strip(), (note or "").strip() or None, (logo_key or "").strip() or None, ts, ts),
        )
        self.conn.commit()
        return sid

    def delete_camera(self, sync_id: str) -> None:
        ts = now_ms()
        self.conn.execute(
            "UPDATE cameras SET deletedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?",
            (ts, ts, sync_id),
        )
        self.conn.commit()

    def upsert_lab_profile(self, name: str, scanner: str = "", price_text: str = "", lab_id: str | None = None) -> str:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("请输入冲扫店名称")
        ts = now_ms()
        lid = (lab_id or "").strip() or f"lab-{uuid.uuid4().hex[:16]}"
        self.conn.execute(
            """
            INSERT INTO lab_profiles(id, name, scanner, priceText, updatedAtMillis, deletedAtMillis)
            VALUES(?, ?, ?, ?, ?, 0)
            ON CONFLICT(id) DO UPDATE SET
                name=excluded.name, scanner=excluded.scanner, priceText=excluded.priceText,
                updatedAtMillis=excluded.updatedAtMillis, deletedAtMillis=0
            """,
            (lid, clean_name, scanner.strip(), price_text.strip(), ts),
        )
        self.conn.commit()
        return lid

    def delete_lab_profile(self, lab_id: str) -> None:
        ts = now_ms()
        self.conn.execute(
            "UPDATE lab_profiles SET deletedAtMillis = ?, updatedAtMillis = ? WHERE id = ?",
            (ts, ts, lab_id),
        )
        self.conn.commit()

    def set_record_album_path(self, sync_id: str, rel_or_abs_path: str | None):
        ts = now_ms()
        self.conn.execute(
            "UPDATE load_records SET albumRelPath = ?, albumUpdatedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?",
            (rel_or_abs_path, ts, ts, sync_id),
        )
        self.conn.commit()

    def import_local_photo_folders(self, root_dir: Path) -> tuple[int, int]:
        """
        Classic 风格本地成片文件夹导入：
        - 若所选目录本身直接包含照片，则导入该目录为 1 卷相册；
        - 若所选目录是总目录，则自动扫描其下最多 2 层包含照片的子文件夹，一次性全部导入左侧胶卷树！
        返回 (新增或更新的卷数, 总照片张数)。
        """
        import hashlib

        root = root_dir.resolve()
        if not root.exists() or not root.is_dir():
            return 0, 0

        candidate_dirs: list[tuple[Path, list[Path]]] = []
        direct_photos = list_roll_photos(root)
        if direct_photos:
            candidate_dirs.append((root, direct_photos))
        else:
            for sub in sorted(root.iterdir(), key=lambda x: x.name.lower()):
                if not sub.is_dir() or sub.name.startswith("."):
                    continue
                sub_photos = list_roll_photos(sub)
                if sub_photos:
                    candidate_dirs.append((sub, sub_photos))
                else:
                    for sub2 in sorted(sub.iterdir(), key=lambda x: x.name.lower()):
                        if sub2.is_dir() and not sub2.name.startswith("."):
                            p2 = list_roll_photos(sub2)
                            if p2:
                                candidate_dirs.append((sub2, p2))

        imported_rolls = 0
        total_photos = 0
        cur = self.conn.cursor()
        for folder, photos in candidate_dirs:
            abs_str = str(folder.resolve())
            # 优先检查是否已有卷关联了此文件夹
            existing = cur.execute(
                "SELECT syncId, remoteId FROM load_records WHERE albumRelPath = ?",
                (abs_str,),
            ).fetchone()
            # 用目录内最早照片的修改时间作为该卷拍摄/冲扫日期
            try:
                oldest_ms = int(min(p.stat().st_mtime for p in photos) * 1000)
            except Exception:
                oldest_ms = now_ms()
            ts = now_ms()
            if existing:
                cur.execute(
                    "UPDATE load_records SET shotCount = ?, totalFrames = MAX(totalFrames, ?), updatedAtMillis = ? WHERE syncId = ?",
                    (len(photos), len(photos), ts, existing["syncId"]),
                )
            else:
                digest = hashlib.sha1(abs_str.lower().encode("utf-8")).hexdigest()
                sid = "local-" + digest[:12]
                local_rid = -(int(digest[:7], 16) % 1_000_000 + 1)
                cur.execute(
                    """
                    INSERT INTO load_records(
                        syncId, filmId, filmName, expiryDateMillis, loadedDateMillis, camera,
                        finished, finishedDateMillis, createdAtMillis, stage, labName,
                        shotCount, totalFrames, pushPull, shootNote, filmPrice,
                        updatedAtMillis, albumRelPath, filmFormat, remoteId
                    )
                    VALUES(?, 0, ?, ?, ?, ?, 1, ?, ?, 2, NULL, ?, ?, NULL, NULL, NULL, ?, ?, '135', ?)
                    ON CONFLICT(syncId) DO UPDATE SET
                        shotCount=excluded.shotCount,
                        totalFrames=MAX(load_records.totalFrames, excluded.totalFrames),
                        albumRelPath=excluded.albumRelPath,
                        updatedAtMillis=excluded.updatedAtMillis
                    """,
                    (sid, folder.name, oldest_ms, oldest_ms, "", oldest_ms, oldest_ms, len(photos), len(photos), ts, abs_str, local_rid),
                )
            imported_rolls += 1
            total_photos += len(photos)
        self.conn.commit()
        return imported_rolls, total_photos

    def update_roll_metadata(
        self,
        sync_id: str,
        film_name: str,
        camera: str,
        lab_name: str | None = None,
        shoot_note: str | None = None,
        stage: int | None = None,
        process_type: str | None = None,
        develop_cost: float | None = None,
        push_pull: str | None = None,
        film_format: str | None = None,
    ) -> None:
        """在电脑端直接编辑某卷的胶卷型号、画幅、相机、状态、冲扫店、工艺、费用、迫冲与备注。"""
        ts = now_ms()
        if stage is None and process_type is None and develop_cost is None and push_pull is None and film_format is None:
            self.conn.execute(
                """
                UPDATE load_records
                   SET filmName = ?, camera = ?, labName = ?, shootNote = ?, updatedAtMillis = ?
                 WHERE syncId = ?
                """,
                (
                    film_name.strip() or "未命名胶卷",
                    camera.strip(),
                    (lab_name or "").strip() or None,
                    (shoot_note or "").strip() or None,
                    ts,
                    sync_id,
                ),
            )
        else:
            row = self.conn.execute("SELECT stage, finished, finishedDateMillis, sentToLabDateMillis FROM load_records WHERE syncId = ?", (sync_id,)).fetchone()
            new_stage = int(stage) if stage is not None else (int(row["stage"]) if row else 0)
            new_fin = 1 if new_stage == 2 else 0
            fin_ts = (row["finishedDateMillis"] if (row and row["finishedDateMillis"]) else ts) if new_fin else None
            sent_ts = (row["sentToLabDateMillis"] if (row and row["sentToLabDateMillis"]) else ts) if new_stage >= 1 else None
            self.conn.execute(
                """
                UPDATE load_records
                   SET filmName = ?, camera = ?, labName = ?, shootNote = ?,
                       stage = ?, finished = ?, finishedDateMillis = ?, sentToLabDateMillis = ?,
                       processType = ?, developCost = ?, pushPull = ?,
                       filmFormat = COALESCE(?, filmFormat), updatedAtMillis = ?
                 WHERE syncId = ?
                """,
                (
                    film_name.strip() or "未命名胶卷",
                    camera.strip(),
                    (lab_name or "").strip() or None,
                    (shoot_note or "").strip() or None,
                    new_stage,
                    new_fin,
                    fin_ts,
                    sent_ts,
                    (process_type or "").strip() or None,
                    develop_cost,
                    (push_pull or "").strip() or None,
                    (film_format or "").strip() or None,
                    ts,
                    sync_id,
                ),
            )
        self.conn.commit()

    def upsert_frame_note_line(
        self,
        sync_id: str,
        frame_no: int,
        focal: str = "",
        aperture: str = "",
        shutter: str = "",
        iso: str = "",
        note_text: str = "",
    ) -> str:
        """就地更新或追加单帧笔记行（与 Android ShootNoteCodec 互通，保留原有 GPS 并刷新 updatedAtMillis）。"""
        row = self.conn.execute("SELECT shootNote FROM load_records WHERE syncId = ?", (sync_id,)).fetchone()
        if not row:
            return ""
        old_note = str(row["shootNote"] or "")
        date_s = datetime.datetime.now().strftime("%m/%d")
        parts = [date_s, f"第{int(frame_no)}张"]
        if focal.strip():
            f_s = focal.strip()
            parts.append(f_s if f_s.lower().endswith("mm") else f"{f_s}mm")
        if aperture.strip():
            a_s = aperture.strip()
            parts.append(a_s if a_s.lower().startswith("f/") else f"f/{a_s}")
        if shutter.strip():
            parts.append(shutter.strip())
        if iso.strip():
            i_s = iso.strip()
            parts.append(i_s if i_s.upper().startswith("ISO") else f"ISO{i_s}")
        new_line = f"[{' · '.join(parts)}]" + (f" {note_text.strip()}" if note_text.strip() else "")

        target_tag = f"第{int(frame_no)}张"
        lines = [ln for ln in old_note.splitlines() if ln.strip()]
        replaced = False
        for i, ln in enumerate(lines):
            if target_tag in ln and ln.strip().startswith("["):
                gm = _GPS_NOTE_RE.search(ln)
                if gm and "GPS" not in new_line.upper():
                    new_line = new_line.replace("]", f" · GPS {gm.group(1)},{gm.group(2)}]", 1)
                lines[i] = new_line
                replaced = True
                break
        if not replaced:
            lines.append(new_line)
        merged = "\n".join(lines)
        self.conn.execute(
            "UPDATE load_records SET shootNote = ?, updatedAtMillis = ? WHERE syncId = ?",
            (merged, now_ms(), sync_id),
        )
        self.conn.commit()
        return merged

    def bind_phone_roll_to_local_folder(self, local_sync_id: str, phone_sync_id: str) -> str:
        """
        将手机同步过来的拍摄记录（胶卷、相机、冲扫店、笔记与帧级 GPS）绑定到已导入的本地成片文件夹：
        把 local_sync_id 的 albumRelPath 转移到 phone_sync_id，并清理临时的 local-* 占位记录。
        返回绑定后生效的 syncId（即 phone_sync_id）。
        """
        cur = self.conn.cursor()
        local_row = cur.execute("SELECT * FROM load_records WHERE syncId = ?", (local_sync_id,)).fetchone()
        phone_row = cur.execute("SELECT * FROM load_records WHERE syncId = ?", (phone_sync_id,)).fetchone()
        if not local_row or not phone_row:
            raise ValueError("未找到对应的本地文件夹记录或手机拍摄记录。")
        album_path = local_row["albumRelPath"]
        ts = now_ms()
        cur.execute(
            "UPDATE load_records SET albumRelPath = ?, albumUpdatedAtMillis = ?, updatedAtMillis = ?, deletedAtMillis = 0 WHERE syncId = ?",
            (album_path, ts, ts, phone_sync_id),
        )
        # 如果本地占位卷里已经手动录过帧级 GPS，也一并迁到手机卷（不覆盖手机已有帧）
        local_rid = local_row["remoteId"]
        phone_rid = phone_row["remoteId"]
        if local_rid is not None and phone_rid is not None:
            cur.execute(
                """
                INSERT OR IGNORE INTO frame_exif_logs(recordId, frame, timestampMs, updatedAtMillis, latitude, longitude, camera, note, recordSyncId, deletedAtMillis)
                SELECT ?, frame, timestampMs, COALESCE(updatedAtMillis, timestampMs, ?), latitude, longitude, camera, note, ?, COALESCE(deletedAtMillis, 0)
                  FROM frame_exif_logs
                 WHERE recordId = ?
                """,
                (phone_rid, ts, phone_sync_id, local_rid),
            )
        if local_sync_id != phone_sync_id and local_sync_id.startswith("local-"):
            if local_rid is not None:
                cur.execute("DELETE FROM frame_exif_logs WHERE recordId = ?", (local_rid,))
            cur.execute("DELETE FROM load_records WHERE syncId = ?", (local_sync_id,))
        self.conn.commit()
        return phone_sync_id

    def archive_local_album_standalone(self, sync_id: str, archived: bool = True) -> None:
        """将无拍摄记录的本地冲扫文件夹直接归档入「胶卷相册」（或撤回至未同步相册），绝不修改原图。"""
        ts = now_ms()
        self.conn.execute(
            "UPDATE load_records SET standaloneArchive = ?, updatedAtMillis = ? WHERE syncId = ?",
            (1 if archived else 0, ts, sync_id),
        )
        self.conn.commit()

    def unbind_roll_folder(self, sync_id: str) -> None:
        """解除某卷手机拍摄记录与本地文件夹的绑定（写 albumUpdatedAtMillis 供跨端 LWW 同步，不删硬盘原图）。"""
        ts = now_ms()
        self.conn.execute(
            "UPDATE load_records SET albumRelPath = NULL, albumUpdatedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?",
            (ts, ts, sync_id),
        )
        self.conn.commit()

    def delete_roll_record(self, sync_id: str) -> None:
        """软删除（tombstone）该卷记录并写入 deletedAtMillis，跨端同步时不会复活；绝不删除硬盘原图。"""
        ts = now_ms()
        cur = self.conn.cursor()
        row = cur.execute("SELECT remoteId FROM load_records WHERE syncId = ?", (sync_id,)).fetchone()
        if row and row["remoteId"] is not None:
            cur.execute("DELETE FROM frame_exif_logs WHERE recordId = ?", (row["remoteId"],))
        if sync_id.startswith("local-"):
            # 纯本地未同步占位卷直接物理清理即可
            cur.execute("DELETE FROM load_records WHERE syncId = ?", (sync_id,))
        else:
            cur.execute(
                "UPDATE load_records SET deletedAtMillis = ?, updatedAtMillis = ?, albumRelPath = NULL, albumUpdatedAtMillis = ? WHERE syncId = ?",
                (ts, ts, ts, sync_id),
            )
        self.conn.commit()

    # ---------------- 星标精选 & 非破坏性预览旋转（纯本地元数据，不改原图） ----------------

    def get_starred_photos(self) -> set[str]:
        raw = self.get_setting("starred_photos_json", "[]")
        try:
            return set(json.loads(raw or "[]"))
        except Exception:
            return set()

    def toggle_photo_star(self, photo_path: Path) -> bool:
        key = str(photo_path.resolve()).lower()
        stars = self.get_starred_photos()
        if key in stars:
            stars.remove(key)
            now_starred = False
        else:
            stars.add(key)
            now_starred = True
        self.set_setting("starred_photos_json", json.dumps(sorted(stars), ensure_ascii=False))
        return now_starred

    def get_photo_rotations(self) -> dict[str, int]:
        raw = self.get_setting("photo_rotations_json", "{}")
        try:
            return {k: int(v) % 360 for k, v in json.loads(raw or "{}").items()}
        except Exception:
            return {}

    def rotate_photo_preview(self, photo_path: Path, delta_deg: int) -> int:
        key = str(photo_path.resolve()).lower()
        rots = self.get_photo_rotations()
        new_deg = (rots.get(key, 0) + int(delta_deg)) % 360
        if new_deg == 0:
            rots.pop(key, None)
        else:
            rots[key] = new_deg
        self.set_setting("photo_rotations_json", json.dumps(rots, ensure_ascii=False))
        return new_deg

    def update_record_note(self, sync_id: str, shoot_note: str):
        ts = now_ms()
        self.conn.execute(
            "UPDATE load_records SET shootNote = ?, updatedAtMillis = ? WHERE syncId = ?",
            (shoot_note.strip() or None, ts, sync_id),
        )
        self.conn.commit()

    def resolve_album_dir(self, album_rel_path: str | None) -> Path | None:
        if not album_rel_path:
            return None
        p = Path(album_rel_path)
        if p.is_absolute():
            return p if p.exists() else None
        root = self.get_setting("album_root", "")
        if root:
            cand = Path(root) / p
            if cand.exists():
                return cand
        return None

    # ---------------- Sync v4 JSON 导出与双向合并 ----------------

    def _build_roll_contact_preview_b64(self, record: dict[str, Any]) -> str | None:
        """为已绑定本地文件夹的正式卷生成轻量横向接触印样条预览（宽 640px、JPEG q=72，约 20–40 KB），供局域网回传手机展示。"""
        album_dir = self.resolve_album_dir(record.get("albumRelPath"))
        if not album_dir:
            return None
        photos = list_roll_photos(album_dir)
        if not photos:
            return None
        sid = str(record.get("syncId") or "").strip()
        if not sid:
            return None
        try:
            cache_dir = BASE_DIR / "thumb_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            safe_sid = re.sub(r"[^A-Za-z0-9_\-]", "_", sid)[:48]
            cache_file = cache_dir / f"roll_prev_{safe_sid}.jpg"
            sig_src = f"{len(photos)}:{photos[0].name}:{int(photos[0].stat().st_mtime_ns)}:{photos[-1].name}"
            meta_file = cache_dir / f"roll_prev_{safe_sid}.sig"
            if cache_file.exists() and meta_file.exists() and meta_file.read_text(encoding="utf-8", errors="ignore") == sig_src:
                return base64.b64encode(cache_file.read_bytes()).decode("ascii")

            from PIL import Image, ImageOps
            n_pick = min(6, len(photos))
            if n_pick == len(photos):
                chosen = photos
            else:
                step = (len(photos) - 1) / max(1, n_pick - 1)
                chosen = [photos[int(round(i * step))] for i in range(n_pick)]

            strip_w, strip_h = 640, 96
            pad = 6
            slot_w = max(40, (strip_w - pad * (n_pick + 1)) // n_pick)
            slot_h = strip_h - pad * 2
            canvas = Image.new("RGB", (strip_w, strip_h), (24, 26, 30))
            loaded_any = False
            for idx, p in enumerate(chosen):
                try:
                    with Image.open(p) as raw_im:
                        im = ImageOps.exif_transpose(raw_im).convert("RGB")
                        im = ImageOps.fit(im, (slot_w, slot_h), method=Image.Resampling.BILINEAR)
                        canvas.paste(im, (pad + idx * (slot_w + pad), pad))
                        loaded_any = True
                except Exception:
                    continue
            if not loaded_any:
                return None
            canvas.save(cache_file, "JPEG", quality=72, optimize=True)
            meta_file.write_text(sig_src, encoding="utf-8")
            return base64.b64encode(cache_file.read_bytes()).decode("ascii")
        except Exception:
            return None

    def build_v4_json_dict(self, include_previews: bool = False) -> dict[str, Any]:
        films_all = self.get_films(in_stock_only=False, include_deleted=True)
        cameras_all = self.get_cameras(include_deleted=True)
        records_all = self.get_load_records(include_deleted=True)
        labs_all = self.get_lab_profiles(include_deleted=True)
        exif_all = self.get_all_frame_exif_logs(include_deleted=True)

        # P0-4: 严格过滤纯本地未绑定占位卷（local-*），绝不泄漏到手机端变成僵尸卷
        records_sync = [r for r in records_all if not str(r.get("syncId") or "").startswith("local-")]
        rid_to_sid = {
            int(r["remoteId"]): str(r["syncId"])
            for r in records_sync
            if r.get("remoteId") is not None and str(r.get("syncId") or "")
        }

        films_active = [f for f in films_all if int(f.get("deletedAtMillis") or 0) == 0]
        cameras_active = [c for c in cameras_all if int(c.get("deletedAtMillis") or 0) == 0]
        labs_active = [l for l in labs_all if int(l.get("deletedAtMillis") or 0) == 0]

        tombstones = {
            "films": {str(f["syncId"]): int(f["deletedAtMillis"]) for f in films_all if int(f.get("deletedAtMillis") or 0) > 0},
            "cameras": {str(c["syncId"]): int(c["deletedAtMillis"]) for c in cameras_all if int(c.get("deletedAtMillis") or 0) > 0},
            "loadRecords": {str(r["syncId"]): int(r["deletedAtMillis"]) for r in records_sync if int(r.get("deletedAtMillis") or 0) > 0},
            "labs": {str(l["id"]): int(l["deletedAtMillis"]) for l in labs_all if int(l.get("deletedAtMillis") or 0) > 0},
            "exifFrames": {},
        }

        exif_payload: list[dict[str, Any]] = []
        for e in exif_all:
            rec_sid = str(e.get("recordSyncId") or "").strip() or rid_to_sid.get(int(e.get("recordId") or -1), "")
            if rec_sid.startswith("local-"):
                continue
            del_ts = int(e.get("deletedAtMillis") or 0)
            if del_ts > 0 and rec_sid:
                tombstones["exifFrames"][f"{rec_sid}#{int(e['frame'])}"] = del_ts
            exif_payload.append(
                {
                    "recordId": e["recordId"],
                    **({"recordSyncId": rec_sid} if rec_sid else {}),
                    "frame": e["frame"],
                    "timestampMs": e["timestampMs"],
                    "updatedAtMillis": int(e.get("updatedAtMillis") or e.get("timestampMs") or 0),
                    "latitude": e["latitude"],
                    "longitude": e["longitude"],
                    "camera": e["camera"],
                    **({"note": e["note"]} if e.get("note") else {}),
                    **({"deletedAtMillis": del_ts} if del_ts > 0 else {}),
                }
            )

        darkroom_prefs: dict[str, str] = {}
        for row in self.conn.execute("SELECT k, v FROM kv_settings WHERE k LIKE 'darkroom_photo_%'").fetchall():
            darkroom_prefs[str(row["k"])] = str(row["v"])
        starred_list = json.loads(self.get_setting("starred_photos_json", "[]") or "[]")

        favs = json.loads(self.get_setting("favorites_json", "[]") or "[]")
        out_dict: dict[str, Any] = {
            "formatVersion": SYNC_FORMAT_VERSION,
            "app": "FilmStock",
            "appVersion": f"Desktop {APP_VERSION}",
            "exportedAtMillis": now_ms(),
            "settings": {
                "thresholdDays": int(self.get_setting("thresholdDays", "30") or 30),
                "remindersEnabled": self.get_setting("remindersEnabled", "1") == "1",
                "favorites": favs,
            },
            "cameras": [
                {
                    "id": idx + 1,
                    "name": c["name"],
                    "format": c["format"],
                    "note": c["note"],
                    "logoKey": c["logoKey"],
                    "createdAtMillis": c["createdAtMillis"],
                    "syncId": c["syncId"],
                    "updatedAtMillis": c["updatedAtMillis"],
                }
                for idx, c in enumerate(cameras_active)
            ],
            "films": [
                {
                    "id": idx + 1,
                    "name": f["name"],
                    "format": f["format"],
                    "storedDateMillis": f["storedDateMillis"],
                    "expiryDateMillis": f["expiryDateMillis"],
                    "location": f["location"],
                    "note": f["note"],
                    # P0-3: 忠实回传手机端自定义胶卷封面，绝不再硬编码为 None
                    "iconBase64": f.get("iconBase64"),
                    "addedAtMillis": f["addedAtMillis"],
                    "status": f["status"],
                    "purchasePrice": f["purchasePrice"],
                    "syncId": f["syncId"],
                    "updatedAtMillis": f["updatedAtMillis"],
                    "productionDateMillis": f.get("productionDateMillis"),
                }
                for idx, f in enumerate(films_active)
            ],
            "loadRecords": [
                {
                    "id": int(r["remoteId"]) if r.get("remoteId") is not None else (idx + 1),
                    "filmId": r["filmId"],
                    "filmName": r["filmName"],
                    "expiryDateMillis": r["expiryDateMillis"],
                    "loadedDateMillis": r["loadedDateMillis"],
                    "camera": r["camera"],
                    "finished": bool(r["finished"]),
                    "finishedDateMillis": r["finishedDateMillis"],
                    "createdAtMillis": r["createdAtMillis"],
                    "stage": r["stage"],
                    "labName": r["labName"],
                    "sentToLabDateMillis": r["sentToLabDateMillis"],
                    "processType": r["processType"],
                    "developCost": r["developCost"],
                    "shotCount": r["shotCount"],
                    "totalFrames": r["totalFrames"],
                    "pushPull": r["pushPull"],
                    "shootNote": r["shootNote"],
                    "filmPrice": r["filmPrice"],
                    "syncId": r["syncId"],
                    "updatedAtMillis": r["updatedAtMillis"],
                    "albumRelPath": r["albumRelPath"],
                    "albumUpdatedAtMillis": int(r.get("albumUpdatedAtMillis") or 0),
                    "deletedAtMillis": int(r.get("deletedAtMillis") or 0),
                    "filmFormat": r.get("filmFormat"),
                }
                for idx, r in enumerate(records_sync)
            ],
            "frameExifLogs": exif_payload,
            "labProfiles": [
                {
                    "id": l["id"],
                    "name": l["name"],
                    "scanner": l.get("scanner") or "",
                    "priceText": l.get("priceText") or "",
                    "updatedAtMillis": int(l.get("updatedAtMillis") or 0),
                }
                for l in labs_active
            ],
            "tombstones": tombstones,
            "desktopPrefs": {
                "starredPhotos": starred_list,
                "darkroomPhotos": darkroom_prefs,
            },
        }
        if include_previews:
            previews: dict[str, str] = {}
            for r in records_sync:
                if int(r.get("deletedAtMillis") or 0) > 0:
                    continue
                if r.get("albumRelPath"):
                    b64 = self._build_roll_contact_preview_b64(r)
                    if b64:
                        previews[str(r["syncId"])] = b64
            if previews:
                out_dict["rollPreviews"] = previews
        return out_dict

    def merge_v4_dict(self, data: dict[str, Any]) -> dict[str, int]:
        """Last-Write-Wins 按 syncId 双向合并，支持 5 类完整墓碑、保留自定义封面与 recordSyncId 关联。"""
        cur = self.conn.cursor()
        tomb = data.get("tombstones") or {}
        tomb_films = {str(k): int(v or 0) for k, v in (tomb.get("films") or {}).items()}
        tomb_cams = {str(k): int(v or 0) for k, v in (tomb.get("cameras") or {}).items()}
        tomb_recs = {str(k): int(v or 0) for k, v in (tomb.get("loadRecords") or {}).items()}
        tomb_labs = {str(k): int(v or 0) for k, v in (tomb.get("labs") or {}).items()}
        tomb_exif = {str(k): int(v or 0) for k, v in (tomb.get("exifFrames") or {}).items()}

        added_films = updated_films = 0
        added_records = updated_records = deleted_records = 0

        # 1. Cameras (含墓碑)
        for sid, del_ts in tomb_cams.items():
            if del_ts <= 0:
                continue
            ex = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM cameras WHERE syncId = ?", (sid,)).fetchone()
            if ex is None:
                cur.execute(
                    "INSERT INTO cameras(syncId, name, format, createdAtMillis, updatedAtMillis, deletedAtMillis) VALUES(?, '', '135', ?, ?, ?)",
                    (sid, del_ts, del_ts, del_ts),
                )
            elif del_ts >= max(int(ex["updatedAtMillis"] or 0), int(ex["deletedAtMillis"] or 0)):
                cur.execute("UPDATE cameras SET deletedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?", (del_ts, del_ts, sid))

        for c in data.get("cameras", []):
            sid = (c.get("syncId") or "").strip() or f"cam-{c.get('id', 0)}-{c.get('createdAtMillis', 0)}"
            upd = int(c.get("updatedAtMillis") or c.get("createdAtMillis") or now_ms())
            rem_del = max(int(c.get("deletedAtMillis") or 0), tomb_cams.get(sid, 0))
            existing = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM cameras WHERE syncId = ?", (sid,)).fetchone()
            if existing is not None:
                ex_del = int(existing["deletedAtMillis"] or 0)
                if ex_del > 0 and ex_del >= max(upd, rem_del):
                    continue
                if rem_del > 0 and rem_del >= max(int(existing["updatedAtMillis"] or 0), ex_del):
                    cur.execute("UPDATE cameras SET deletedAtMillis=?, updatedAtMillis=? WHERE syncId=?", (rem_del, rem_del, sid))
                    continue
            if existing is None or upd >= int(existing["updatedAtMillis"] or 0):
                cur.execute(
                    """
                    INSERT INTO cameras(syncId, name, format, note, logoKey, createdAtMillis, updatedAtMillis, deletedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(syncId) DO UPDATE SET
                        name=excluded.name, format=excluded.format, note=excluded.note,
                        logoKey=excluded.logoKey, updatedAtMillis=excluded.updatedAtMillis,
                        deletedAtMillis=excluded.deletedAtMillis
                    """,
                    (
                        sid, c["name"], c.get("format") or "135", c.get("note"), c.get("logoKey"),
                        int(c.get("createdAtMillis") or now_ms()), upd, rem_del,
                    ),
                )

        # 2. Films (保留 iconBase64 + 墓碑)
        for sid, del_ts in tomb_films.items():
            if del_ts <= 0:
                continue
            ex = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM films WHERE syncId = ?", (sid,)).fetchone()
            if ex is None:
                cur.execute(
                    "INSERT INTO films(syncId, name, storedDateMillis, expiryDateMillis, location, addedAtMillis, status, updatedAtMillis, deletedAtMillis) VALUES(?, '', ?, ?, '冰箱', ?, 0, ?, ?)",
                    (sid, del_ts, del_ts, del_ts, del_ts, del_ts),
                )
            elif del_ts >= max(int(ex["updatedAtMillis"] or 0), int(ex["deletedAtMillis"] or 0)):
                cur.execute("UPDATE films SET deletedAtMillis = ?, updatedAtMillis = ? WHERE syncId = ?", (del_ts, del_ts, sid))

        for f in data.get("films", []):
            sid = (f.get("syncId") or "").strip() or f"film-{f.get('id', 0)}-{f.get('addedAtMillis', 0)}"
            upd = int(f.get("updatedAtMillis") or f.get("addedAtMillis") or now_ms())
            rem_del = max(int(f.get("deletedAtMillis") or 0), tomb_films.get(sid, 0))
            raw_prod = f.get("productionDateMillis")
            prod_ms = int(raw_prod) if (raw_prod is not None and int(raw_prod) > 0) else None
            rem_icon = f.get("iconBase64")
            existing = cur.execute("SELECT updatedAtMillis, deletedAtMillis, iconBase64 FROM films WHERE syncId = ?", (sid,)).fetchone()
            if existing is not None:
                ex_del = int(existing["deletedAtMillis"] or 0)
                if ex_del > 0 and ex_del >= max(upd, rem_del):
                    continue
                if rem_del > 0 and rem_del >= max(int(existing["updatedAtMillis"] or 0), ex_del):
                    cur.execute("UPDATE films SET deletedAtMillis=?, updatedAtMillis=? WHERE syncId=?", (rem_del, rem_del, sid))
                    continue
            if existing is None or upd >= int(existing["updatedAtMillis"] or 0):
                final_icon = rem_icon if rem_icon else (existing["iconBase64"] if existing else None)
                if existing is None:
                    added_films += 1
                elif upd > int(existing["updatedAtMillis"] or 0):
                    updated_films += 1
                cur.execute(
                    """
                    INSERT INTO films(syncId, name, format, storedDateMillis, expiryDateMillis, location,
                                      note, addedAtMillis, status, purchasePrice, updatedAtMillis, productionDateMillis,
                                      iconBase64, deletedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(syncId) DO UPDATE SET
                        name=excluded.name, format=excluded.format, storedDateMillis=excluded.storedDateMillis,
                        expiryDateMillis=excluded.expiryDateMillis, location=excluded.location,
                        note=excluded.note, status=excluded.status, purchasePrice=excluded.purchasePrice,
                        updatedAtMillis=excluded.updatedAtMillis,
                        productionDateMillis=excluded.productionDateMillis,
                        iconBase64=excluded.iconBase64,
                        deletedAtMillis=excluded.deletedAtMillis
                    """,
                    (
                        sid, f["name"], f.get("format"), int(f["storedDateMillis"]), int(f["expiryDateMillis"]),
                        f.get("location") or "冰箱", f.get("note"), int(f.get("addedAtMillis") or now_ms()),
                        int(f.get("status", 0)), f.get("purchasePrice"), upd, prod_ms, final_icon, rem_del,
                    ),
                )
            elif rem_icon and not existing["iconBase64"]:
                cur.execute("UPDATE films SET iconBase64 = ? WHERE syncId = ?", (rem_icon, sid))

        # 3. Load Records (忽略 local-* 回流 + 墓碑 + albumRelPath 版本)
        for sid, del_ts in tomb_recs.items():
            if del_ts <= 0 or sid.startswith("local-"):
                continue
            ex = cur.execute("SELECT updatedAtMillis, deletedAtMillis, albumUpdatedAtMillis FROM load_records WHERE syncId = ?", (sid,)).fetchone()
            if ex is not None and del_ts >= max(int(ex["updatedAtMillis"] or 0), int(ex["deletedAtMillis"] or 0)):
                cur.execute(
                    "UPDATE load_records SET deletedAtMillis=?, updatedAtMillis=?, albumRelPath=NULL, albumUpdatedAtMillis=? WHERE syncId=?",
                    (del_ts, del_ts, max(int(ex["albumUpdatedAtMillis"] or 0), del_ts), sid),
                )
                deleted_records += 1

        for r in data.get("loadRecords", []):
            sid = (r.get("syncId") or "").strip() or f"load-{r.get('id', 0)}-{r.get('createdAtMillis', 0)}"
            if sid.startswith("local-"):
                continue
            upd = int(r.get("updatedAtMillis") or r.get("createdAtMillis") or now_ms())
            finished = 1 if r.get("finished") else 0
            stage = int(r.get("stage", 2 if finished else 0))
            existing = cur.execute(
                "SELECT updatedAtMillis, albumRelPath, albumUpdatedAtMillis, deletedAtMillis FROM load_records WHERE syncId = ?",
                (sid,),
            ).fetchone()
            remote_album = r.get("albumRelPath")
            remote_album_ts = int(r.get("albumUpdatedAtMillis") or 0)
            remote_deleted = max(int(r.get("deletedAtMillis") or 0), tomb_recs.get(sid, 0))
            remote_id = r.get("id")
            film_format = r.get("filmFormat")
            if existing is None:
                if remote_deleted > 0:
                    continue
                added_records += 1
                cur.execute(
                    """
                    INSERT INTO load_records(
                        syncId, filmId, filmName, expiryDateMillis, loadedDateMillis, camera,
                        finished, finishedDateMillis, createdAtMillis, stage, labName,
                        sentToLabDateMillis, processType, developCost, shotCount, totalFrames,
                        pushPull, shootNote, filmPrice, updatedAtMillis, albumRelPath, filmFormat,
                        remoteId, deletedAtMillis, albumUpdatedAtMillis
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sid, int(r.get("filmId") or 0), r["filmName"], int(r.get("expiryDateMillis") or 0),
                        int(r["loadedDateMillis"]), r.get("camera") or "", finished, r.get("finishedDateMillis"),
                        int(r.get("createdAtMillis") or now_ms()), stage, r.get("labName"), r.get("sentToLabDateMillis"),
                        r.get("processType"), r.get("developCost"), int(r.get("shotCount") or 0),
                        int(r.get("totalFrames") or 36), r.get("pushPull"), r.get("shootNote"), r.get("filmPrice"),
                        max(upd, remote_deleted), remote_album, film_format,
                        int(remote_id) if remote_id is not None else None, remote_deleted, remote_album_ts,
                    ),
                )
            else:
                ex_upd = int(existing["updatedAtMillis"] or 0)
                ex_del = int(existing["deletedAtMillis"] or 0)
                ex_alb = existing["albumRelPath"]
                ex_alb_ts = int(existing["albumUpdatedAtMillis"] or 0)
                if ex_del > 0 and ex_del >= max(upd, remote_deleted):
                    continue
                if remote_deleted > 0 and remote_deleted >= max(ex_upd, ex_del):
                    cur.execute(
                        "UPDATE load_records SET deletedAtMillis=?, updatedAtMillis=?, albumRelPath=NULL, albumUpdatedAtMillis=? WHERE syncId=?",
                        (remote_deleted, max(upd, remote_deleted), max(ex_alb_ts, remote_album_ts, remote_deleted), sid),
                    )
                    deleted_records += 1
                    continue
                if remote_album_ts > ex_alb_ts:
                    merged_album, merged_alb_ts = remote_album, remote_album_ts
                elif ex_alb_ts > remote_album_ts:
                    merged_album, merged_alb_ts = ex_alb, ex_alb_ts
                else:
                    merged_album, merged_alb_ts = remote_album or ex_alb, ex_alb_ts
                if upd >= ex_upd:
                    if upd > ex_upd:
                        updated_records += 1
                    cur.execute(
                        """
                        UPDATE load_records SET
                            filmName=?, expiryDateMillis=?, loadedDateMillis=?, camera=?,
                            finished=?, finishedDateMillis=?, stage=?, labName=?,
                            sentToLabDateMillis=?, processType=?, developCost=?,
                            shotCount=?, totalFrames=?, pushPull=?, shootNote=?,
                            filmPrice=?, updatedAtMillis=?, albumRelPath=?, albumUpdatedAtMillis=?,
                            deletedAtMillis=0,
                            filmFormat=COALESCE(?, filmFormat),
                            remoteId=COALESCE(?, remoteId)
                        WHERE syncId=?
                        """,
                        (
                            r["filmName"], int(r.get("expiryDateMillis") or 0), int(r["loadedDateMillis"]),
                            r.get("camera") or "", finished, r.get("finishedDateMillis"), stage, r.get("labName"),
                            r.get("sentToLabDateMillis"), r.get("processType"), r.get("developCost"),
                            int(r.get("shotCount") or 0), int(r.get("totalFrames") or 36), r.get("pushPull"),
                            r.get("shootNote"), r.get("filmPrice"), upd, merged_album, merged_alb_ts,
                            film_format, int(remote_id) if remote_id is not None else None, sid,
                        ),
                    )
                elif merged_album != ex_alb or merged_alb_ts != ex_alb_ts:
                    cur.execute(
                        "UPDATE load_records SET albumRelPath=?, albumUpdatedAtMillis=? WHERE syncId=?",
                        (merged_album, merged_alb_ts, sid),
                    )

        # 3b. Lab Profiles (冲扫店档案双向同步 + 墓碑)
        for lid, del_ts in tomb_labs.items():
            if del_ts <= 0:
                continue
            ex = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM lab_profiles WHERE id = ?", (lid,)).fetchone()
            if ex is None:
                cur.execute(
                    "INSERT INTO lab_profiles(id, name, scanner, priceText, updatedAtMillis, deletedAtMillis) VALUES(?, '', '', '', ?, ?)",
                    (lid, del_ts, del_ts),
                )
            elif del_ts >= max(int(ex["updatedAtMillis"] or 0), int(ex["deletedAtMillis"] or 0)):
                cur.execute("UPDATE lab_profiles SET deletedAtMillis=?, updatedAtMillis=? WHERE id=?", (del_ts, del_ts, lid))

        for lp in data.get("labProfiles") or []:
            lid = str(lp.get("id") or "").strip()
            lname = str(lp.get("name") or "").strip()
            if not lid or not lname:
                continue
            upd = int(lp.get("updatedAtMillis") or now_ms())
            rem_del = max(int(lp.get("deletedAtMillis") or 0), tomb_labs.get(lid, 0))
            ex = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM lab_profiles WHERE id = ?", (lid,)).fetchone()
            if ex is not None:
                ex_del = int(ex["deletedAtMillis"] or 0)
                if ex_del > 0 and ex_del >= max(upd, rem_del):
                    continue
                if rem_del > 0 and rem_del >= max(int(ex["updatedAtMillis"] or 0), ex_del):
                    cur.execute("UPDATE lab_profiles SET deletedAtMillis=?, updatedAtMillis=? WHERE id=?", (rem_del, rem_del, lid))
                    continue
            if ex is None or upd >= int(ex["updatedAtMillis"] or 0):
                cur.execute(
                    """
                    INSERT INTO lab_profiles(id, name, scanner, priceText, updatedAtMillis, deletedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name, scanner=excluded.scanner, priceText=excluded.priceText,
                        updatedAtMillis=excluded.updatedAtMillis, deletedAtMillis=excluded.deletedAtMillis
                    """,
                    (lid, lname, str(lp.get("scanner") or ""), str(lp.get("priceText") or ""), upd, rem_del),
                )

        # 4. Frame EXIF / GPS Logs（优先按 recordSyncId 对齐 + 墓碑）
        raw_exif = data.get("frameExifLogs") or []
        if isinstance(raw_exif, list) and raw_exif:
            self.upsert_frame_exif_entries(raw_exif, sync_to_note=False)

        for key_str, del_ts in tomb_exif.items():
            if del_ts <= 0 or "#" not in key_str:
                continue
            r_sid, f_str = key_str.rsplit("#", 1)
            try:
                f_no = int(f_str)
            except ValueError:
                continue
            lr = cur.execute("SELECT remoteId FROM load_records WHERE syncId = ?", (r_sid,)).fetchone()
            if not lr or lr["remoteId"] is None:
                continue
            rid = int(lr["remoteId"])
            ex_e = cur.execute("SELECT updatedAtMillis, deletedAtMillis FROM frame_exif_logs WHERE recordId = ? AND frame = ?", (rid, f_no)).fetchone()
            if ex_e and del_ts >= max(int(ex_e["updatedAtMillis"] or 0), int(ex_e["deletedAtMillis"] or 0)):
                cur.execute(
                    "UPDATE frame_exif_logs SET latitude=NULL, longitude=NULL, deletedAtMillis=?, updatedAtMillis=?, recordSyncId=COALESCE(recordSyncId, ?) WHERE recordId=? AND frame=?",
                    (del_ts, del_ts, r_sid, rid, f_no),
                )
                self._sync_gps_into_shoot_note(rid, f_no, None, None, record_sync_id=r_sid, ts_ms=del_ts)

        # 4b. Android V0.8.6+：GPS 坐标直接内嵌在单帧 shootNote 中，同步提取入库以驱动地图与 EXIF 写入
        note_gps_entries: list[dict[str, Any]] = []
        for rec_row in self.get_load_records():
            rid = rec_row.get("remoteId")
            if rid is None:
                continue
            for item_g in extract_gps_entries_from_shoot_note(
                rec_row.get("shootNote"),
                record_id=int(rid),
                camera=current_camera_name(str(rec_row.get("camera") or "")),
                fallback_ts_ms=int(rec_row.get("updatedAtMillis") or rec_row.get("loadedDateMillis") or now_ms()),
            ):
                item_g["recordSyncId"] = str(rec_row["syncId"])
                note_gps_entries.append(item_g)
        if note_gps_entries:
            self.upsert_frame_exif_entries(note_gps_entries, sync_to_note=False)

        # 5. Desktop Prefs (跨电脑同步星标与暗房单张调色参数)
        dprefs = data.get("desktopPrefs") or {}
        if isinstance(dprefs, dict):
            rem_stars = dprefs.get("starredPhotos")
            if isinstance(rem_stars, list) and rem_stars:
                loc_stars = set(json.loads(self.get_setting("starred_photos_json", "[]") or "[]"))
                self.set_setting("starred_photos_json", json.dumps(sorted(loc_stars | {str(x) for x in rem_stars}), ensure_ascii=False))
            rem_dk = dprefs.get("darkroomPhotos")
            if isinstance(rem_dk, dict):
                for dk_k, dk_v in rem_dk.items():
                    if str(dk_k).startswith("darkroom_photo_") and not self.get_setting(str(dk_k), ""):
                        self.set_setting(str(dk_k), str(dk_v))

        # Favorites union
        settings = data.get("settings") or {}
        local_favs = set(json.loads(self.get_setting("favorites_json", "[]") or "[]"))
        remote_favs = set(settings.get("favorites") or [])
        self.set_setting("favorites_json", json.dumps(sorted(local_favs | remote_favs), ensure_ascii=False))
        self.conn.commit()

        in_stock_cnt = len(self.get_films(in_stock_only=True))
        rec_cnt = len(self.get_load_records())
        cam_cnt = len(self.get_cameras())
        exif_cnt = len(self.get_all_frame_exif_logs())
        lab_cnt = len(self.get_lab_profiles())
        return {
            "in_stock": in_stock_cnt,
            "films": in_stock_cnt,
            "records": rec_cnt,
            "cameras": cam_cnt,
            "exif_frames": exif_cnt,
            "frameExifLogs": exif_cnt,
            "labs": lab_cnt,
            "added_records": added_records,
            "updated_records": updated_records,
            "deleted_records": deleted_records,
            "added_films": added_films,
            "updated_films": updated_films,
        }

    @staticmethod
    def webdav_test_connection(server_url: str, username: str, password: str) -> tuple[bool, str]:
        base = server_url.strip().rstrip("/") + "/"
        if not base.startswith(("http://", "https://")) or not username.strip() or not password.strip():
            return False, "请先填写完整的 WebDAV 服务器地址、账号和应用密码。"
        try:
            resp = requests.request("OPTIONS", base, auth=(username.strip(), password.strip()), timeout=10)
            if resp.status_code in range(200, 300) or resp.status_code == 207:
                return True, f"连接成功（HTTP {resp.status_code}）"
            if resp.status_code in (401, 403):
                return False, f"认证失败（HTTP {resp.status_code}），请检查账号或应用专用密码。"
            return False, f"服务器返回异常状态码：HTTP {resp.status_code}"
        except Exception as exc:
            return False, f"连接失败：{exc}"

    def webdav_bidirectional_sync(self, server_url: str, username: str, password: str, remote_path: str) -> dict[str, int]:
        base = server_url.strip().rstrip("/")
        rel = remote_path.strip().lstrip("/")
        file_url = f"{base}/{rel}"
        auth = (username.strip(), password.strip())

        parts = [p for p in rel.split("/")[:-1] if p]
        cur_url = base
        for p in parts:
            cur_url = f"{cur_url}/{p}"
            try:
                requests.request("MKCOL", cur_url, auth=auth, timeout=10)
            except Exception:
                pass

        merge_stats: dict[str, int] = {}
        resp = requests.get(file_url, auth=auth, timeout=20)
        if resp.status_code == 200 and resp.text.strip():
            merge_stats = self.merge_v4_dict(resp.json())
        elif resp.status_code not in (404, 200):
            raise RuntimeError(f"拉取云端失败（HTTP {resp.status_code}）")

        payload = json.dumps(self.build_v4_json_dict(include_previews=False), ensure_ascii=False, indent=2).encode("utf-8")
        put_resp = requests.put(
            file_url,
            data=payload,
            auth=auth,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=25,
        )
        if put_resp.status_code not in range(200, 300):
            raise RuntimeError(f"上传云端失败（HTTP {put_resp.status_code}）")

        self.set_setting("last_webdav_sync_ms", str(now_ms()))
        return {
            "in_stock": len(self.get_films(in_stock_only=True)),
            "records": len(self.get_load_records()),
            "cameras": len(self.get_cameras()),
            "labs": len(self.get_lab_profiles()),
            "exif_frames": len(self.get_all_frame_exif_logs()),
            "added_records": merge_stats.get("added_records", 0),
            "updated_records": merge_stats.get("updated_records", 0),
            "deleted_records": merge_stats.get("deleted_records", 0),
            "added_films": merge_stats.get("added_films", 0),
            "updated_films": merge_stats.get("updated_films", 0),
        }


