# -*- coding: utf-8 -*-
"""
RollEase Desktop — 轻量中英文双语国际化模块（zh_CN / en_US，默认跟随系统语言）。
"""
from __future__ import annotations

import locale

LANG_ZH = "zh_CN"
LANG_EN = "en_US"

STRINGS: dict[str, dict[str, str]] = {
    LANG_ZH: {
        "app_title": "RollEase Desktop {ver} · 不胶虑胶片相册",
        "menu_file": "文件(F)",
        "menu_view": "视图(V)",
        "menu_tools": "工具(T)",
        "menu_lang": "语言(L)",
        "btn_import_folder": "导入照片文件夹",
        "btn_import_json": "导入手机备份",
        "tab_albums": "相册",
        "tab_darkroom": "冲扫暗房",
        "tab_gps": "GPS 地图",
        "tab_stock": "胶卷库存",
        "tab_cameras": "我的相机",
        "tab_sync": "局域网同步",
        "link_edit_roll": "编辑卷信息",
        "link_batch_gps": "批量设GPS",
        "link_import_gpx": "导入GPX",
        "link_align_sheet": "底片页对齐",
        "link_contact_sheet": "导出接触印样",
        "link_export_starred": "导出精选",
        "link_open_dir": "打开目录",
        "lang_switch_btn": "🌐 中/EN",
    },
    LANG_EN: {
        "app_title": "RollEase Desktop {ver} · Analog Film Album",
        "menu_file": "File",
        "menu_view": "View",
        "menu_tools": "Tools",
        "menu_lang": "Language",
        "btn_import_folder": "Import Folder",
        "btn_import_json": "Import Backup",
        "tab_albums": "Albums",
        "tab_darkroom": "Darkroom",
        "tab_gps": "GPS Map",
        "tab_stock": "Film Stock",
        "tab_cameras": "Cameras",
        "tab_sync": "LAN Sync",
        "link_edit_roll": "Edit Roll",
        "link_batch_gps": "Batch GPS",
        "link_import_gpx": "Import GPX",
        "link_align_sheet": "Align Sheet",
        "link_contact_sheet": "Contact Sheet",
        "link_export_starred": "Export Picks",
        "link_open_dir": "Open Folder",
        "lang_switch_btn": "🌐 EN/中",
    },
}


def detect_default_language() -> str:
    try:
        loc = (locale.getdefaultlocale()[0] or "").lower()
        if loc.startswith("zh"):
            return LANG_ZH
    except Exception:
        pass
    return LANG_EN


def tr(lang: str, key: str, default: str = "", **kwargs) -> str:
    table = STRINGS.get(lang, STRINGS[LANG_ZH])
    val = table.get(key) or STRINGS[LANG_ZH].get(key) or default or key
    return val.format(**kwargs) if kwargs else val
