# -*- coding: utf-8 -*-
"""RollEase Desktop 自动化回归测试（Sync v4 + 原子 EXIF/GPS 写入 + 错位拦截 + 异常跳过 + 并发 LAN 同步 + PIN 防爆破 + UI 契约回归）。"""
from __future__ import annotations

import concurrent.futures
import json
import os
os.environ["ROLLEASE_NO_STARTUP_PROMPT"] = "1"
os.environ["ROLLEASE_DISABLE_WEBVIEW2"] = "1"
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import piexif
from PIL import Image

from glass_theme import DESKTOP_SKINS
from lan_sync import LanSyncServer
from sync_store import (
    DesktopStore,
    _deg_to_dms_rational,
    export_roll_gpx,
    import_exif_csv_for_record,
    preview_roll_exif_mapping,
    write_roll_exif,
)


def test_sync_v4_and_gps_exif():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        store = DesktopStore(tmp_dir / "test.db")
        try:
            # 1. 合并带 frameExifLogs 的 v4 备份
            v4 = {
                "formatVersion": 4,
                "app": "FilmStock",
                "cameras": [{"id": 1, "name": "Nikon F3", "format": "135", "createdAtMillis": 1765000000000}],
                "films": [{
                    "id": 1, "name": "Kodak Portra 400", "format": "135",
                    "storedDateMillis": 1765000000000, "expiryDateMillis": 1800000000000,
                    "location": "冰箱", "addedAtMillis": 1765000000000, "status": 0,
                }],
                "loadRecords": [{
                    "id": 7, "filmId": 1, "filmName": "Kodak Portra 400",
                    "expiryDateMillis": 1800000000000, "loadedDateMillis": 1765600000000,
                    "camera": "Nikon F3", "finished": True, "shotCount": 2, "totalFrames": 36,
                    "pushPull": "+1", "shootNote": "[12/14 · 第1张 | 50mm · f/2.8 · 1/250s · ISO400] Shinjuku",
                    "syncId": "load-7", "updatedAtMillis": 1765605000000,
                }],
                "frameExifLogs": [
                    {"recordId": 7, "frame": 1, "timestampMs": 1765600100000, "latitude": 35.689487, "longitude": 139.691706, "camera": "Nikon F3", "note": "Tokyo"},
                    {"recordId": 7, "frame": 2, "timestampMs": 1765603700000, "latitude": -33.868820, "longitude": -151.209290, "camera": "Leica M6", "note": "Harbor"},
                ],
            }
            summary = store.merge_v4_dict(v4)
            assert summary["records"] == 1 and summary["exif_frames"] == 2, summary

            # 2. 兼容无 frameExifLogs 的 v3 备份（不清空已有 GPS 帧）
            v3 = {"formatVersion": 3, "app": "FilmStock", "cameras": [], "films": [], "loadRecords": []}
            summary2 = store.merge_v4_dict(v3)
            assert summary2["exif_frames"] == 2, summary2

            # 3. 真实原子写入 JPG EXIF + GPS 并回读校验
            photo_dir = tmp_dir / "roll_01"
            photo_dir.mkdir()
            for name in ("01.jpg", "02.jpg"):
                Image.new("RGB", (64, 48), (120, 130, 140)).save(photo_dir / name, "JPEG")

            rec = store.get_load_records()[0]
            exif_entries = store.get_frame_exif_for_record(rec)
            prev = preview_roll_exif_mapping(photo_dir, exif_entries)
            assert prev["jpg_count"] == 2 and not prev["mismatch"], prev

            written, gps_written, skipped, failed = write_roll_exif(photo_dir, rec, exif_entries)
            assert (written, gps_written, skipped, failed) == (2, 2, 0, 0), (written, gps_written, skipped, failed)
            # 确保没有残留 .tmp 文件
            assert not list(photo_dir.glob("*.tmp"))

            ex1 = piexif.load(str(photo_dir / "01.jpg"))
            assert ex1["0th"][piexif.ImageIFD.Model] == b"Nikon F3"
            assert ex1["GPS"][piexif.GPSIFD.GPSLatitudeRef] == b"N"
            assert ex1["GPS"][piexif.GPSIFD.GPSLongitudeRef] == b"E"
            assert piexif.ExifIFD.DateTimeOriginal in ex1["Exif"]

            ex2 = piexif.load(str(photo_dir / "02.jpg"))
            assert ex2["0th"][piexif.ImageIFD.Model] == b"Leica M6"
            assert ex2["GPS"][piexif.GPSIFD.GPSLatitudeRef] == b"S"
            assert ex2["GPS"][piexif.GPSIFD.GPSLongitudeRef] == b"W"

            # 4. 张数与帧数不一致时必须拒绝静默错标（P0-2）
            Image.new("RGB", (64, 48), (10, 20, 30)).save(photo_dir / "03.jpg", "JPEG")
            try:
                write_roll_exif(photo_dir, rec, exif_entries)
                raise AssertionError("Expected ValueError on photo/frame mismatch")
            except ValueError:
                pass

            # 5. EXIF 损坏的 JPG 必须跳过且不改写原文件（P1-1）
            bad_dir = tmp_dir / "bad_roll"
            bad_dir.mkdir()
            bad_jpg = bad_dir / "01.jpg"
            raw_corrupt = b"\xff\xd8\xff\xe1\x00\x10Exif\x00\x00CORRUPT_HEADER\xff\xd9"
            bad_jpg.write_bytes(raw_corrupt)
            w_bad, g_bad, s_bad, f_bad = write_roll_exif(bad_dir, rec, [])
            assert (w_bad, g_bad, s_bad, f_bad) == (0, 0, 1, 0), (w_bad, g_bad, s_bad, f_bad)
            assert bad_jpg.read_bytes() == raw_corrupt

            # 6. DMS 60 秒进位边界校验（P2-3）
            d, m, s = _deg_to_dms_rational(35.99999999)
            assert d == (36, 1) and m == (0, 1) and s == (0, 10000), (d, m, s)

            # 7. GPX 导出与 CSV 导入闭环
            gpx = export_roll_gpx(rec, exif_entries)
            assert '<wpt lat="35.689487" lon="139.691706">' in gpx and "</gpx>" in gpx

            csv_path = tmp_dir / "roll.csv"
            csv_path.write_text(
                "SourceFile,Frame,DateTimeOriginal,GPSLatitude,GPSLatitudeRef,GPSLongitude,GPSLongitudeRef,Model,Film,PushPull,UserComment\n"
                "frame_03.jpg,3,2026:12:14 02:30:00,31.230416,N,121.473701,E,Nikon F3,Kodak Portra 400,+1,Bund\n",
                encoding="utf-8",
            )
            imported = import_exif_csv_for_record(csv_path, 7)
            assert len(imported) == 1 and imported[0]["frame"] == 3 and abs(imported[0]["latitude"] - 31.230416) < 1e-6
        finally:
            store.conn.close()


def test_lan_sync_server_concurrency_and_pin_lockout():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "lan.db"
        srv = LanSyncServer(db_path=db, port=0, bind_host="127.0.0.1")
        url, orig_pin = srv.start()
        try:
            # 1. 连续 5 次错误 PIN 必须仅锁定来源 IP（120s），不全局重置 PIN（防单 IP DoS 打断合法配对）
            for i in range(LanSyncServer.MAX_PIN_FAILURES):
                srv._ip_backoff_until.clear()
                req_bad = urllib.request.Request(
                    f"{url}/api/sync",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "X-RollEase-Pin": "000000"},
                    method="POST",
                )
                try:
                    urllib.request.urlopen(req_bad, timeout=5)
                    raise AssertionError("Expected 403 for invalid PIN")
                except urllib.error.HTTPError as e:
                    assert e.code == 403, e.code
            assert srv.pin == orig_pin, "PIN must not be globally reset by a single bad IP"
            assert srv._ip_backoff_until.get("127.0.0.1", 0.0) > 0.0
            assert srv.fail_count.get("192.168.1.99", 0) == 0
            srv._ip_backoff_until.clear()
            active_pin = srv.pin

            # 2. 两台设备并发上传（验证 WAL + busy_timeout 不锁库，P1-3 / P2-5）
            def _upload_cam(cam_name: str, rec_id: int) -> int:
                payload = json.dumps({
                    "formatVersion": 4,
                    "app": "FilmStock",
                    "cameras": [{"id": rec_id, "name": cam_name, "format": "135", "createdAtMillis": 1765000000000 + rec_id}],
                    "films": [],
                    "loadRecords": [],
                    "frameExifLogs": [{"recordId": rec_id, "frame": 1, "timestampMs": 1765600000000, "latitude": 35.0, "longitude": 135.0, "camera": cam_name}],
                }).encode("utf-8")
                req_ok = urllib.request.Request(
                    f"{url}/api/sync",
                    data=payload,
                    headers={"Content-Type": "application/json", "X-RollEase-Pin": active_pin},
                    method="POST",
                )
                with urllib.request.urlopen(req_ok, timeout=10) as resp:
                    return resp.status

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_upload_cam, "Olympus OM-1", 11)
                f2 = pool.submit(_upload_cam, "Nikon F3", 12)
                assert f1.result() == 200 and f2.result() == 200

            # 验证两台设备数据都已完整落盘
            check_store = DesktopStore(db)
            try:
                cam_names = {c["name"] for c in check_store.get_cameras()}
                assert {"Olympus OM-1", "Nikon F3"}.issubset(cam_names), cam_names
                assert len(check_store.get_all_frame_exif_logs()) == 2
            finally:
                check_store.conn.close()
        finally:
            srv.stop()


def test_desktop_skins():
    import re
    from version import APP_VERSION as VER_SINGLE
    from sync_store import APP_VERSION, classify_roll_bucket, extract_frame_shooting_specs
    assert APP_VERSION == VER_SINGLE and re.match(r"^V\d+\.\d+\.\d+$", APP_VERSION), APP_VERSION
    assert len(DESKTOP_SKINS) == 1
    assert "classic_classic" in DESKTOP_SKINS and not DESKTOP_SKINS["classic_classic"].is_dark
    assert classify_roll_bucket({"syncId": "local-abc", "albumRelPath": "E:/a"}) == "unsynced_album"
    assert classify_roll_bucket({"syncId": "phone-1", "albumRelPath": None}) == "unsynced_info"
    assert classify_roll_bucket({"syncId": "phone-1", "albumRelPath": "E:/a"}) == "matched"
    sp = extract_frame_shooting_specs(
        ["50mm · f/2.8 · 1/250s · ISO400 夕阳逆光"],
        {"latitude": 35.6762, "longitude": 139.6503},
    )
    assert sp["lens"] == "50mm" and sp["aperture"] == "f/2.8" and sp["shutter"] == "1/250s" and sp["iso"] == "ISO 400" and sp["gps"] == "35.676200, 139.650300"


def test_local_folder_import_and_phone_bind():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        roll_dir = tmp / "2026-12_Tokyo_Portra400"
        roll_dir.mkdir()
        for i in range(1, 4):
            Image.new("RGB", (120, 80), (40 * i, 100, 160)).save(roll_dir / f"IMG_{i:04d}.jpg", "JPEG")

        store = DesktopStore(tmp / "local_first.db")
        try:
            rolls, photos = store.import_local_photo_folders(tmp)
            assert rolls == 1 and photos == 3
            recs = store.get_load_records()
            assert len(recs) == 1 and recs[0]["syncId"].startswith("local-")
            local_sid = recs[0]["syncId"]

            # 模拟手机同步进来一卷真实拍摄记录
            store.merge_v4_dict({
                "formatVersion": 4,
                "films": [],
                "cameras": [],
                "loadRecords": [{
                    "id": 77,
                    "syncId": "phone-roll-77",
                    "filmName": "Kodak Portra 400",
                    "camera": "Nikon F3",
                    "expiryDateMillis": 1796500000000,
                    "loadedDateMillis": 1765000000000,
                    "finished": True,
                    "stage": 2,
                    "shotCount": 3,
                    "totalFrames": 36,
                    "updatedAtMillis": 1765000001000,
                }],
                "frameExifLogs": [
                    {"recordId": 77, "frame": 1, "timestampMs": 1765000002000, "latitude": 35.6762, "longitude": 139.6503, "camera": "Nikon F3"}
                ],
            })
            bound_sid = store.bind_phone_roll_to_local_folder(local_sid, "phone-roll-77")
            assert bound_sid == "phone-roll-77"
            recs_after = store.get_load_records()
            assert len(recs_after) == 1
            assert recs_after[0]["filmName"] == "Kodak Portra 400"
            assert recs_after[0]["albumRelPath"] == str(roll_dir.resolve())
            assert len(store.get_frame_exif_for_record(recs_after[0])) == 1

            # 测试标星、非破坏性旋转、解除绑定、从库移除（不删硬盘原图）
            p1 = roll_dir / "IMG_0001.jpg"
            assert store.toggle_photo_star(p1) is True
            assert store.rotate_photo_preview(p1, 90) == 90
            store.unbind_roll_folder("phone-roll-77")
            assert store.get_load_records()[0]["albumRelPath"] is None
            store.delete_roll_record("phone-roll-77")
            assert len(store.get_load_records()) == 0
            assert p1.exists()  # 确认硬盘原图完好无损
        finally:
            store.conn.close()


def test_gps_workbench_and_gpx_import():
    from sync_store import import_gpx_for_record, parse_gps_text

    assert parse_gps_text("35.6762, 139.6503") == (35.6762, 139.6503)
    assert parse_gps_text("https://maps.google.com/@31.2304,121.4737,15z") == (31.2304, 121.4737)
    assert parse_gps_text("33.8688°S, 151.2093°E") == (-33.8688, 151.2093)

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        gpx = tmp / "tokyo.gpx"
        gpx.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">'
            '<wpt lat="35.6895" lon="139.6917"><name>Shinjuku</name></wpt>'
            '<wpt lat="35.6580" lon="139.7016"><name>Shibuya</name></wpt>'
            '</gpx>',
            encoding="utf-8",
        )
        entries = import_gpx_for_record(gpx, record_id=42, total_frames=36, camera="Nikon F3")
        assert len(entries) == 2
        assert entries[0]["frame"] == 1 and entries[0]["latitude"] == 35.6895
        assert entries[1]["frame"] == 2 and entries[1]["note"] == "Shibuya"

        store = DesktopStore(tmp / "gps.db")
        try:
            n = store.batch_set_roll_gps(42, 1, 3, 35.6762, 139.6503, camera="Nikon F3")
            assert n == 3
            store.set_frame_gps(42, 2, 31.2304, 121.4737, camera="Nikon F3")
            store.clear_frame_gps(42, 3)
            rows = {e["frame"]: e for e in store.get_all_frame_exif_logs(include_deleted=True) if e["recordId"] == 42}
            assert rows[1]["latitude"] == 35.6762
            assert rows[2]["latitude"] == 31.2304
            assert rows[3]["latitude"] is None and rows[3]["deletedAtMillis"] > 0
        finally:
            store.conn.close()


def test_review_v017_contracts():
    from app import RollEaseDesktopApp
    from sync_store import protect_secret, unprotect_secret

    # P1-9: DPAPI 加密 / 解密闭环
    enc = protect_secret("my-secret-app-pass-123")
    assert enc != "my-secret-app-pass-123" and enc.startswith("dpapi:"), enc
    assert unprotect_secret(enc) == "my-secret-app-pass-123"
    assert unprotect_secret("legacy-plain-pass") == "legacy-plain-pass"

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        store = DesktopStore(tmp / "contracts.db")
        try:
            # P0-3: merge_v4_dict 返回完整键
            summary = store.merge_v4_dict({
                "formatVersion": 4,
                "cameras": [{"id": 1, "name": "Leica M6", "format": "135", "createdAtMillis": 1765000000000}],
                "films": [{
                    "id": 1, "name": "Kodak Gold 200", "format": "135",
                    "storedDateMillis": 1765000000000, "expiryDateMillis": 1800000000000,
                    "location": "冰箱", "addedAtMillis": 1765000000000, "status": 0,
                }],
                "loadRecords": [{
                    "id": 88, "syncId": "roll-88", "filmName": "Kodak Gold 200",
                    "camera": "Leica M6", "expiryDateMillis": 1800000000000,
                    "loadedDateMillis": 1765600000000, "finished": True,
                    "shotCount": 2, "totalFrames": 36, "updatedAtMillis": 1765605000000,
                }],
                "frameExifLogs": [
                    {"recordId": 88, "frame": 1, "timestampMs": 1765600100000, "latitude": 35.0, "longitude": 135.0, "camera": "Leica M6"},
                ],
            })
            assert summary["in_stock"] == 1 and summary["films"] == 1
            assert summary["cameras"] == 1 and summary["records"] == 1
            assert summary["exif_frames"] == 1 and summary["frameExifLogs"] == 1

            # P0-1: get_load_records 返回 remoteId 而非 id，_record_remote_id 必须正确解析
            rec = store.get_load_records()[0]
            assert "id" not in rec and rec["remoteId"] == 88
            assert RollEaseDesktopApp._record_remote_id(rec) == 88

            # P0-2: preview_roll_exif_mapping 返回 mismatch 与 sample
            pdir = tmp / "photos"
            pdir.mkdir()
            Image.new("RGB", (64, 48), (100, 110, 120)).save(pdir / "01.jpg", "JPEG")
            prev = preview_roll_exif_mapping(pdir, store.get_frame_exif_for_record(rec))
            assert "mismatch" in prev and prev["mismatch"] is False
            assert prev["sample"] == [(1, "01.jpg")], prev

            # P1-3: 桌面端修改或清除单帧 GPS 后，updatedAtMillis 递增，旧同步包不能覆写回来
            store.set_frame_gps(88, 1, 31.2304, 121.4737, camera="Leica M6")
            store.clear_frame_gps(88, 1)
            # 模拟旧手机同步包（timestampMs 仍为旧时间）
            store.merge_v4_dict({
                "formatVersion": 4,
                "cameras": [], "films": [], "loadRecords": [],
                "frameExifLogs": [
                    {"recordId": 88, "frame": 1, "timestampMs": 1765600100000, "latitude": 35.0, "longitude": 135.0, "camera": "Leica M6"},
                ],
            })
            # 默认查询不复活已清除的旧坐标；含墓碑查询确认 lat/lon 仍为空
            assert [e for e in store.get_frame_exif_for_record(rec) if e["frame"] == 1] == []
            row1 = [e for e in store.get_frame_exif_for_record(rec, include_deleted=True) if e["frame"] == 1][0]
            assert row1["latitude"] is None and row1["longitude"] is None and row1["deletedAtMillis"] > 0, row1

            # V0.1.8: 绑定本地/手机卷时迁移 frame_exif_logs 必须携带 updatedAtMillis
            local_dir = tmp / "local_roll"
            local_dir.mkdir()
            Image.new("RGB", (64, 48), (50, 60, 70)).save(local_dir / "01.jpg", "JPEG")
            store.import_local_photo_folders(local_dir)
            local_rec = [r for r in store.get_load_records() if r["syncId"].startswith("local-")][0]
            store.set_frame_gps(int(local_rec["remoteId"]), 2, 39.9042, 116.4074, camera="Leica M6")
            store.bind_phone_roll_to_local_folder(local_rec["syncId"], "roll-88")
            migrated_row = store.conn.execute(
                "SELECT updatedAtMillis, latitude FROM frame_exif_logs WHERE recordId = 88 AND frame = 2"
            ).fetchone()
            assert migrated_row is not None and int(migrated_row["updatedAtMillis"]) > 0, dict(migrated_row)

            # V0.1.8: 官方 经典 颜色常量断言
            p_skin = DESKTOP_SKINS["classic_classic"]
            assert p_skin.bg == "#FFFFFF" and p_skin.sidebar_bg == "#F3F3F3"
            assert p_skin.accent == "#25648B" and p_skin.accent_soft == "#83A7BD"

            # V0.2.6: 解绑跨端 LWW 同步（NULL 覆写）+ tombstone 软删除防复活
            store.unbind_roll_folder("roll-88")
            rec_unb = store.get_load_records()[0]
            assert rec_unb["albumRelPath"] is None and int(rec_unb["albumUpdatedAtMillis"]) > 0
            # 旧同步包带旧 albumRelPath 但 albumUpdatedAtMillis=0，不能把解绑覆盖回来
            store.merge_v4_dict({
                "formatVersion": 4, "cameras": [], "films": [],
                "loadRecords": [{
                    "id": 88, "syncId": "roll-88", "filmName": "Kodak Gold 200",
                    "camera": "Leica M6", "expiryDateMillis": 1800000000000,
                    "loadedDateMillis": 1765600000000, "finished": True,
                    "shotCount": 2, "totalFrames": 36, "updatedAtMillis": 1765605000000,
                    "albumRelPath": "E:/stale/folder", "albumUpdatedAtMillis": 0,
                }],
            })
            assert store.get_load_records()[0]["albumRelPath"] is None

            # 软删除后，旧同步包不能让该卷“复活”
            store.delete_roll_record("roll-88")
            assert len(store.get_load_records()) == 0
            assert len(store.get_load_records(include_deleted=True)) == 1
            store.merge_v4_dict({
                "formatVersion": 4, "cameras": [], "films": [],
                "loadRecords": [{
                    "id": 88, "syncId": "roll-88", "filmName": "Kodak Gold 200",
                    "camera": "Leica M6", "expiryDateMillis": 1800000000000,
                    "loadedDateMillis": 1765600000000, "finished": True,
                    "shotCount": 2, "totalFrames": 36, "updatedAtMillis": 1765605000000,
                }],
            })
            assert len(store.get_load_records()) == 0, "Soft-deleted roll must not resurrect on older sync!"

            # V0.8.4 联动：films.productionDateMillis 双向往返 + 快速装填记录（filmId=0, expiryDateMillis=0）
            store.merge_v4_dict({
                "formatVersion": 4,
                "cameras": [],
                "films": [{
                    "syncId": "film-prod-1",
                    "name": "CineStill 400D",
                    "format": "135",
                    "storedDateMillis": 1766200000000,
                    "expiryDateMillis": 1860800000000,
                    "productionDateMillis": 1766000000000,
                    "location": "冰箱",
                    "updatedAtMillis": 1766200000000,
                }],
                "loadRecords": [{
                    "id": 99,
                    "syncId": "quick-load-99",
                    "filmId": 0,
                    "filmName": "Kodak UltraMax 400",
                    "expiryDateMillis": 0,
                    "loadedDateMillis": 1766200000000,
                    "camera": "Nikon F3",
                    "totalFrames": 36,
                    "updatedAtMillis": 1766200000000,
                }],
            })
            exported_v4 = store.build_v4_json_dict()
            f_out = [x for x in exported_v4["films"] if x["syncId"] == "film-prod-1"][0]
            assert f_out["productionDateMillis"] == 1766000000000, f_out
            r_out = [x for x in exported_v4["loadRecords"] if x["syncId"] == "quick-load-99"][0]
            assert r_out["filmId"] == 0 and r_out["expiryDateMillis"] == 0, r_out
        finally:
            store.conn.close()


def test_ui_zoom_pan_and_zero_flash():
    """验证分栏预览 & 单图看图模式的零闪烁就地复用、Photoshop 平滑缩放与自适应满屏缩放。"""
    import app as desktop_app
    import sync_store

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        pdir = tmp / "roll_ui_test"
        pdir.mkdir()
        for i in range(1, 7):
            Image.new("RGB", (480, 320), (35 * i % 255, 110, 170)).save(pdir / f"IMG_{i:04d}.jpg", "JPEG")

        win = desktop_app.RollEaseDesktopApp()
        win.withdraw()
        try:
            win.store.conn.close()
            win.store = sync_store.DesktopStore(tmp / "ui_smoke.db")
            win.selected_roll_id = None
            win.store.import_local_photo_folders(pdir)
            from i18n import LANG_EN, LANG_ZH
            win._set_ui_lang(LANG_ZH)
            win._refresh_view()
            win.update()

            # 1. 默认视图为全宽白底平铺，无顶栏裁切，左栏切换标签页就地复用
            assert win.view_mode == "grid"
            assert win.top_bar.winfo_reqheight() >= 40
            menu_w = win.nametowidget(win.cget("menu"))
            top_labels = [menu_w.entrycget(i, "label") for i in range(1, menu_w.index("end") + 1)]
            assert top_labels == ["文件", "编辑", "视图", "工具", "帮助"], top_labels
            # 验证中英即时切换：切到 English 后菜单栏与顶栏立即变为英文
            win._set_ui_lang(LANG_EN)
            win.update()
            menu_en = win.nametowidget(win.cget("menu"))
            en_labels = [menu_en.entrycget(i, "label") for i in range(1, menu_en.index("end") + 1)]
            assert en_labels == ["File", "Edit", "View", "Tools", "Help"], en_labels
            win._set_ui_lang(LANG_ZH)
            win.update()
            assert len(win.top_bar.winfo_children()) == 5, len(win.top_bar.winfo_children())
            first_row = win._left_row_registry[0][2]
            for tab in ("gps", "stock", "cameras", "sync", "albums"):
                win._switch_tab(tab)
                win.update()
            assert win._left_row_registry[0][2] is first_row

            # 2. 大图平铺与分栏模式自适应就地缩放 + Ctrl/Shift 多选与全选
            assert win._active_grid_resize_cb is not None
            win._select_all_current_photos()
            assert len(win.selected_frames) == 6
            assert "已选 6 张" in win.tray_info_lbl.cget("text")
            win._clear_multi_selection()
            assert len(win.selected_frames) == 1
            win._thumb_size_var.set(100)
            win._active_grid_resize_cb(False)

            win._set_view_mode("split")
            win.update()
            split_pane = [w for w in win.stage_host.winfo_children() if w.winfo_class() == "Panedwindow"][0]
            right_host = split_pane.winfo_children()[1]
            zc_split = right_host._preview_ui["zoom_cv"]
            stage_before = list(win.stage_host.winfo_children())

            win._step_selected_photo(1)
            win._shortcut_rotate_selected(90)
            win._shortcut_star_selected()
            zc_split.zoom_by(1.18, fast=False)
            assert zc_split.current_scale() > 0.15
            zc_split.set_zoom(1.5, fast=False)
            assert abs(zc_split.current_scale() - 1.5) < 1e-6
            zc_split.set_fit()
            assert right_host._preview_ui["zoom_cv"] is zc_split
            assert list(win.stage_host.winfo_children()) == stage_before

            # 3. 单图看图模式：切图/旋转/标星/PS连续缩放全部就地复用零闪烁
            win._set_view_mode("full")
            win.update()
            assert win._full_viewer_ui is not None
            zc_full = win._full_viewer_ui["zoom_cv"]
            root_before = win._full_viewer_ui["root_box"]

            win._step_selected_photo(1)
            win._shortcut_rotate_selected(90)
            win._shortcut_star_selected()
            win._shortcut_zoom_canvas("in")
            win._shortcut_zoom_canvas("100")
            assert abs(zc_full.current_scale() - 1.0) < 1e-6
            win._shortcut_zoom_canvas("in")
            assert abs(zc_full.current_scale() - 1.18) < 1e-3
            win._shortcut_zoom_canvas("fit")
            win.update()
            assert win._full_viewer_ui["zoom_cv"] is zc_full
            assert win._full_viewer_ui["root_box"] is root_before

            # 4. P1-E: 实时搜索过滤不得销毁搜索输入框（保持键盘焦点）
            search_ent_before = win._search_entry
            win._search_var.set("roll")
            win._apply_search_filter()
            win.update()
            assert win._search_entry is search_ent_before and search_ent_before.winfo_exists()

            # 5. P0-A / P0-B / P1-C: 1060×680 最小尺寸实测几何不裁切（底栏、分栏底部信息区、顶条按钮全部在可视范围内）
            win.geometry("1060x680")
            win.deiconify()
            win.update()
            win_h = win.winfo_height()
            assert win.dock.winfo_y() + win.dock.winfo_height() <= win_h + 2, (win.dock.winfo_y(), win.dock.winfo_height(), win_h)

            win._set_view_mode("split")
            win.update()
            split_pane2 = [w for w in win.stage_host.winfo_children() if w.winfo_class() == "Panedwindow"][0]
            rh2 = split_pane2.winfo_children()[1]
            p_ui = rh2._preview_ui
            assert p_ui["btn_box"].winfo_x() + p_ui["btn_box"].winfo_width() <= p_ui["bar"].winfo_width() + 2
            assert p_ui["info"].winfo_y() + p_ui["info"].winfo_height() <= rh2.winfo_height() + 2

            win._set_view_mode("full")
            win.update()
            f_ui = win._full_viewer_ui
            assert f_ui["btn_grp"].winfo_x() + f_ui["btn_grp"].winfo_width() <= f_ui["top"].winfo_width() + 2
            win._toggle_full_side_panel()
            assert win._full_side_collapsed is True
            win._toggle_full_side_panel()
            assert win._full_side_collapsed is False

            # V0.3.4: Windows NumLock(0x0008) 开启时，裸滚轮必须切图、Ctrl+滚轮必须缩放
            zc = win._full_viewer_ui["zoom_cv"]
            step_calls = []
            orig_cb = zc._on_bare_wheel
            zc._on_bare_wheel = lambda d: step_calls.append(d)
            zc._last_wheel_ts = 0.0
            ev_bare_numlock = type("_Ev", (), {"delta": -120, "state": 0x0008, "x": 100, "y": 100})()
            zc._on_wheel(ev_bare_numlock)
            assert step_calls == [1], f"NumLock 开启时裸滚轮应切图而非缩放，实际={step_calls}"
            s_before = zc.current_scale()
            ev_ctrl_numlock = type("_Ev", (), {"delta": 120, "state": 0x0004 | 0x0008, "x": 100, "y": 100})()
            zc._on_wheel(ev_ctrl_numlock)
            assert zc.current_scale() > s_before, "Ctrl+滚轮应放大画布"
            zc._on_bare_wheel = orig_cb

            # V0.2.7: 暗房模式也提供拍摄参数 HUD + 暗色侧栏参数预览；大/中/小界面模式切换正常
            win._toggle_dark_slideshow()
            win.update()
            assert win._full_viewer_ui["hud_lbl"] is not None and win._full_viewer_ui["side_frame"] is not None
            assert "IMG_" in win._full_viewer_ui["title_lbl"].cget("text")
            win._set_ui_scale("large")
            win._set_ui_scale("small")
            win.update()
            assert win.ui_scale == "small"

            # V0.2.8: GPS 坐标台内置交互式地图挂载验证
            rec0 = win.store.get_load_records()[0]
            rid0 = int(rec0["remoteId"])
            win.store.set_frame_gps(rid0, 1, 35.6895, 139.6917, camera="Nikon F3")
            win.store.set_frame_gps(rid0, 2, 35.6580, 139.7016, camera="Nikon F3")
            win._switch_tab("gps")
            win.update()
            assert getattr(win, "_active_map_widget", None) is not None

            # V0.3.0 / V0.3.1: 翻拍冲扫暗房标签页挂载与防重复堆叠验证
            win._switch_tab("darkroom")
            win._render_darkroom_tab()
            win._render_darkroom_tab()
            win.update()
            assert win._active_zoom_canvas is not None
            assert len(win.stage_host.winfo_children()) == 1, len(win.stage_host.winfo_children())

            # 2026-12-24 裁切九宫格：选模式 → overlay → 拖角约束比例 → 完成 → 清除恢复
            zc_dk = win._active_zoom_canvas
            ca = win._darkroom_crop_actions
            ca["clear"]()
            win.update()
            assert zc_dk._pil is not None

            # 2026-12-25: PS 45° 吸管图标、Win32 原生 .cur 光标（纯 ASCII 路径）与重绘不覆盖光标验证
            from glass_theme import get_eyedropper_cursor_spec, make_eyedropper_icon
            ed_spec = get_eyedropper_cursor_spec()
            assert ed_spec.startswith("@") and ed_spec[1:].isascii() and Path(ed_spec[1:]).exists(), f"无效吸管光标路径: {ed_spec}"
            ic_off = make_eyedropper_icon(14, active=False)
            ic_on = make_eyedropper_icon(14, active=True)
            assert ic_off.width() == 14 and ic_on.width() == 14
            zc_dk.set_cursor_override(ed_spec)
            zc_dk.set_image(zc_dk._pil, reset_view=False, fast=False)
            assert str(zc_dk.cget("cursor")) == ed_spec, f"重绘后吸管光标被覆盖: {zc_dk.cget('cursor')}"
            zc_dk.set_cursor_override(None)
            assert str(zc_dk.cget("cursor")) in ("hand2", "fleur"), f"取消吸管后未恢复常规光标: {zc_dk.cget('cursor')}"

            # 2026-12-25 (V0.3.5): 内置 173 款胶卷封面、36 款相机品牌 LOGO 与智能匹配验证
            from sync_store import FILM_ICON_DIR
            assert len(list(FILM_ICON_DIR.glob("film_*.webp"))) >= 170, "内置胶卷图标数量不足 170"
            assert len(list(FILM_ICON_DIR.glob("cam_*.webp"))) >= 30, "内置相机 LOGO 数量不足 30"
            assert win.assets.get_film_icon("Kodak Portra 400", 32) is not None
            assert win.assets.get_film_icon("Portra 400", 32) is not None
            assert win.assets.get_film_icon("Alien Film 5203 50D", 32) is not None
            assert win.assets.get_film_icon("123", 32) is None, "纯数字本地相册不应误匹配胶卷图标"
            assert win.assets.resolve_cam_logo_key("OM-1") == "olympus"
            assert win.assets.resolve_cam_logo_key("Canon ae1") == "canon"
            ca["select_mode"]("1:1")
            win.update()
            assert len(zc_dk.find_withtag("crop_overlay")) > 0, "裁切模式未画九宫格"
            cbox = win._darkroom_params.crop_box
            Wc, Hc = zc_dk._pil.size
            assert abs((cbox[2] - cbox[0]) * Wc - (cbox[3] - cbox[1]) * Hc) <= 2.5, cbox
            rect = ca["canvas_rect"]()
            assert ca["hit_test"](int(rect[0]), int(rect[1])) == "nw", rect
            class _Ev:
                pass
            ev = _Ev()
            ev.x, ev.y = int(rect[0]), int(rect[1])
            ca["press"](ev)
            ev.x, ev.y = int(rect[0] + 30), int(rect[1] + 20)
            ca["motion"](ev)
            ca["release"](ev)
            win.update()
            cb2 = win._darkroom_params.crop_box
            assert cb2 != cbox, "拖角未改变 crop_box"
            assert abs((cb2[2] - cb2[0]) * Wc - (cb2[3] - cb2[1]) * Hc) <= 2.5, cb2
            ca["finish"]()
            win.update()
            assert abs(zc_dk._pil.width - zc_dk._pil.height) <= 2, zc_dk._pil.size
            assert zc_dk.find_withtag("crop_overlay") == ()
            ca["clear"]()
            win.update()
            assert win._darkroom_params.crop_box is None

            # 2026-12-24 相册看图不再只有 640 预览：缩略图仍 640；分栏/全屏 viewer 档 1920；
            # HUD 「分辨率」改用原图尺寸（_get_original_image_dims）。
            from app import VIEWER_PREVIEW_MAX_SIDE
            big_album_img = tmp / "big_album_preview_2600x1700.jpg"
            Image.new("RGB", (2600, 1700), (70, 90, 110)).save(big_album_img, "JPEG")
            prev_small = win._get_base_preview_pil(big_album_img)
            prev_big = win._get_base_preview_pil(big_album_img, max_side=VIEWER_PREVIEW_MAX_SIDE)
            assert max(prev_small.size) == 640, prev_small.size
            assert max(prev_big.size) == 1920, prev_big.size
            assert abs(prev_big.width / prev_big.height - 2600 / 1700) < 0.01, prev_big.size
            assert win._get_original_image_dims(big_album_img) == (2600, 1700)

            win.withdraw()
        finally:
            win._on_close()


def test_film_darkroom_engine():
    """验证 100% 原创光学密度底片反相（彩负/黑白/正片）、吸管采样与非破坏性批量冲洗。"""
    import numpy as np
    from film_darkroom import (
        DarkroomParams,
        batch_develop_photos,
        detect_inner_frame_box,
        develop_image,
        sample_film_base_from_point,
    )

    # 构造模拟彩负底片：外圈橙色片基 (220, 150, 95)，中心暗部（正片应为亮部）(55, 42, 35)
    arr = np.full((120, 160, 3), [220, 150, 95], dtype=np.uint8)
    arr[30:90, 40:120] = [55, 42, 35]
    neg_im = Image.fromarray(arr, mode="RGB")

    # 1. 吸管采样橙色片基
    base_rgb = sample_film_base_from_point(neg_im, 10, 10)
    assert abs(base_rgb[0] - 220) < 2 and abs(base_rgb[1] - 150) < 2 and abs(base_rgb[2] - 95) < 2, base_rgb

    # 2. 彩负反相（Linear + Dmin 管线）：片基变暗、暗底片中心变为亮正片
    pos_im = develop_image(neg_im, DarkroomParams(film_mode="color_neg", base_rgb=base_rgb, border_trim_pct=0.0))
    pos_arr = np.asarray(pos_im)
    center_luma = float(pos_arr[60, 80].mean())
    border_luma = float(pos_arr[10, 10].mean())
    assert center_luma > border_luma + 120, (center_luma, border_luma)

    # 2b. 验收核心：线性空间合成橙色片基 [0.86, 0.62, 0.40] × 中性灰阶负片，反相后各灰阶严格 R≈G≈B（彻底消除偏蓝）
    from film_darkroom import _linear_to_srgb
    dmin_lin = np.array([0.86, 0.62, 0.40], dtype=np.float32)
    wedge_lin = np.zeros((100, 160, 3), dtype=np.float32)
    # 外圈 10% 放置未曝光橙色片基，内部 4 级中性灰阶（不同密度透射率）
    wedge_lin[:, :, :] = dmin_lin
    wedge_lin[12:88, 18:50] = dmin_lin * 0.72
    wedge_lin[12:88, 50:82] = dmin_lin * 0.36
    wedge_lin[12:88, 82:114] = dmin_lin * 0.16
    wedge_lin[12:88, 114:142] = dmin_lin * 0.05
    wedge_srgb = np.round(_linear_to_srgb(wedge_lin) * 255.0).astype(np.uint8)
    wedge_im = Image.fromarray(wedge_srgb, mode="RGB")

    # 自动片基检测（外圈环带）与手动吸管片基结果一致，且全部灰阶无偏蓝 (|R-B| <= 3)
    auto_out = np.asarray(develop_image(wedge_im, DarkroomParams(film_mode="color_neg", border_trim_pct=10.0)))
    manual_base = sample_film_base_from_point(wedge_im, 4, 4, radius=2)
    manual_out = np.asarray(develop_image(wedge_im, DarkroomParams(film_mode="color_neg", base_rgb=manual_base, border_trim_pct=10.0)))
    for cx in (34, 66, 98, 128):
        px_a = auto_out[50, cx].astype(int)
        px_m = manual_out[50, cx].astype(int)
        assert int(px_a.max() - px_a.min()) <= 3, f"自动去色罩灰阶偏色: {px_a}"
        assert int(px_m.max() - px_m.min()) <= 3, f"手动去色罩灰阶偏色: {px_m}"
        assert int(np.abs(px_a - px_m).max()) <= 3, f"自动与手动片基不一致: {px_a} vs {px_m}"

    # 2b2. 高光层次回归（2026-12-24 P9100126 修复）：旧相纸双 Softplus 会把 norm>~0.74
    # 的高光全部钉在同一个 243/255 平台（天空蓝色与路面层次被压平）。合成底片高密度端
    # 连续 9 级灰阶必须逐级递增、不能出现多级落在同一白点的平台。
    hi_fac = np.array([0.55, 0.40, 0.28, 0.20, 0.14, 0.10, 0.07, 0.05, 0.035], dtype=np.float32)
    hi_lin = np.zeros((100, 160, 3), dtype=np.float32)
    hi_lin[:, :, :] = dmin_lin
    for i, factor in enumerate(hi_fac):
        hi_lin[12:88, 18 + i * 13: 18 + i * 13 + 12] = dmin_lin * factor
    hi_im = Image.fromarray(np.round(_linear_to_srgb(hi_lin) * 255.0).astype(np.uint8), mode="RGB")
    hi_out = np.asarray(develop_image(hi_im, DarkroomParams(
        film_mode="color_neg", base_rgb=manual_base, border_trim_pct=0.0)))
    hi_vals = [float(hi_out[50, 18 + i * 13 + 6].mean()) for i in range(len(hi_fac))]
    assert all(b > a + 5.0 for a, b in zip(hi_vals[-5:-1], hi_vals[-4:])), f"高光层次被压平: {hi_vals}"
    assert len({round(v) for v in hi_vals}) >= 8, hi_vals

    # 2b3. 满幅无边框回退（2026-12-24）：无白灯箱/片边的 NEF 满幅翻拍，外圈 active 占比高，
    # 不能再按最大连续投影切局部框（会误把画面内部当边框）；应回退为略内缩整幅。
    yy, xx = np.mgrid[0:100, 0:150]
    ff_lin = np.zeros((100, 150, 3), dtype=np.float32)
    ff_lin[:, :, 0] = 0.18 + 0.08 * xx / 150.0
    ff_lin[:, :, 1] = 0.14 + 0.05 * yy / 100.0
    ff_lin[:, :, 2] = 0.055 + 0.02 * xx / 150.0
    ff_box = detect_inner_frame_box(ff_lin, np.array([0.105, 0.12, 0.04], dtype=np.float32))
    assert ff_box == (0.05, 0.05, 0.95, 0.95), ff_box

    # 2b4. 暗部薄密度层次回归（2026-12-24 DSC_0562 门前暗部丢失）：Dmin 之上的暗部透射率
    # （lin 略高于 dmin，负片上是近片基的薄密度区）旧代码被 trans clip 成 1 → density 0 → 同一纯黑。
    # 现在必须逐级可辨（单调整段），不能全部压成 0。
    sh_lin = np.zeros((100, 160, 3), dtype=np.float32)
    sh_lin[:, :, :] = dmin_lin
    for i, factor in enumerate(np.array([1.00, 1.02, 1.04, 1.06, 1.09, 1.12], dtype=np.float32)):
        sh_lin[20:80, 20 + i * 22: 20 + i * 22 + 18] = dmin_lin * factor
    sh_im = Image.fromarray(np.round(_linear_to_srgb(sh_lin) * 255.0).astype(np.uint8), mode="RGB")
    sh_base = tuple(float(v) for v in np.round(_linear_to_srgb(dmin_lin) * 255.0))
    sh_out = np.asarray(develop_image(sh_im, DarkroomParams(
        film_mode="color_neg", base_rgb=sh_base, border_trim_pct=0.0)))
    sh_vals = [float(sh_out[50, 20 + i * 22 + 8].mean()) for i in range(6)]
    assert all(b < a - 3.0 for a, b in zip(sh_vals, sh_vals[1:])), f"近片基暗部层次被压平: {sh_vals}"
    assert len({round(v) for v in sh_vals}) >= 5, sh_vals

    # 2c. P1 中灰吸管白平衡验证：故意给灰阶加蓝色偏，用中灰吸管校正后恢复 R≈G≈B
    cast_lin = wedge_lin.copy()
    cast_lin[12:88, 18:142, 2] *= 0.65  # 蓝通道透射偏低 -> 正片偏蓝
    cast_im = Image.fromarray(np.round(_linear_to_srgb(cast_lin) * 255.0).astype(np.uint8), mode="RGB")
    neu_pt = sample_film_base_from_point(cast_im, 66, 50, radius=3)
    wb_out = np.asarray(develop_image(cast_im, DarkroomParams(film_mode="color_neg", base_rgb=manual_base, neutral_rgb=neu_pt, border_trim_pct=10.0)))
    px_wb = wb_out[50, 66].astype(int)
    assert int(px_wb.max() - px_wb.min()) <= 3, f"中灰吸管未校正偏色: {px_wb}"

    # 3. 黑白负片反相：三通道严格相等
    bw_im = develop_image(neg_im, DarkroomParams(film_mode="bw_neg", border_trim_pct=0.0))
    bw_arr = np.asarray(bw_im)
    assert np.array_equal(bw_arr[:, :, 0], bw_arr[:, :, 1]) and np.array_equal(bw_arr[:, :, 1], bw_arr[:, :, 2])

    # 4. 正片调色与非破坏性批量输出
    graded = develop_image(
        pos_im,
        DarkroomParams(film_mode="positive", exposure=0.2, contrast=10, highlights=-5, shadows=8, temperature=10, tint=-4, saturation=12),
    )
    assert graded.size == neg_im.size

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        p1 = tmp / "neg_01.jpg"
        neg_im.save(p1, "JPEG")
        outs = batch_develop_photos([p1], DarkroomParams(film_mode="color_neg", border_trim_pct=0.0), tmp / "developed")
        assert len(outs) == 1 and outs[0].exists() and p1.exists()
        with Image.open(outs[0]) as out_meta:
            assert out_meta.info.get("icc_profile"), "批量导出 JPEG 未嵌 sRGB ICC"
            assert tuple(out_meta.info.get("dpi", (0, 0)))[:2] == (300, 300), out_meta.info.get("dpi")


def test_note_embedded_gps_and_contact_sheet_matcher():
    """验证 V0.3.4 两项新能力：1) 手机端 shootNote 内嵌 GPS 自动解析同步；2) 整页底片照切分与乱序照片自动对齐。"""
    import numpy as np
    from PIL import ImageDraw
    from contact_sheet_matcher import (
        clear_album_frame_order,
        match_photos_to_sheet,
        save_album_frame_order,
        slice_contact_sheet,
    )
    from sync_store import extract_frame_shooting_specs, extract_gps_entries_from_shoot_note, list_roll_photos

    # 1. shootNote 内嵌 GPS 文本解析 + merge_v4_dict 自动落库 + extract_frame_shooting_specs 回退
    sample_note = (
        "[05/12 · 整卷 · 迫冲 +1 EV] 东京街头\n"
        "[05/12 · 第1张 · 50mm · f/2 · 1/500s · ISO400 · GPS 35.689500,139.691700] 银座十字路口\n"
        "[05/12 · 第2张 · 50mm · f/5.6 · 1/250s · GPS 35.658034,139.701636] 涩谷天桥\n"
    )
    gps_rows = extract_gps_entries_from_shoot_note(sample_note, 901)
    assert len(gps_rows) == 2
    assert gps_rows[0]["frame"] == 1 and abs(gps_rows[0]["latitude"] - 35.6895) < 1e-5
    assert gps_rows[1]["frame"] == 2 and abs(gps_rows[1]["longitude"] - 139.701636) < 1e-5

    specs = extract_frame_shooting_specs(
        ["[05/12 · 第1张 · 50mm · f/2 · 1/500s · ISO400 · GPS 35.689500,139.691700] 银座十字路口"],
        None,
    )
    assert specs["gps"] is not None and "35.6895" in specs["gps"], specs

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        store = DesktopStore(tmp / "test_note_gps.db")
        try:
            payload = {
                "schemaVersion": 4,
                "inStock": [],
                "cameras": [],
                "loadRecords": [
                    {
                        "id": 901,
                        "syncId": "roll-gps-note-01",
                        "filmName": "Kodak Portra 400",
                        "camera": "Leica M6",
                        "loadedDateMillis": 1734700000000,
                        "status": "FINISHED",
                        "totalFrames": 36,
                        "shotCount": 2,
                        "shootNote": sample_note,
                        "updatedAtMillis": 1734700000000,
                    }
                ],
                "frameExifLogs": [],  # 手机端不再写独立 GPS 文件，全部从 shootNote 解析
            }
            summary = store.merge_v4_dict(payload)
            assert summary["exif_frames"] >= 2, summary
            recs = store.get_load_records()
            assert len(recs) == 1
            exifs = {int(e["frame"]): e for e in store.get_frame_exif_for_record(recs[0])}
            assert 1 in exifs and 2 in exifs
            assert abs(exifs[1]["latitude"] - 35.6895) < 1e-5
            assert abs(exifs[2]["longitude"] - 139.701636) < 1e-5
        finally:
            store.conn.close()

        # 2. 合成 2×2 整页正片接触印样 + 乱序且部分旋转的 4 张独立照片，验证自动对齐 100% 命中
        patterns = []
        cell_w, cell_h = 120, 90
        # 4 张几何/色彩结构明显不同的合成图
        for idx in range(4):
            im = Image.new("RGB", (cell_w, cell_h), (240, 240, 240))
            dr = ImageDraw.Draw(im)
            if idx == 0:
                dr.rectangle([0, 0, 60, 90], fill=(20, 40, 180))
                dr.ellipse([65, 10, 115, 60], fill=(220, 60, 40))
            elif idx == 1:
                dr.rectangle([0, 0, 120, 45], fill=(30, 150, 50))
                dr.rectangle([20, 50, 100, 85], fill=(20, 20, 20))
            elif idx == 2:
                dr.polygon([(10, 80), (60, 10), (110, 80)], fill=(180, 110, 20))
                dr.rectangle([0, 0, 35, 35], fill=(25, 25, 90))
            else:
                dr.rectangle([60, 0, 120, 90], fill=(160, 30, 140))
                dr.rectangle([10, 45, 55, 85], fill=(30, 120, 160))
            patterns.append(im)

        # 拼成 2×2 整页印样
        sheet = Image.new("RGB", (cell_w * 2, cell_h * 2), (255, 255, 255))
        sheet.paste(patterns[0], (0, 0))
        sheet.paste(patterns[1], (cell_w, 0))
        sheet.paste(patterns[2], (0, cell_h))
        sheet.paste(patterns[3], (cell_w, cell_h))
        sheet_path = tmp / "contact_sheet.png"
        sheet.save(sheet_path)

        # 乱序保存 4 张数码照，并故意旋转其中一张 180°
        album = tmp / "roll_album"
        album.mkdir()
        shuffled_order = [2, 0, 3, 1]
        photo_paths = []
        for k, p_idx in enumerate(shuffled_order):
            out_im = patterns[p_idx].transpose(Image.Transpose.ROTATE_180) if p_idx == 2 else patterns[p_idx]
            pp = album / f"scan_{k:02d}_orig{p_idx}.png"
            out_im.save(pp)
            photo_paths.append(pp)

        cells = slice_contact_sheet(
            sheet_path,
            rows=2,
            cols=2,
            margin_left_pct=0.0,
            margin_right_pct=0.0,
            margin_top_pct=0.0,
            margin_bottom_pct=0.0,
            cell_trim_pct=4.0,
            film_mode="positive",
        )
        assert len(cells) == 4
        matches = match_photos_to_sheet(cells, photo_paths)
        assert len(matches) == 4
        for expected_idx, m in enumerate(matches):
            assert m.photo_path is not None and f"orig{expected_idx}.png" in m.photo_path.name, (expected_idx, m)

        # 验证非破坏性排序写入与 list_roll_photos 读取 + 还原
        ordered_names = [m.photo_path.name for m in matches if m.photo_path is not None]
        save_album_frame_order(album, ordered_names)
        listed = list_roll_photos(album)
        assert [p.name for p in listed] == ordered_names
        assert clear_album_frame_order(album) is True
        listed_default = list_roll_photos(album)
        assert [p.name for p in listed_default] == sorted(p.name for p in photo_paths)


def test_darkroom_pro_exports_frame_edit_and_i18n():
    """验证桌面端全面升级：密度空间 Dmax/Pivot/RGB通道曝光与伽马、拉直裁剪、直方图、接触印样、EXIF白边卡、网格叠加、单帧编辑与双语。"""
    import numpy as np
    from contact_sheet_matcher import export_ordered_copies, render_contact_sheet_grid_overlay
    from export_sheets import export_contact_sheet_poster, export_exif_border_card
    from film_darkroom import (
        DarkroomParams,
        auto_estimate_channel_exposure,
        compute_rgb_histogram,
        develop_image,
        load_custom_presets,
        save_custom_preset,
    )
    from i18n import LANG_EN, LANG_ZH, tr

    # 1. 密度空间参数 + 拉直/裁剪 + 直方图 + 自动通道平衡 + 自定义预设
    arr = np.full((120, 160, 3), [210, 145, 90], dtype=np.uint8)
    arr[25:95, 30:130] = [65, 50, 42]
    im = Image.fromarray(arr, mode="RGB")

    p = DarkroomParams(
        film_mode="color_neg", dmax=2.2, contrast=12.0, pivot=0.45,
        exp_r=0.05, exp_g=0.0, exp_b=-0.04, gamma_r=1.05, gamma_g=1.0, gamma_b=0.95,
        rotate_deg=2.5, flip_h=True, crop_aspect="1:1",
    )
    out = develop_image(im, p)
    assert out.width == out.height and out.width > 50, out.size

    hist = compute_rgb_histogram(out, bins=32)
    assert len(hist["r"]) == 32 and len(hist["mean_rgb"]) == 3

    er, eg, eb = auto_estimate_channel_exposure(im, DarkroomParams(film_mode="color_neg"))
    assert -0.5 <= er <= 0.5 and -0.5 <= eg <= 0.5 and -0.5 <= eb <= 0.5

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        pf = tmp / "custom_presets.json"
        save_custom_preset(pf, "MyPortra", p)
        loaded = load_custom_presets(pf)
        assert "MyPortra" in loaded
        p2 = DarkroomParams.from_dict(loaded["MyPortra"])
        assert abs(p2.dmax - 2.2) < 1e-6 and p2.crop_aspect == "1:1"

        # 2. 可视化底片网格叠加 + 按帧号重命名导出
        p1 = tmp / "a.jpg"
        p2_im = tmp / "b.jpg"
        im.save(p1, "JPEG")
        out.save(p2_im, "JPEG")
        ov = render_contact_sheet_grid_overlay(p1, rows=3, cols=4, max_side=240)
        assert ov.width <= 240 and ov.height <= 240
        copied = export_ordered_copies([(1, p2_im), (3, p1)], tmp / "ordered")
        assert [c.name for c in copied] == ["01_b.jpg", "03_a.jpg"]

        # 3. 高清 35mm 接触印样（暗房/浅色 + 实时预览缩放 + 文件名开关 + 竖图横排/竖放切换）+ EXIF 白边分享卡
        from export_sheets import render_contact_sheet_image
        p_port = tmp / "portrait.jpg"
        Image.new("RGB", (120, 200), (190, 90, 50)).save(p_port, "JPEG")
        rec = {"filmName": "Portra 400", "camera": "Nikon F3", "syncId": "sync-edit-01"}
        cs_dark = export_contact_sheet_poster(rec, [p1, p_port], tmp / "cs_dark.jpg", theme="dark", cols=2, date_text="2026-12-23", show_filename=True, auto_rotate_portrait=True)
        cs_light = export_contact_sheet_poster(rec, [p1, p_port], tmp / "cs_light.jpg", theme="light", cols=2, show_filename=False, auto_rotate_portrait=False)
        pv_with_fn = render_contact_sheet_image(rec, [p1, p_port], theme="dark", cols=2, show_filename=True, scale=0.38, auto_rotate_portrait=True)
        pv_no_fn = render_contact_sheet_image(rec, [p1, p_port], theme="dark", cols=2, show_filename=False, scale=0.38, auto_rotate_portrait=True)
        pv_upright = render_contact_sheet_image(rec, [p1, p_port], theme="dark", cols=2, show_filename=True, scale=0.38, auto_rotate_portrait=False)
        assert pv_with_fn.size == pv_no_fn.size and pv_with_fn.width < 500
        assert pv_with_fn.tobytes() != pv_no_fn.tobytes(), "show_filename=False 应隐藏文件名并改变渲染结果"
        assert pv_with_fn.tobytes() != pv_upright.tobytes(), "auto_rotate_portrait=False 应保持竖图竖放并改变渲染结果"
        card = export_exif_border_card(p1, rec, 1, {"focal": "50mm", "aperture": "f/2", "shutter": "1/500s", "iso": "400"}, tmp / "card.jpg")
        assert cs_dark.exists() and cs_light.exists() and card.exists()

        # 4. 单帧笔记就地编辑（保留已有 GPS）
        store = DesktopStore(tmp / "edit_note.db")
        try:
            store.merge_v4_dict({
                "schemaVersion": 4, "inStock": [], "cameras": [], "frameExifLogs": [],
                "loadRecords": [{
                    "id": 501, "syncId": "sync-edit-01", "filmName": "Portra 400", "camera": "Nikon F3",
                    "loadedDateMillis": 1734700000000, "status": "FINISHED", "totalFrames": 36, "shotCount": 1,
                    "shootNote": "[12/20 · 第1张 · 35mm · GPS 35.689500,139.691700] 旧笔记",
                    "updatedAtMillis": 1734700000000,
                }],
            })
            updated = store.upsert_frame_note_line("sync-edit-01", 1, focal="50mm", aperture="f/2", shutter="1/500s", iso="400", note_text="新宿夜景")
            assert "50mm" in updated and "f/2" in updated and "GPS 35.689500,139.691700" in updated and "新宿夜景" in updated, updated
        finally:
            store.conn.close()

    # 5. 双语 i18n
    assert "不胶虑" in tr(LANG_ZH, "app_title", ver="V0.3.5")
    assert "Analog Film" in tr(LANG_EN, "app_title", ver="V0.3.5")

    # 6. 空帧跳过显式帧号映射（frame #2 为空帧时，frame #3 绝不前移、被跳过文件不补回末尾）
    from contact_sheet_matcher import load_album_frame_map, save_album_frame_order
    from sync_store import list_roll_frame_pairs, preview_roll_exif_mapping

    with tempfile.TemporaryDirectory() as td2:
        alb = Path(td2)
        for nm in ("a.jpg", "b.jpg", "c.jpg"):
            Image.new("RGB", (60, 40), (120, 120, 120)).save(alb / nm, "JPEG")
        save_album_frame_order(alb, ["a.jpg", "c.jpg"], frame_map={1: "a.jpg", 3: "c.jpg"})
        fmap = load_album_frame_map(alb)
        assert fmap is not None and set(fmap.keys()) == {1, 3} and fmap[3].name == "c.jpg", fmap
        pairs = list_roll_frame_pairs(alb)
        assert [(fno, p.name) for fno, p in pairs] == [(1, "a.jpg"), (3, "c.jpg")], pairs
        prev = preview_roll_exif_mapping(alb, [{"frame": 1}, {"frame": 3}])
        assert prev["mismatch"] is False and prev["sample"] == [(1, "a.jpg"), (3, "c.jpg")], prev


def test_cross_platform_interop_v4_suite():
    """全面验证双端互通 P0/P1/P2 修复：local-* 隔离、iconBase64 保真、recordSyncId 关联、GPS 双向回写、5 类墓碑、半卷换机身 EXIF、CRUD、多网卡排序与接触预览。"""
    import base64
    from lan_sync import list_lan_ipv4_candidates
    from sync_store import current_camera_name, resolve_camera_for_frame, write_roll_exif

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        store = DesktopStore(tmp / "interop.db")
        try:
            # 1. local-* 纯本地相册绝不导出到手机端 Sync v4
            pdir = tmp / "local_123"
            pdir.mkdir()
            Image.new("RGB", (120, 80), (140, 120, 100)).save(pdir / "IMG_0001.jpg", "JPEG")
            Image.new("RGB", (120, 80), (100, 140, 120)).save(pdir / "IMG_0002.jpg", "JPEG")
            Image.new("RGB", (120, 80), (120, 100, 140)).save(pdir / "IMG_0003.jpg", "JPEG")
            store.import_local_photo_folders(pdir)
            exported_0 = store.build_v4_json_dict()
            assert not any(str(r.get("syncId", "")).startswith("local-") for r in exported_0["loadRecords"]), "local-* 不应泄漏到 Sync v4"

            # 2. 自定义胶卷封面 iconBase64 往返保真
            fake_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
            store.merge_v4_dict({
                "formatVersion": 4,
                "app": "FilmStock",
                "films": [{
                    "id": 1, "syncId": "film-cov-1", "name": "Kodak Gold 200", "format": "135",
                    "storedDateMillis": 1765000000000, "expiryDateMillis": 1796000000000,
                    "location": "冰箱", "iconBase64": fake_b64, "addedAtMillis": 1765000000000,
                    "status": 0, "updatedAtMillis": 1765000000000,
                }],
                "cameras": [{
                    "id": 1, "syncId": "cam-f3", "name": "Nikon F3", "format": "135",
                    "createdAtMillis": 1765000000000, "updatedAtMillis": 1765000000000,
                }],
                "loadRecords": [{
                    "id": 99, "syncId": "rec-swap-1", "filmId": 1, "filmName": "Kodak Gold 200",
                    "expiryDateMillis": 1796000000000, "loadedDateMillis": 1765000000000,
                    "camera": "Nikon F3(2张) → Leica M6", "finished": True, "stage": 2,
                    "shotCount": 3, "totalFrames": 3, "createdAtMillis": 1765000000000,
                    "updatedAtMillis": 1765000000000, "albumRelPath": str(pdir),
                    "albumUpdatedAtMillis": 1765000000000,
                }],
                "labProfiles": [{
                    "id": "lab-1", "name": "极光冲扫", "scanner": "Frontier SP-3000", "priceText": "¥35",
                    "updatedAtMillis": 1765000000000,
                }],
                "frameExifLogs": [{
                    "recordId": 777, "recordSyncId": "rec-swap-1", "frame": 1,
                    "timestampMs": 1765000001000, "latitude": 31.2304, "longitude": 121.4737, "camera": "",
                }],
            })
            # 远端发回空封面不应抹除本地 iconBase64
            store.merge_v4_dict({
                "formatVersion": 4, "app": "FilmStock",
                "films": [{
                    "id": 1, "syncId": "film-cov-1", "name": "Kodak Gold 200", "format": "135",
                    "storedDateMillis": 1765000000000, "expiryDateMillis": 1796000000000,
                    "location": "冰箱", "iconBase64": None, "addedAtMillis": 1765000000000,
                    "status": 0, "updatedAtMillis": 1765000005000,
                }],
            })
            exp_1 = store.build_v4_json_dict(include_previews=True)
            assert exp_1["films"][0]["iconBase64"] == fake_b64, "自定义胶卷封面 iconBase64 应保真"
            assert exp_1["labProfiles"][0]["name"] == "极光冲扫"
            assert "rec-swap-1" in (exp_1.get("rollPreviews") or {}), "局域网同步应生成接触印样条预览"

            # 3. recordSyncId 对齐：尽管远端传来 recordId=777 而本地 remoteId=99，仍精准命中
            rec = [r for r in store.get_load_records() if r["syncId"] == "rec-swap-1"][0]
            exif_rows = store.get_frame_exif_for_record(rec)
            assert len(exif_rows) == 1 and abs(exif_rows[0]["latitude"] - 31.2304) < 1e-4

            # 4. 桌面设置/清除 GPS 双向回写 shootNote 并写墓碑
            store.set_frame_gps(99, 2, 35.6895, 139.6917, record_sync_id="rec-swap-1")
            rec2 = [r for r in store.get_load_records() if r["syncId"] == "rec-swap-1"][0]
            assert "GPS 35.689500,139.691700" in (rec2.get("shootNote") or "")
            store.clear_frame_gps(99, 2, record_sync_id="rec-swap-1")
            rec3 = [r for r in store.get_load_records() if r["syncId"] == "rec-swap-1"][0]
            assert "35.689500" not in (rec3.get("shootNote") or "")
            exp_2 = store.build_v4_json_dict()
            assert "rec-swap-1#2" in exp_2["tombstones"]["exifFrames"]

            # 5. 胶卷/相机/冲扫店 CRUD 与墓碑
            store.add_film_batch("Ilford HP5", "135", 2, location="冰箱")
            assert len([f for f in store.get_films(True) if f["name"] == "Ilford HP5"]) == 2
            store.adjust_film_group_count("Ilford HP5", "135", "冰箱", -1)
            assert len([f for f in store.get_films(True) if f["name"] == "Ilford HP5"]) == 1
            store.delete_camera("cam-f3")
            store.delete_lab_profile("lab-1")
            exp_3 = store.build_v4_json_dict()
            assert "cam-f3" in exp_3["tombstones"]["cameras"]
            assert "lab-1" in exp_3["tombstones"]["labs"]

            # 6. 半卷换机身按帧写入不同 EXIF Model
            assert current_camera_name("Nikon F3(2张) → Leica M6") == "Leica M6"
            assert resolve_camera_for_frame("Nikon F3(2张) → Leica M6", 1) == "Nikon F3"
            assert resolve_camera_for_frame("Nikon F3(2张) → Leica M6", 2) == "Nikon F3"
            assert resolve_camera_for_frame("Nikon F3(2张) → Leica M6", 3) == "Leica M6"
            w_cnt, _g_cnt, _sk, _fl = write_roll_exif(pdir, rec3, [], allow_mismatch=True)
            assert w_cnt == 3
            import piexif
            m1 = piexif.load(str(pdir / "IMG_0001.jpg"))["0th"][piexif.ImageIFD.Model].decode("utf-8")
            m3 = piexif.load(str(pdir / "IMG_0003.jpg"))["0th"][piexif.ImageIFD.Model].decode("utf-8")
            assert m1 == "Nikon F3" and m3 == "Leica M6", (m1, m3)

            # 7. 多网卡候选排序
            cands = list_lan_ipv4_candidates()
            assert len(cands) >= 1 and all(len(item) == 2 for item in cands)
        finally:
            store.conn.close()


if __name__ == "__main__":
    test_desktop_skins()
    test_local_folder_import_and_phone_bind()
    test_gps_workbench_and_gpx_import()
    test_sync_v4_and_gps_exif()
    test_lan_sync_server_concurrency_and_pin_lockout()
    test_review_v017_contracts()
    test_film_darkroom_engine()
    test_note_embedded_gps_and_contact_sheet_matcher()
    test_darkroom_pro_exports_frame_edit_and_i18n()
    test_ui_zoom_pan_and_zero_flash()
    test_cross_platform_interop_v4_suite()
    print("RollEaseDesktop tests: ALL 11 SUITES (CLASSIC LOCAL-FIRST, PHONE BIND, GPS/GPX, ATOMIC EXIF, LAN SYNC, CONTRACTS, FILM DARKROOM, NOTE-GPS & CONTACT SHEET ALIGN, PRO DARKROOM/EXPORTS/I18N, ZERO-FLASH PS ZOOM UI, CROSS-PLATFORM INTEROP V4) PASSED")
