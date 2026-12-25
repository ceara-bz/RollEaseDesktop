# -*- coding: utf-8 -*-
"""
RollEase Desktop V0.6.0 — 本地 SQLite 存储、Sync v4 双向合并引擎、WebDAV 同步、
帧号笔记解析与胶片 EXIF 批量写入模块。
完全兼容 Android 端 V0.6.0 Sync Protocol v4 JSON。
"""
from __future__ import annotations

import csv
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import piexif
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

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff",
    # 主流相机 RAW（奥林巴斯 ORF、哈苏 FFF/3FR、佳能/尼康/索尼/富士/松下/徕卡/飞思/适马）
    ".orf", ".fff", ".3fr", ".dng", ".cr2", ".cr3", ".nef", ".nrw",
    ".arw", ".sr2", ".srf", ".raf", ".rw2", ".pef", ".srw", ".iiq",
    ".x3f", ".erf", ".kdc", ".dcr",
}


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
                productionDateMillis INTEGER
            );

            CREATE TABLE IF NOT EXISTS cameras (
                syncId TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                format TEXT NOT NULL DEFAULT '135',
                note TEXT,
                logoKey TEXT,
                createdAtMillis INTEGER NOT NULL,
                updatedAtMillis INTEGER NOT NULL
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
                PRIMARY KEY (recordId, frame)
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

    def get_films(self, in_stock_only: bool = True) -> list[dict[str, Any]]:
        sql = "SELECT * FROM films"
        if in_stock_only:
            sql += " WHERE status = 0"
        sql += " ORDER BY expiryDateMillis ASC"
        return [dict(r) for r in self.conn.execute(sql).fetchall()]

    def get_cameras(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM cameras ORDER BY createdAtMillis DESC").fetchall()
        return [dict(r) for r in rows]

    def get_load_records(self, include_deleted: bool = False) -> list[dict[str, Any]]:
        if include_deleted:
            sql = "SELECT * FROM load_records ORDER BY COALESCE(finishedDateMillis, loadedDateMillis) DESC"
        else:
            sql = "SELECT * FROM load_records WHERE COALESCE(deletedAtMillis, 0) = 0 ORDER BY COALESCE(finishedDateMillis, loadedDateMillis) DESC"
        rows = self.conn.execute(sql).fetchall()
        return [dict(r) for r in rows]

    def get_all_frame_exif_logs(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM frame_exif_logs ORDER BY recordId ASC, frame ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_frame_exif_for_record(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        rid = record.get("remoteId")
        if rid is None:
            return []
        rows = self.conn.execute(
            "SELECT * FROM frame_exif_logs WHERE recordId = ? ORDER BY frame ASC",
            (int(rid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_frame_exif_entries(self, entries: list[dict[str, Any]]) -> int:
        cur = self.conn.cursor()
        changed = 0
        for e in entries:
            rid = int(e.get("recordId", -1))
            frame = int(e.get("frame", 0))
            if rid < 0 or frame <= 0:
                continue
            ts = int(e.get("timestampMs") or 0)
            lat = e.get("latitude")
            lon = e.get("longitude")
            cam = (e.get("camera") or "").strip()
            note = (e.get("note") or "").strip() or None
            existing = cur.execute(
                "SELECT timestampMs, updatedAtMillis FROM frame_exif_logs WHERE recordId = ? AND frame = ?",
                (rid, frame),
            ).fetchone()
            upd = int(e.get("updatedAtMillis") or ts or now_ms())
            existing_ver = int(existing["updatedAtMillis"] or existing["timestampMs"] or 0) if existing else -1
            if existing is None or upd >= existing_ver:
                cur.execute(
                    """
                    INSERT INTO frame_exif_logs(recordId, frame, timestampMs, latitude, longitude, camera, note, updatedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(recordId, frame) DO UPDATE SET
                        timestampMs=excluded.timestampMs,
                        latitude=excluded.latitude,
                        longitude=excluded.longitude,
                        camera=excluded.camera,
                        note=excluded.note,
                        updatedAtMillis=excluded.updatedAtMillis
                    """,
                    (rid, frame, ts, lat, lon, cam, note, upd),
                )
                changed += 1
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
    ) -> None:
        """写入或更新单帧 GPS 坐标（保留该帧原有的拍摄时间/备注）。"""
        cur = self.conn.cursor()
        row = cur.execute(
            "SELECT timestampMs, camera, note FROM frame_exif_logs WHERE recordId = ? AND frame = ?",
            (int(record_id), int(frame)),
        ).fetchone()
        ts = timestamp_ms if timestamp_ms is not None else (row["timestampMs"] if row else now_ms())
        cam = camera or (row["camera"] if row else "")
        final_note = note if note is not None else (row["note"] if row else None)
        cur.execute(
            """
            INSERT INTO frame_exif_logs(recordId, frame, timestampMs, latitude, longitude, camera, note, updatedAtMillis)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(recordId, frame) DO UPDATE SET
                timestampMs=excluded.timestampMs,
                latitude=excluded.latitude,
                longitude=excluded.longitude,
                camera=CASE WHEN excluded.camera != '' THEN excluded.camera ELSE frame_exif_logs.camera END,
                note=COALESCE(excluded.note, frame_exif_logs.note),
                updatedAtMillis=excluded.updatedAtMillis
            """,
            (int(record_id), int(frame), int(ts), float(latitude), float(longitude), cam, final_note, now_ms()),
        )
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

    def clear_frame_gps(self, record_id: int, frame: int) -> None:
        """清除单帧 GPS 坐标（保留拍摄时间与备注，并刷新 updatedAtMillis 防止同步回滚）。"""
        self.conn.execute(
            "UPDATE frame_exif_logs SET latitude = NULL, longitude = NULL, updatedAtMillis = ? WHERE recordId = ? AND frame = ?",
            (now_ms(), int(record_id), int(frame)),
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
    ) -> None:
        """在电脑端直接编辑某卷的胶卷型号、相机、冲扫店与备注。"""
        ts = now_ms()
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
                INSERT OR IGNORE INTO frame_exif_logs(recordId, frame, timestampMs, updatedAtMillis, latitude, longitude, camera, note)
                SELECT ?, frame, timestampMs, COALESCE(updatedAtMillis, timestampMs, ?), latitude, longitude, camera, note
                  FROM frame_exif_logs
                 WHERE recordId = ?
                """,
                (phone_rid, ts, local_rid),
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

    def build_v4_json_dict(self) -> dict[str, Any]:
        films = self.get_films(in_stock_only=False)
        cameras = self.get_cameras()
        records = self.get_load_records(include_deleted=True)
        favs = json.loads(self.get_setting("favorites_json", "[]") or "[]")
        return {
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
                for idx, c in enumerate(cameras)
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
                    "iconBase64": None,
                    "addedAtMillis": f["addedAtMillis"],
                    "status": f["status"],
                    "purchasePrice": f["purchasePrice"],
                    "syncId": f["syncId"],
                    "updatedAtMillis": f["updatedAtMillis"],
                    "productionDateMillis": f.get("productionDateMillis"),
                }
                for idx, f in enumerate(films)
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
                for idx, r in enumerate(records)
            ],
            "frameExifLogs": [
                {
                    "recordId": e["recordId"],
                    "frame": e["frame"],
                    "timestampMs": e["timestampMs"],
                    "latitude": e["latitude"],
                    "longitude": e["longitude"],
                    "camera": e["camera"],
                    **({"note": e["note"]} if e.get("note") else {}),
                }
                for e in self.get_all_frame_exif_logs()
            ],
        }

    def merge_v4_dict(self, data: dict[str, Any]) -> dict[str, int]:
        """Last-Write-Wins 按 syncId 双向合并，同时保护本地 albumRelPath。"""
        cur = self.conn.cursor()

        # 1. Cameras
        for c in data.get("cameras", []):
            sid = (c.get("syncId") or "").strip() or f"cam-{c.get('id', 0)}-{c.get('createdAtMillis', 0)}"
            upd = int(c.get("updatedAtMillis") or c.get("createdAtMillis") or now_ms())
            existing = cur.execute("SELECT updatedAtMillis FROM cameras WHERE syncId = ?", (sid,)).fetchone()
            if existing is None or upd >= existing["updatedAtMillis"]:
                cur.execute(
                    """
                    INSERT INTO cameras(syncId, name, format, note, logoKey, createdAtMillis, updatedAtMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(syncId) DO UPDATE SET
                        name=excluded.name, format=excluded.format, note=excluded.note,
                        logoKey=excluded.logoKey, updatedAtMillis=excluded.updatedAtMillis
                    """,
                    (
                        sid,
                        c["name"],
                        c.get("format") or "135",
                        c.get("note"),
                        c.get("logoKey"),
                        int(c.get("createdAtMillis") or now_ms()),
                        upd,
                    ),
                )

        # 2. Films
        for f in data.get("films", []):
            sid = (f.get("syncId") or "").strip() or f"film-{f.get('id', 0)}-{f.get('addedAtMillis', 0)}"
            upd = int(f.get("updatedAtMillis") or f.get("addedAtMillis") or now_ms())
            raw_prod = f.get("productionDateMillis")
            prod_ms = int(raw_prod) if (raw_prod is not None and int(raw_prod) > 0) else None
            existing = cur.execute("SELECT updatedAtMillis FROM films WHERE syncId = ?", (sid,)).fetchone()
            if existing is None or upd >= existing["updatedAtMillis"]:
                cur.execute(
                    """
                    INSERT INTO films(syncId, name, format, storedDateMillis, expiryDateMillis, location,
                                      note, addedAtMillis, status, purchasePrice, updatedAtMillis, productionDateMillis)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(syncId) DO UPDATE SET
                        name=excluded.name, format=excluded.format, storedDateMillis=excluded.storedDateMillis,
                        expiryDateMillis=excluded.expiryDateMillis, location=excluded.location,
                        note=excluded.note, status=excluded.status, purchasePrice=excluded.purchasePrice,
                        updatedAtMillis=excluded.updatedAtMillis,
                        productionDateMillis=excluded.productionDateMillis
                    """,
                    (
                        sid,
                        f["name"],
                        f.get("format"),
                        int(f["storedDateMillis"]),
                        int(f["expiryDateMillis"]),
                        f.get("location") or "冰箱",
                        f.get("note"),
                        int(f.get("addedAtMillis") or now_ms()),
                        int(f.get("status", 0)),
                        f.get("purchasePrice"),
                        upd,
                        prod_ms,
                    ),
                )

        # 3. Load Records (preserve albumRelPath from whichever side has it)
        for r in data.get("loadRecords", []):
            sid = (r.get("syncId") or "").strip() or f"load-{r.get('id', 0)}-{r.get('createdAtMillis', 0)}"
            upd = int(r.get("updatedAtMillis") or r.get("createdAtMillis") or now_ms())
            finished = 1 if r.get("finished") else 0
            stage = int(r.get("stage", 2 if finished else 0))
            existing = cur.execute(
                "SELECT updatedAtMillis, albumRelPath, albumUpdatedAtMillis, deletedAtMillis FROM load_records WHERE syncId = ?",
                (sid,),
            ).fetchone()
            remote_album = r.get("albumRelPath")
            remote_album_ts = int(r.get("albumUpdatedAtMillis") or 0)
            remote_deleted = int(r.get("deletedAtMillis") or 0)
            remote_id = r.get("id")
            film_format = r.get("filmFormat")
            if existing is None:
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
                        sid,
                        int(r.get("filmId") or 0),
                        r["filmName"],
                        int(r.get("expiryDateMillis") or 0),
                        int(r["loadedDateMillis"]),
                        r.get("camera") or "",
                        finished,
                        r.get("finishedDateMillis"),
                        int(r.get("createdAtMillis") or now_ms()),
                        stage,
                        r.get("labName"),
                        r.get("sentToLabDateMillis"),
                        r.get("processType"),
                        r.get("developCost"),
                        int(r.get("shotCount") or 0),
                        int(r.get("totalFrames") or 36),
                        r.get("pushPull"),
                        r.get("shootNote"),
                        r.get("filmPrice"),
                        max(upd, remote_deleted),
                        remote_album,
                        film_format,
                        int(remote_id) if remote_id is not None else None,
                        remote_deleted,
                        remote_album_ts,
                    ),
                )
            else:
                ex_upd = int(existing["updatedAtMillis"] or 0)
                ex_del = int(existing["deletedAtMillis"] or 0)
                ex_alb = existing["albumRelPath"]
                ex_alb_ts = int(existing["albumUpdatedAtMillis"] or 0)

                # 1. Tombstone 软删除 LWW：若本地已删且删除时间不早于远端更新时间，绝不复活
                if ex_del > 0 and ex_del >= max(upd, remote_deleted):
                    continue
                if remote_deleted > 0 and remote_deleted >= max(ex_upd, ex_del):
                    cur.execute(
                        "UPDATE load_records SET deletedAtMillis=?, updatedAtMillis=?, albumRelPath=NULL, albumUpdatedAtMillis=? WHERE syncId=?",
                        (remote_deleted, max(upd, remote_deleted), max(ex_alb_ts, remote_album_ts, remote_deleted), sid),
                    )
                    continue

                # 2. albumRelPath 显式版本 LWW：支持跨端解绑（NULL 覆写）并向下兼容旧版（双方 ts=0）
                if remote_album_ts > ex_alb_ts:
                    merged_album = remote_album
                    merged_alb_ts = remote_album_ts
                elif ex_alb_ts > remote_album_ts:
                    merged_album = ex_alb
                    merged_alb_ts = ex_alb_ts
                else:
                    merged_album = remote_album or ex_alb
                    merged_alb_ts = ex_alb_ts

                if upd >= ex_upd:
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
                            r["filmName"],
                            int(r.get("expiryDateMillis") or 0),
                            int(r["loadedDateMillis"]),
                            r.get("camera") or "",
                            finished,
                            r.get("finishedDateMillis"),
                            stage,
                            r.get("labName"),
                            r.get("sentToLabDateMillis"),
                            r.get("processType"),
                            r.get("developCost"),
                            int(r.get("shotCount") or 0),
                            int(r.get("totalFrames") or 36),
                            r.get("pushPull"),
                            r.get("shootNote"),
                            r.get("filmPrice"),
                            upd,
                            merged_album,
                            merged_alb_ts,
                            film_format,
                            int(remote_id) if remote_id is not None else None,
                            sid,
                        ),
                    )
                elif merged_album != ex_alb or merged_alb_ts != ex_alb_ts:
                    cur.execute(
                        "UPDATE load_records SET albumRelPath=?, albumUpdatedAtMillis=? WHERE syncId=?",
                        (merged_album, merged_alb_ts, sid),
                    )

        # 4. Frame EXIF / GPS Logs（Schema v2 / Backup v4，向下兼容无此字段的 v3 备份）
        raw_exif = data.get("frameExifLogs") or []
        if isinstance(raw_exif, list) and raw_exif:
            self.upsert_frame_exif_entries(raw_exif)

        # 4b. Android V0.8.6+：GPS 坐标直接内嵌在单帧 shootNote 中，同步提取入库以驱动地图与 EXIF 写入
        note_gps_entries: list[dict[str, Any]] = []
        for rec_row in self.get_load_records():
            rid = rec_row.get("remoteId")
            if rid is None:
                continue
            note_gps_entries.extend(
                extract_gps_entries_from_shoot_note(
                    rec_row.get("shootNote"),
                    record_id=int(rid),
                    camera=str(rec_row.get("camera") or ""),
                    fallback_ts_ms=int(rec_row.get("updatedAtMillis") or rec_row.get("loadedDateMillis") or now_ms()),
                )
            )
        if note_gps_entries:
            self.upsert_frame_exif_entries(note_gps_entries)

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
        return {
            "in_stock": in_stock_cnt,
            "films": in_stock_cnt,
            "records": rec_cnt,
            "cameras": cam_cnt,
            "exif_frames": exif_cnt,
            "frameExifLogs": exif_cnt,
        }

    def webdav_bidirectional_sync(self, server_url: str, username: str, password: str, remote_path: str) -> dict[str, int]:
        base = server_url.strip().rstrip("/")
        rel = remote_path.strip().lstrip("/")
        file_url = f"{base}/{rel}"
        auth = (username.strip(), password.strip())

        # Ensure parent dirs via MKCOL
        parts = [p for p in rel.split("/")[:-1] if p]
        cur_url = base
        for p in parts:
            cur_url = f"{cur_url}/{p}"
            try:
                requests.request("MKCOL", cur_url, auth=auth, timeout=10)
            except Exception:
                pass

        # 1. Pull remote if exists
        resp = requests.get(file_url, auth=auth, timeout=20)
        if resp.status_code == 200 and resp.text.strip():
            self.merge_v4_dict(resp.json())
        elif resp.status_code not in (404, 200):
            raise RuntimeError(f"拉取云端失败（HTTP {resp.status_code}）")

        # 2. Push merged v4 JSON
        payload = json.dumps(self.build_v4_json_dict(), ensure_ascii=False, indent=2).encode("utf-8")
        put_resp = requests.put(
            file_url,
            data=payload,
            auth=auth,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=25,
        )
        if put_resp.status_code not in range(200, 300):
            raise RuntimeError(f"上传云端失败（HTTP {put_resp.status_code}）")

        return {
            "in_stock": len(self.get_films(in_stock_only=True)),
            "records": len(self.get_load_records()),
            "cameras": len(self.get_cameras()),
        }


# ---------------- 帧号笔记解析（与 Android ShootNoteCodec 100% 互通） ----------------

_FRAME_TAG_RE = re.compile(r"\[[^\]]*?第([0-9,\-\s]+)张([^\]]*)\]\s*(.*)")
_APERTURE_RE = re.compile(r"[fF]/(\d+(?:\.\d+)?)")
_SHUTTER_FRAC_RE = re.compile(r"\b1/(\d+)s?\b")
_SHUTTER_SEC_RE = re.compile(r"\b(\d+(?:\.\d+)?)s\b")
_ISO_RE = re.compile(r"\bISO\s*(\d{2,5})\b", re.IGNORECASE)
_FOCAL_RE = re.compile(r"\b(\d{2,3})\s*mm\b", re.IGNORECASE)
_GPS_NOTE_RE = re.compile(r"GPS[:\s]+(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)


def extract_gps_entries_from_shoot_note(
    shoot_note: str | None,
    record_id: int,
    camera: str = "",
    fallback_ts_ms: int = 0,
) -> list[dict[str, Any]]:
    """从 Android V0.8.6+ 合并写入单帧笔记的 shootNote 中提取帧级 GPS 坐标。"""
    if not shoot_note or record_id <= 0:
        return []
    out: dict[int, dict[str, Any]] = {}
    for raw_line in shoot_note.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _FRAME_TAG_RE.match(line)
        if not m:
            continue
        gm = _GPS_NOTE_RE.search(line)
        if not gm:
            continue
        try:
            lat = float(gm.group(1))
            lon = float(gm.group(2))
        except ValueError:
            continue
        spec = m.group(1)
        frames: list[int] = []
        for token in spec.split(","):
            token = token.strip()
            if "-" in token:
                a_s, b_s = token.split("-", 1)
                if a_s.strip().isdigit() and b_s.strip().isdigit():
                    a, b = int(a_s.strip()), int(b_s.strip())
                    frames.extend(range(min(a, b), max(a, b) + 1))
            elif token.isdigit():
                frames.append(int(token))
        for f in frames:
            if f > 0:
                out[f] = {
                    "recordId": int(record_id),
                    "frame": int(f),
                    "timestampMs": int(fallback_ts_ms or now_ms()),
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "camera": camera,
                    "note": line,
                }
    return list(out.values())


def parse_notes_by_frame(shoot_note: str | None) -> tuple[dict[int, list[str]], list[str]]:
    """
    解析多条笔记：
    - 返回 (frame_map, roll_notes)
    - 兼容 "[12/09 · 第5-7,12张 | 50mm · f/2.8 · 1/250s · ISO400] 夕阳逆光"
    """
    frame_map: dict[int, list[str]] = {}
    roll_notes: list[str] = []
    if not shoot_note:
        return frame_map, roll_notes
    for raw_line in shoot_note.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = _FRAME_TAG_RE.match(line)
        if not m:
            roll_notes.append(line)
            continue
        spec, meta_tail, body = m.group(1), m.group(2).strip(), m.group(3).strip()
        meta_clean = meta_tail.lstrip("|").strip()
        display = f"{meta_clean} — {body}".strip(" —") if meta_clean else (body or line)
        frames: list[int] = []
        for token in spec.split(","):
            token = token.strip()
            if "-" in token:
                a_s, b_s = token.split("-", 1)
                if a_s.strip().isdigit() and b_s.strip().isdigit():
                    a, b = int(a_s.strip()), int(b_s.strip())
                    frames.extend(range(min(a, b), max(a, b) + 1))
            elif token.isdigit():
                frames.append(int(token))
        if not frames:
            roll_notes.append(line)
        else:
            for f in frames:
                frame_map.setdefault(f, []).append(display)
    return frame_map, roll_notes


def _natural_sort_key(path: Path) -> list[Any]:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", path.name)]


def has_shooting_record(rec: dict[str, Any]) -> bool:
    """判断该相册是否已包含手机同步的拍摄记录（True=含拍摄记录，False=纯本地图片归档）。"""
    sid = str(rec.get("syncId") or "")
    return not sid.startswith("local-")


def classify_roll_bucket(rec: dict[str, Any]) -> str:
    """
    将记录清晰划入三个互不混淆的分类：
    - "matched"       : 胶卷相册（已匹配拍摄记录，或已标记 standaloneArchive 的纯本地归档相册）
    - "unsynced_album": 未同步相册（仅导入了本地照片文件夹，尚未关联拍摄记录也未直接归档）
    - "unsynced_info" : 未同步记录（仅同步了拍摄记录，尚未匹配本地照片文件夹）
    """
    sid = str(rec.get("syncId") or "")
    has_folder = bool((rec.get("albumRelPath") or "").strip())
    is_local_placeholder = sid.startswith("local-")
    is_standalone = bool(rec.get("standaloneArchive"))
    if has_folder and (not is_local_placeholder or is_standalone):
        return "matched"
    if has_folder and is_local_placeholder:
        return "unsynced_album"
    return "unsynced_info"


def extract_frame_shooting_specs(frame_notes: list[str], fmeta: dict[str, Any] | None) -> dict[str, str | None]:
    """
    仅在内存中解析单帧匹配的快门、光圈、镜头焦段、ISO、GPS 与笔记用于看图展示（绝不修改原图 EXIF）。
    """
    lines: list[str] = []
    if fmeta and fmeta.get("note"):
        lines.append(str(fmeta["note"]).strip())
    lines.extend([x.strip() for x in (frame_notes or []) if x and x.strip()])
    joined = " ".join(lines)

    shutter = None
    m_sf = _SHUTTER_FRAC_RE.search(joined)
    if m_sf:
        shutter = f"1/{m_sf.group(1)}s"
    else:
        m_ss = _SHUTTER_SEC_RE.search(joined)
        if m_ss:
            shutter = f"{m_ss.group(1)}s"

    m_ap = _APERTURE_RE.search(joined)
    aperture = f"f/{m_ap.group(1)}" if m_ap else None

    m_foc = _FOCAL_RE.search(joined)
    lens = f"{m_foc.group(1)}mm" if m_foc else None

    m_iso = _ISO_RE.search(joined)
    iso = f"ISO {m_iso.group(1)}" if m_iso else None

    gps = None
    if fmeta and fmeta.get("latitude") is not None and fmeta.get("longitude") is not None:
        gps = f"{float(fmeta['latitude']):.6f}, {float(fmeta['longitude']):.6f}"
    else:
        m_gps = _GPS_NOTE_RE.search(joined)
        if m_gps:
            try:
                gps = f"{float(m_gps.group(1)):.6f}, {float(m_gps.group(2)):.6f}"
            except ValueError:
                gps = None

    return {
        "shutter": shutter,
        "aperture": aperture,
        "lens": lens,
        "iso": iso,
        "gps": gps,
        "note": " ; ".join(lines) if lines else None,
    }


def list_roll_photos(folder: Path) -> list[Path]:
    if not folder or not folder.exists():
        return []
    natural = sorted(
        [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PHOTO_EXTS],
        key=_natural_sort_key,
    )
    order_file = folder / "_rollease_frame_order.json"
    if not order_file.exists():
        return natural
    try:
        data = json.loads(order_file.read_text(encoding="utf-8"))
        ordered_names = data.get("ordered_files") or []
        if not isinstance(ordered_names, list) or not ordered_names:
            return natural
        by_name = {p.name: p for p in natural}
        ordered: list[Path] = []
        seen: set[str] = set()
        for nm in ordered_names:
            p = by_name.get(str(nm))
            if p and p.name not in seen:
                ordered.append(p)
                seen.add(p.name)
        for p in natural:
            if p.name not in seen:
                ordered.append(p)
        return ordered
    except Exception:
        return natural


def _deg_to_dms_rational(deg_value: float) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """将 WGS-84 十进制度转换为标准 EXIF GPS 度分秒有理数三元组（含 60 秒/60 分边界进位）。"""
    v = abs(float(deg_value))
    d = int(v)
    m_float = (v - d) * 60.0
    m = int(m_float)
    s_scaled = int(round((m_float - m) * 60.0 * 10000.0))
    if s_scaled >= 600000:
        s_scaled = 0
        m += 1
    if m >= 60:
        m = 0
        d += 1
    return ((d, 1), (m, 1), (s_scaled, 10000))


def import_exif_csv_for_record(csv_path: Path, record_id: int) -> list[dict[str, Any]]:
    """解析 Android 导出的 ExifTool CSV，返回可直接入库 `frame_exif_logs` 的帧级列表。"""
    entries: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        for row in reader:
            try:
                frame = int((row.get("Frame") or "0").strip())
            except ValueError:
                continue
            if frame <= 0:
                continue
            lat_s = (row.get("GPSLatitude") or "").strip()
            lon_s = (row.get("GPSLongitude") or "").strip()
            lat_ref = (row.get("GPSLatitudeRef") or "N").strip().upper()
            lon_ref = (row.get("GPSLongitudeRef") or "E").strip().upper()
            lat = float(lat_s) * (-1 if lat_ref == "S" else 1) if lat_s else None
            lon = float(lon_s) * (-1 if lon_ref == "W" else 1) if lon_s else None
            ts_ms = 0
            dt_str = (row.get("DateTimeOriginal") or "").strip()
            if dt_str:
                try:
                    dt = datetime.datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S")
                    ts_ms = int(dt.timestamp() * 1000)
                except ValueError:
                    ts_ms = 0
            entries.append(
                {
                    "recordId": record_id,
                    "frame": frame,
                    "timestampMs": ts_ms or now_ms(),
                    "latitude": lat,
                    "longitude": lon,
                    "camera": (row.get("Model") or "").strip(),
                    "note": (row.get("UserComment") or "").strip() or None,
                }
            )
    return entries


def export_roll_gpx(record: dict[str, Any], frame_entries: list[dict[str, Any]]) -> str:
    """导出 Lightroom / Darktable 标准 GPX 1.1 轨迹文件。"""
    gps_frames = [
        e for e in sorted(frame_entries, key=lambda x: x["frame"])
        if e.get("latitude") is not None and e.get("longitude") is not None
    ]
    film_name = (record.get("filmName") or "RollEase").replace("&", "&amp;").replace("<", "&lt;")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="RollEase Desktop" xmlns="http://www.topografix.com/GPX/1/1">',
        f"  <metadata><name>{film_name}</name></metadata>",
    ]
    for e in gps_frames:
        iso_t = datetime.datetime.fromtimestamp(
            int(e.get("timestampMs") or now_ms()) / 1000.0, tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f'  <wpt lat="{e["latitude"]:.6f}" lon="{e["longitude"]:.6f}">')
        lines.append(f"    <time>{iso_t}</time>")
        lines.append(f'    <name>Frame {int(e["frame"]):02d}</name>')
        lines.append("  </wpt>")
    if gps_frames:
        lines.append(f"  <trk><name>{film_name}</name><trkseg>")
        for e in gps_frames:
            iso_t = datetime.datetime.fromtimestamp(
                int(e.get("timestampMs") or now_ms()) / 1000.0, tz=datetime.timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            lines.append(f'    <trkpt lat="{e["latitude"]:.6f}" lon="{e["longitude"]:.6f}"><time>{iso_t}</time></trkpt>')
        lines.append("  </trkseg></trk>")
    lines.append("</gpx>")
    return "\n".join(lines) + "\n"


def list_roll_frame_pairs(folder: Path) -> list[tuple[int, Path]]:
    """
    返回该相册的显式 (frame_no, Path) 列表：
    - 若 `_rollease_frame_order.json` 存有显式 `frame_map`（如跳过了空帧 #2，保留 #1->a.jpg, #3->c.jpg），
      严格按真实帧号返回，绝不前移帧号、也不把被跳过的照片补回末尾；
    - 否则回退为 `list_roll_photos(folder)` 的 1..N 顺序。
    """
    if not folder or not folder.exists():
        return []
    order_file = folder / "_rollease_frame_order.json"
    if order_file.exists():
        try:
            data = json.loads(order_file.read_text(encoding="utf-8"))
            raw_map = data.get("frame_map")
            if isinstance(raw_map, dict) and raw_map:
                pairs: list[tuple[int, Path]] = []
                for k in sorted(raw_map.keys(), key=lambda x: int(x)):
                    p = folder / str(raw_map[k])
                    if p.exists() and p.is_file() and p.suffix.lower() in PHOTO_EXTS:
                        pairs.append((int(k), p))
                if pairs:
                    return pairs
        except Exception:
            pass
    return [(idx, p) for idx, p in enumerate(list_roll_photos(folder), 1)]


def preview_roll_exif_mapping(
    folder: Path,
    frame_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """写入前预检：返回 JPG 数量、非 JPG 跳过数、帧级记录数、是否错位以及前 3 帧映射预览（支持显式空帧映射）。"""
    pairs = list_roll_frame_pairs(folder)
    jpg_pairs = [(fno, p) for fno, p in pairs if p.suffix.lower() in {".jpg", ".jpeg"}]
    non_jpg = len(pairs) - len(jpg_pairs)
    valid_entries = [e for e in (frame_entries or []) if int(e.get("frame", 0)) > 0]
    max_frame = max((int(e["frame"]) for e in valid_entries), default=0)
    mapped_fnos = {fno for fno, _ in jpg_pairs}
    has_explicit_map = (folder / "_rollease_frame_order.json").exists() and any(fno != i for i, (fno, _) in enumerate(jpg_pairs, 1))
    if has_explicit_map:
        mismatch = bool(valid_entries) and not any(int(e["frame"]) in mapped_fnos for e in valid_entries)
    else:
        mismatch = bool(valid_entries) and len(jpg_pairs) != max_frame and len(jpg_pairs) != len(valid_entries)
    sample = [(fno, p.name) for fno, p in jpg_pairs[:3]]
    return {
        "jpg_count": len(jpg_pairs),
        "non_jpg_count": non_jpg,
        "exif_entry_count": len(valid_entries),
        "max_frame": max_frame,
        "mismatch": mismatch,
        "sample": sample,
    }


def write_roll_exif(
    folder: Path,
    record: dict[str, Any],
    frame_entries: list[dict[str, Any]] | None = None,
    allow_mismatch: bool = False,
) -> tuple[int, int, int, int]:
    """
    将相机型号、胶卷型号、冲扫店、迫冲、逐张笔记、拍摄时间与 WGS-84 GPS 坐标批量无损写入该卷全部 JPG 文件的 EXIF：
    - 强制校验 JPG 张数与帧记录数是否一致（存在显式空帧映射时按真实帧号精准对应，绝不前移错标）；
    - `piexif.load` 异常时直接跳过绝不覆盖原有 EXIF；
    - 先复制至 `.tmp` 临时文件写入 EXIF 再 `os.replace` 同盘原子替换，断电/异常绝不损坏原图。
    返回 (成功写入 JPG 数, 写入 GPS 帧数, 跳过数, 失败数)。
    """
    pairs = list_roll_frame_pairs(folder)
    jpg_pairs = [(fno, p) for fno, p in pairs if p.suffix.lower() in {".jpg", ".jpeg"}]
    frame_map, roll_notes = parse_notes_by_frame(record.get("shootNote"))
    valid_entries = [e for e in (frame_entries or []) if int(e.get("frame", 0)) > 0]
    exif_by_frame = {int(e["frame"]): e for e in valid_entries}

    has_explicit_map = (folder / "_rollease_frame_order.json").exists() and any(fno != i for i, (fno, _) in enumerate(jpg_pairs, 1))
    if valid_entries and not allow_mismatch and not has_explicit_map:
        max_frame = max(exif_by_frame.keys())
        if len(jpg_pairs) != max_frame and len(jpg_pairs) != len(valid_entries):
            raise ValueError(
                f"照片张数（{len(jpg_pairs)} 张 JPG）与帧记录（{len(valid_entries)} 帧，最大帧号 #{max_frame}）不一致，已拒绝写入以防止 GPS/时间静默错标。"
            )

    default_camera = (record.get("camera") or "").strip()
    film_name = (record.get("filmName") or "").strip()
    lab = (record.get("labName") or "").strip()
    pp = (record.get("pushPull") or "").strip()

    written, gps_written, skipped, failed = 0, 0, len(pairs) - len(jpg_pairs), 0
    for idx, p in jpg_pairs:
        try:
            exif_dict = piexif.load(str(p))
        except Exception:
            # load 失败说明原文件 EXIF 结构异常，跳过以绝不清空原图既有 EXIF
            skipped += 1
            continue

        frame_meta = exif_by_frame.get(idx)
        camera_str = ((frame_meta.get("camera") if frame_meta else None) or default_camera).strip()
        if camera_str:
            parts = camera_str.split(" ", 1)
            exif_dict["0th"][piexif.ImageIFD.Make] = parts[0].encode("utf-8")
            exif_dict["0th"][piexif.ImageIFD.Model] = camera_str.encode("utf-8")

        desc_parts = [f"Film: {film_name}"]
        if pp:
            desc_parts.append(f"Push/Pull: {pp}")
        if lab:
            desc_parts.append(f"Lab: {lab}")
        exif_dict["0th"][piexif.ImageIFD.ImageDescription] = " | ".join(desc_parts).encode("utf-8")

        # 写入单帧拍摄时间与 WGS-84 GPS 坐标（若有）
        wrote_gps_this = False
        if frame_meta:
            ts_ms = int(frame_meta.get("timestampMs") or 0)
            if ts_ms > 0:
                dt_bytes = datetime.datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y:%m:%d %H:%M:%S").encode("ascii")
                exif_dict["Exif"][piexif.ExifIFD.DateTimeOriginal] = dt_bytes
                exif_dict["0th"][piexif.ImageIFD.DateTime] = dt_bytes
            lat = frame_meta.get("latitude")
            lon = frame_meta.get("longitude")
            if lat is not None and lon is not None:
                exif_dict["GPS"][piexif.GPSIFD.GPSVersionID] = (2, 3, 0, 0)
                exif_dict["GPS"][piexif.GPSIFD.GPSLatitudeRef] = b"N" if float(lat) >= 0 else b"S"
                exif_dict["GPS"][piexif.GPSIFD.GPSLatitude] = _deg_to_dms_rational(float(lat))
                exif_dict["GPS"][piexif.GPSIFD.GPSLongitudeRef] = b"E" if float(lon) >= 0 else b"W"
                exif_dict["GPS"][piexif.GPSIFD.GPSLongitude] = _deg_to_dms_rational(float(lon))
                wrote_gps_this = True

        note_lines = frame_map.get(idx, []) + roll_notes
        if frame_meta and frame_meta.get("note"):
            note_lines = [str(frame_meta["note"])] + note_lines
        if note_lines:
            comment = " ; ".join(note_lines)
            exif_dict["Exif"][piexif.ExifIFD.UserComment] = b"UNICODE\x00" + comment.encode("utf-16le")

            joined = " ".join(note_lines)
            m_ap = _APERTURE_RE.search(joined)
            if m_ap:
                fnum = float(m_ap.group(1))
                exif_dict["Exif"][piexif.ExifIFD.FNumber] = (int(round(fnum * 10)), 10)
            m_sf = _SHUTTER_FRAC_RE.search(joined)
            if m_sf:
                exif_dict["Exif"][piexif.ExifIFD.ExposureTime] = (1, int(m_sf.group(1)))
            else:
                m_ss = _SHUTTER_SEC_RE.search(joined)
                if m_ss:
                    sec_val = float(m_ss.group(1))
                    exif_dict["Exif"][piexif.ExifIFD.ExposureTime] = (int(round(sec_val * 10)), 10)
            m_iso = _ISO_RE.search(joined)
            if m_iso:
                exif_dict["Exif"][piexif.ExifIFD.ISOSpeedRatings] = int(m_iso.group(1))
            m_foc = _FOCAL_RE.search(joined)
            if m_foc:
                fl = int(m_foc.group(1))
                exif_dict["Exif"][piexif.ExifIFD.FocalLength] = (fl, 1)
                exif_dict["Exif"][piexif.ExifIFD.LensModel] = f"{fl}mm".encode("utf-8")

        tmp = p.with_suffix(p.suffix + ".tmp")
        try:
            exif_bytes = piexif.dump(exif_dict)
            with p.open("rb") as src, tmp.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            piexif.insert(exif_bytes, str(tmp))
            os.replace(tmp, p)
            written += 1
            if wrote_gps_this:
                gps_written += 1
        except Exception:
            failed += 1
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass
    return written, gps_written, skipped, failed


def parse_gps_text(text: str) -> tuple[float, float]:
    """
    智能解析各种常见 GPS 坐标写法：
    - "35.6762, 139.6503" 或 "35.6762 139.6503"
    - Google Maps 链接中的 "@35.6762,139.6503,15z"
    - "N35.6762 E139.6503" / "35.6762°N, 139.6503°E"
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("请输入 GPS 坐标（例如 35.6762, 139.6503）")

    # 优先匹配 Google Maps URL 中的 @lat,lon
    m_url = re.search(r"@(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", raw)
    if m_url:
        lat, lon = float(m_url.group(1)), float(m_url.group(2))
    else:
        nums = re.findall(r"([NSns]?)\s*(-?\d+(?:\.\d+)?)\s*°?\s*([NSEWnsew]?)", raw)
        coords: list[float] = []
        for pre, val_s, suf in nums:
            if not val_s:
                continue
            v = float(val_s)
            hemi = (pre or suf).upper()
            if hemi in ("S", "W") and v > 0:
                v = -v
            coords.append(v)
            if len(coords) == 2:
                break
        if len(coords) < 2:
            raise ValueError("未能识别经纬度，请输入如：35.6762, 139.6503")
        lat, lon = coords[0], coords[1]

    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise ValueError(f"经纬度超出有效范围：纬度 {lat}（需 -90~90），经度 {lon}（需 -180~180）")
    return round(lat, 6), round(lon, 6)


def import_gpx_for_record(
    gpx_path: Path,
    record_id: int,
    total_frames: int = 36,
    camera: str = "",
) -> list[dict[str, Any]]:
    """
    导入标准 GPX 轨迹/航点文件（支持手机 GPS 记录器、Apple Watch、Garmin、Lightroom 导出）：
    - 优先读取 <wpt> 航点；若无航点则读取 <trkpt> 轨迹点并按帧数均匀采样映射到 #1..N 帧。
    """
    import xml.etree.ElementTree as ET

    tree = ET.parse(str(gpx_path))
    root = tree.getroot()

    def _strip_ns(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    def _extract_pts(tag_name: str) -> list[tuple[float, float, int, str | None]]:
        pts: list[tuple[float, float, int, str | None]] = []
        for elem in root.iter():
            if _strip_ns(elem.tag) != tag_name:
                continue
            lat_s = elem.attrib.get("lat")
            lon_s = elem.attrib.get("lon")
            if lat_s is None or lon_s is None:
                continue
            try:
                lat, lon = float(lat_s), float(lon_s)
            except ValueError:
                continue
            ts_ms = now_ms()
            name_val: str | None = None
            for ch in elem:
                ctag = _strip_ns(ch.tag)
                if ctag == "time" and ch.text:
                    try:
                        iso = ch.text.strip().replace("Z", "+00:00")
                        ts_ms = int(datetime.datetime.fromisoformat(iso).timestamp() * 1000)
                    except Exception:
                        pass
                elif ctag == "name" and ch.text:
                    name_val = ch.text.strip()
            pts.append((lat, lon, ts_ms, name_val))
        return pts

    pts = _extract_pts("wpt")
    if not pts:
        pts = _extract_pts("trkpt")
    if not pts:
        raise ValueError("该 GPX 文件中未找到有效的 <wpt> 或 <trkpt> 坐标点。")

    max_n = max(1, int(total_frames or 36))
    # 若轨迹点远多于总帧数，均匀采样至 max_n 个点
    if len(pts) > max_n:
        step = (len(pts) - 1) / max(1, max_n - 1)
        sampled = [pts[int(round(i * step))] for i in range(max_n)]
    else:
        sampled = pts

    entries: list[dict[str, Any]] = []
    for idx, (lat, lon, ts_ms, name_val) in enumerate(sampled, start=1):
        entries.append(
            {
                "recordId": int(record_id),
                "frame": idx,
                "timestampMs": ts_ms,
                "latitude": round(lat, 6),
                "longitude": round(lon, 6),
                "camera": camera,
                "note": name_val,
            }
        )
    return entries
