# -*- coding: utf-8 -*-
"""
RollEase Desktop — 帧号笔记解析、半卷换机身映射、GPS/GPX/CSV 解析与 EXIF 批量写入纯函数模块。
由 sync_store.py 拆分而出，sync_store.py 会继续 re-export 全部公开符号以保持 100% 向后兼容。
"""
from __future__ import annotations

import csv
import datetime
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import piexif


def now_ms() -> int:
    return int(time.time() * 1000)

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff",
    # 主流相机 RAW（奥林巴斯 ORF、哈苏 FFF/3FR、佳能/尼康/索尼/富士/松下/徕卡/飞思/适马）
    ".orf", ".fff", ".3fr", ".dng", ".cr2", ".cr3", ".nef", ".nrw",
    ".arw", ".sr2", ".srf", ".raf", ".rw2", ".pef", ".srw", ".iiq",
    ".x3f", ".erf", ".kdc", ".dcr",
}


# ---------------- 帧号笔记解析（与 Android ShootNoteCodec 100% 互通） ----------------

_FRAME_TAG_RE = re.compile(r"\[[^\]]*?第([0-9,\-\s]+)张([^\]]*)\]\s*(.*)")
_APERTURE_RE = re.compile(r"[fF]/(\d+(?:\.\d+)?)")
_SHUTTER_FRAC_RE = re.compile(r"\b1/(\d+)s?\b")
_SHUTTER_SEC_RE = re.compile(r"\b(\d+(?:\.\d+)?)s\b")
_ISO_RE = re.compile(r"\bISO\s*(\d{2,5})\b", re.IGNORECASE)
_FOCAL_RE = re.compile(r"\b(\d{2,3})\s*mm\b", re.IGNORECASE)
_GPS_NOTE_RE = re.compile(r"GPS[:\s]+(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)


_CAM_SEG_RE = re.compile(r"\((\d+)张\)$")


def current_camera_name(raw_camera: str | None) -> str:
    """解析手机端 CameraSwapCodec 编码的半卷换机身字符串，返回当前机身名。"""
    s = str(raw_camera or "").strip()
    if not s:
        return ""
    parts = [p.strip() for p in s.split("→") if p.strip()]
    if not parts:
        return ""
    return _CAM_SEG_RE.sub("", parts[-1]).strip()


def resolve_camera_for_frame(raw_camera: str | None, frame_no: int) -> str:
    """按帧号解析半卷换机身对应的实际拍摄机身（如 'Nikon F3(12张) → Leica M6'）。"""
    s = str(raw_camera or "").strip()
    if not s or "→" not in s:
        return _CAM_SEG_RE.sub("", s).strip() if s else ""
    parts = [p.strip() for p in s.split("→") if p.strip()]
    if not parts:
        return ""
    cum = 0
    for seg in parts:
        m = _CAM_SEG_RE.search(seg)
        clean_name = _CAM_SEG_RE.sub("", seg).strip()
        if m:
            cum += int(m.group(1))
            if int(frame_no) <= cum:
                return clean_name
        else:
            return clean_name
    return _CAM_SEG_RE.sub("", parts[-1]).strip()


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
        raw_cam = ((frame_meta.get("camera") if frame_meta else None) or "").strip()
        if raw_cam and "→" not in raw_cam:
            camera_str = raw_cam
        else:
            camera_str = resolve_camera_for_frame(raw_cam or default_camera, idx)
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
