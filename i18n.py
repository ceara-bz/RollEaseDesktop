# -*- coding: utf-8 -*-
"""
RollEase Desktop — 全界面中英文双语国际化模块（zh_CN / en_US，默认跟随系统语言）。
支持：
  1. 键查表 tr(lang, key, **kwargs)（向后兼容全部单元测试）；
  2. 精准短语 + 动态模板正则翻译 tx(text, lang=None)（覆盖全桌面端菜单、工具栏、侧栏、相册、暗房、GPS、弹窗与提示）；
  3. 轻量 Tk 控件/菜单/画布/消息框自动翻译钩子 install_tk_i18n_hooks()，确保切到 English 后零残留中文 UI。
"""
from __future__ import annotations

import locale
import re

LANG_ZH = "zh_CN"
LANG_EN = "en_US"

_ACTIVE_LANG: str = LANG_ZH
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def set_active_lang(lang: str) -> None:
    global _ACTIVE_LANG
    _ACTIVE_LANG = LANG_EN if lang == LANG_EN else LANG_ZH


def get_active_lang() -> str:
    return _ACTIVE_LANG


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


# 精准短语对照表（按专业摄影 / Lightroom / Photoshop 习惯翻译）
EXACT_ZH_EN: dict[str, str] = {
    # 顶栏菜单
    "文件": "File",
    "编辑": "Edit",
    "视图": "View",
    "工具": "Tools",
    "帮助": "Help",
    "导入本地照片文件夹...": "Import Photo Folder...",
    "关联当前卷本地文件夹...": "Link Local Folder to Current Roll...",
    "编辑当前卷信息...": "Edit Current Roll Info...",
    "在资源管理器中打开当前卷目录": "Open Current Roll Folder in Explorer",
    "导入手机拍摄信息 (JSON)...": "Import Phone Backup (JSON)...",
    "导出 Sync v4 JSON...": "Export Sync v4 JSON...",
    "退出": "Exit",
    "全选当前卷照片 (Ctrl+A)": "Select All Photos in Roll (Ctrl+A)",
    "仅选中当前帧": "Select Current Frame Only",
    "星标 / 取消星标 (S)": "Toggle Star (S)",
    "顺时针旋转 90° (R)": "Rotate 90° CW (R)",
    "逆时针旋转 90°": "Rotate 90° CCW",
    "编辑当前帧拍摄参数/笔记...": "Edit Current Frame Notes / EXIF...",
    "编辑本帧 GPS...": "Edit Frame GPS...",
    "在地图中查看 GPS": "View GPS on Map",
    "大图平铺（默认）": "Photo Grid (Default)",
    "分栏预览": "Split Preview",
    "单图看图": "Single Photo",
    "切换黑底 / 白底看图 (F11)": "Toggle Black / White Backdrop (F11)",
    "展开 / 折叠看图参数栏": "Toggle Inspector Panel",
    "界面字号大小": "UI Scale & Font Size",
    "小 · 紧凑 (1080p)": "Small · Compact (1080p)",
    "中 · 舒适 (2K)": "Medium · Comfortable (2K)",
    "大 · 清晰 (4K 推荐)": "Large · Crisp (4K Recommended)",
    "胶卷相册库": "Film Albums",
    "翻拍冲扫暗房": "Negative Darkroom",
    "GPS 坐标台": "GPS Workbench",
    "胶卷库存": "Film Stock",
    "我的相机库": "My Cameras",
    "局域网扫码同步": "LAN QR Sync",
    "适应窗口 (Ctrl+0)": "Fit to Window (Ctrl+0)",
    "100% 原始像素 (Ctrl+1)": "100% Actual Pixels (Ctrl+1)",
    "手动写入当前卷 EXIF + GPS": "Write EXIF + GPS to Current Roll",
    "批量设置整卷 / 区间 GPS...": "Batch Set Roll / Range GPS...",
    "导入 GPX 轨迹...": "Import GPX Track...",
    "导入手机 CSV...": "Import Phone CSV...",
    "导出 Lightroom GPX...": "Export Lightroom GPX...",
    "导出整卷 35mm 接触印样...": "Export 35mm Contact Sheet...",
    "导出精选 / EXIF 参数白边卡...": "Export Picks / EXIF Border Cards...",
    "快捷键速查...": "Keyboard Shortcuts...",
    "快捷键速查": "Keyboard Shortcuts",
    "语言 / Language": "Language / 语言",
    "简体中文 (zh-CN)": "简体中文 (zh-CN)",
    "English (en-US)": "English (en-US)",

    # 顶栏工具条与筛选菜单
    "导入 ▾": "Import ▾",
    "大图平铺": "Grid",
    "筛选 ▾": "Filter ▾",
    "局域网扫码同步（手机绑定）": "LAN QR Sync (Phone Pairing)",
    "仅看星标照片": "Starred Photos Only",
    "仅看含 GPS 坐标": "With GPS Coordinates Only",
    "仅看含拍摄笔记": "With Shooting Notes Only",
    "仅看已关联目录": "Linked Folders Only",
    "清除全部筛选": "Clear All Filters",
    "星标": "Starred",
    "已关联": "Linked",

    # 左侧目录树
    "快捷访问": "Quick Access",
    "最近更新": "Recent",
    "星标精选": "Starred Picks",
    "暗房工具与同步": "Darkroom & Sync",
    "未归档年份": "Unsorted",

    # 底部托盘与操作栏
    "照片托盘\n单击缩略图预览": "Photo Tray\nClick a photo to inspect",
    "写入 EXIF+GPS": "Write EXIF+GPS",
    "设 GPS": "Set GPS",
    "设GPS": "Set GPS",
    "导入 GPX": "Import GPX",
    "导入GPX": "Import GPX",
    "导出GPX": "Export GPX",
    "无 GPS": "No GPS",
    "预览匹配 · 未写EXIF": "Preview Only · EXIF Unchanged",

    # 相册墙抬头、徽标与链接
    "✓ 含拍摄记录": "✓ Synced Notes",
    "📁 纯本地相册": "📁 Local Album",
    "关联拍摄记录": "Link Shooting Notes",
    "无拍摄记录 · 直接归档": "Archive as Local Album",
    "关联拍摄记录 → 归入相册": "Link Notes → Move to Albums",
    "匹配本地相册 → 归入胶卷相册": "Match Local Folder → Albums",
    "编辑卷信息": "Edit Roll",
    "批量设GPS": "Batch GPS",
    "底片页对齐": "Align Sheet",
    "导出印样": "Contact Sheet",
    "白边卡/精选": "EXIF Cards",
    "编辑帧笔记": "Frame Note",
    "打开目录": "Open Folder",
    "待匹配相机": "Unassigned Camera",
    "导入本地照片文件夹": "Import Photo Folder",
    "局域网扫码导入手机信息": "LAN QR Sync from Phone",
    "本卷暂无星标照片（选中照片按 S 或右键标星）。": "No starred photos in this roll yet (press S or right-click to star).",

    # 右键菜单
    "在资源管理器中打开文件夹": "Open Folder in Explorer",
    "关联拍摄记录 -> 归入胶卷相册": "Link Shooting Notes -> Film Albums",
    "无拍摄记录 · 直接归档到相册": "Archive Directly as Local Album",
    "匹配本地相册 -> 归入胶卷相册": "Match Local Folder -> Film Albums",
    "手动写入 EXIF + GPS": "Write EXIF + GPS Now",
    "解除相册与拍摄记录绑定": "Unlink Album & Shooting Notes",
    "关联拍摄记录...": "Link Shooting Notes...",
    "移回未同步相册": "Move Back to Unsynced Albums",
    "编辑卷信息...": "Edit Roll Info...",
    "从相册库移除（不删硬盘原图）": "Remove from Library (Keep Files)",
    "从相册库移除": "Remove from Library",
    "解除绑定": "Unlink Roll",
    "取消星标 (S)": "Remove Star (S)",
    "标星精选 (S)": "Star Photo (S)",
    "左转 90°（仅预览）": "Rotate 90° CCW (Preview)",
    "右转 90°（仅预览 · R）": "Rotate 90° CW (Preview · R)",
    "在地图中查看": "View on Map",
    "在资源管理器中定位此照片": "Reveal Photo in Explorer",

    # 单图看图 & 分栏预览
    "← 返回": "← Back",
    "适应": "Fit",
    "单图": "Single",
    "地图": "Map",
    "参数": "Inspector",
    "黑底(F11)": "Black(F11)",
    "白底(F11)": "White(F11)",
    "拍摄参数与 EXIF 预览": "Shooting Specs & EXIF",
    "胶卷": "Film",
    "相机": "Camera",
    "镜头": "Lens",
    "光圈": "Aperture",
    "快门": "Shutter",
    "光圈/快门": "Exposure",
    "分辨率": "Resolution",
    "笔记": "Notes",
    "暂无坐标": "No GPS",
    "暂无 GPS 坐标": "No GPS Coordinates",
    "编辑本帧 GPS": "Edit Frame GPS",
    "无法加载预览图": "Cannot load preview",
    "无法加载照片": "Cannot load photo",
    "无法预览": "Preview unavailable",
    "PS 快捷键：Alt/Ctrl+滚轮缩放 · Ctrl+0 适应 · Ctrl+1 100%": "Zoom: Ctrl/Alt+Wheel · Ctrl+0 Fit · Ctrl+1 100%",

    # 暗房冲扫工作台
    "打开单张底片": "Open Negative",
    "暗房 · 请打开一张翻拍底片或在左侧选择胶卷": "Darkroom · Open a negative scan or select a roll on the left",
    "点击左上角「打开单张底片」或在左侧选择胶卷": "Click 'Open Negative' above or select a film roll on the left",
    "直方图": "Histogram",
    "彩色负片": "Color Neg",
    "彩色反转片": "Color Slide",
    "黑白负片": "B&W Neg",
    "黑白反转片": "B&W Slide",
    "暂无在库胶卷": "No film rolls in stock",
    "+ 新增胶卷": "+ Add Film",
    "+ 添加相机": "+ Add Camera",
    "测试连接": "Test Connection",
    "广播网卡：": "NIC IP:",
    "保存入库": "Add to Stock",
    "保存相机": "Save Camera",
    "当前阶段": "Stage",
    "在拍": "Shooting",
    "冲扫中": "In Lab",
    "已成片": "Finished",
    "冲洗工艺": "Process",
    "冲扫费用": "Lab Cost",
    "迫冲/减冲": "Push/Pull",
    "数量(卷)": "Qty (rolls)",
    "有效期 (YYYY-MM-DD)": "Expiry (YYYY-MM-DD)",
    "品牌 LOGO（可留空自动识别）": "Brand Logo (optional)",
    "正在测试 WebDAV 连接…": "Testing WebDAV connection…",
    "正在后台与 WebDAV 双向合并…": "Syncing with WebDAV in background…",
    "正片/常规": "Positive",
    "色调": "Tone",
    "吸管": "Picker",
    "自动": "Auto",
    "吸取片基": "Pick Base",
    "⌖ 吸取片基": "⌖ Pick Base",
    "⌖ 白平衡": "⌖ WB Picker",
    "彩负 · 自然还原": "Color Neg · Natural",
    "彩负 · 温暖日光": "Color Neg · Warm Daylight",
    "彩负 · 冷调通透": "Color Neg · Cool Clear",
    "彩负 · 电影高反差": "Color Neg · Cinema Contrast",
    "黑白负片 · 银盐质感": "B&W Neg · Silver Gelatin",
    "正片 / 反转片微调": "Positive / Slide Tune",
    "▣ 手动重框": "▣ Frame ROI",
    "保留白齿孔": "Keep Sprockets",
    "白色色阶": "White Point",
    "对比度": "Contrast",
    "中灰平衡": "Midtone",
    "白平衡与原色": "White Balance & Primaries",
    "白平衡": "WB Picker",
    "红原色": "Red Primary",
    "绿原色": "Green Primary",
    "蓝原色": "Blue Primary",
    "通道校准": "Channel Gamma",
    "复位": "Reset",
    "红通道伽马": "Red Gamma",
    "绿通道伽马": "Green Gamma",
    "蓝通道伽马": "Blue Gamma",
    "基础调整与变换": "Basic & Transform",
    "曝光度": "Exposure",
    "高光": "Highlights",
    "阴影": "Shadows",
    "色温": "Temperature",
    "饱和度": "Saturation",
    "旋转角度": "Straighten",
    "裁剪黑边": "Edge Trim",
    "自动色阶（严重偏色老片再开）": "Auto Levels (for faded scans)",
    "预设": "Presets",
    "拷贝设置": "Copy",
    "粘贴设置": "Paste",
    "＋存预设": "+ Save Preset",
    "＋ 新建预设...": "+ New Preset...",
    "保存为预设": "Save Preset",
    "输入预设名称（例如：Portra400 日光暖调）：": "Enter preset name (e.g. Portra 400 Warm Daylight):",
    "◧ 前后对比": "◧ Split View",
    "查看原图": "Original",
    "导出当前正片": "Export Positive",
    "整卷批量冲洗": "Batch Develop Roll",
    "取消导出": "Cancel Export",
    "正在取消，等待当前帧安全结束...": "Cancelling after current frame...",
    "已耗时 0s": "Elapsed 0s",
    "✓ 完成裁切": "✓ Apply Crop",
    "自由": "Free",
    "不锁定比例": "Freeform",
    "3:2 横": "3:2 Landscape",
    "4:3 横": "4:3 Landscape",
    "1:1 方形": "1:1 Square",
    "2:3 竖": "2:3 Portrait",
    "3:4 竖": "3:4 Portrait",
    "重置裁切（恢复全图）": "Reset Crop (Full Frame)",
    "拖四角改大小 / 框内拖动位置 / 框外拉新框；点「完成裁切」应用": "Drag corners to resize / drag inside to move / drag outside for new crop; click 'Apply Crop'",
    "十字吸管已激活：点击底片原图中的片基/暗场区域": "Base picker active: click the film base / border area on the negative",
    "吸管已激活：点击底片原图中的片基/暗场区域": "Base eyedropper active: click the film base / border area on the negative",
    "白平衡吸管已激活：点击画面中的中性灰/白墙区域": "WB picker active: click a neutral gray / white area in the image",
    "手动重框已激活：在左侧画布拖拽框选中间照片": "Frame ROI active: drag over the inner image area on the canvas",
    "已恢复自动画幅与片基估算": "Restored automatic frame & film-base estimation",
    "已手动更新画幅统计区": "Updated frame analysis area",
    "已自动识别曝光画幅（无需手动框选）": "Auto-detected inner frame area",
    "已拷贝当前暗房设置（切图后可点「粘贴设置」）": "Copied darkroom settings (click 'Paste' on another frame)",
    "暂无已拷贝设置，请先点「拷贝设置」": "No copied settings yet — click 'Copy' first",
    "请先选择一张底片或照片。": "Please select a negative or photo first.",
    "当前卷尚未关联本地底片文件夹。": "This roll has no linked local scan folder.",
    "导出失败": "Export Failed",
    "已取消导出": "Export Cancelled",
    "未生成输出文件。": "No output files were generated.",
    "整卷冲洗完成": "Batch Development Complete",
    "图像与相机 RAW": "Images & Camera RAW",
    "相机 RAW 文件": "Camera RAW Files",

    # GPS 坐标台
    "暂无胶卷记录。": "No film rolls yet.",
    "帧号": "Frame",
    "对应成片": "Photo File",
    "纬度": "Latitude",
    "经度": "Longitude",
    "时间": "Time",
    "备注": "Notes",
    "（未关联）": "(Unlinked)",
    "轨迹地图": "Track Map",
    "高德": "Gaode",
    "卫星": "Satellite",
    "本地世界": "Offline Map",
    "轨迹地图（本地世界底图 · 0ms 离线交互）": "Track Map (Offline World Map · 0ms)",
    "将此坐标设为当前选中帧 GPS": "Set as Current Frame GPS",
    "重置地图视野": "Reset Map View",

    # 库存、相机、局域网同步、启动提醒、关于
    "画幅": "Format",
    "存放位置": "Storage",
    "有效期至": "Expiry",
    "单价": "Price",
    "局域网扫码同步 · 已自动启动": "LAN QR Sync · Ready",
    "手机扫码同步最新记录": "Scan QR Code on Phone to Sync",
    "进入同步详情页": "Open Sync Details",
    "进入相册（稍后同步）": "Enter Albums (Sync Later)",
    "尚未同步": "Never synced",
    "局域网服务未启动": "LAN Sync Stopped",
    "二维码生成失败": "QR Generation Failed",
    "不胶虑采用纯离线本地存储，不会自动云同步。\n打开手机「不胶虑 → 设置 → 局域网扫码同步」直接扫左侧二维码即可自动合并。":
        "RollEase stores all data locally offline with no cloud account.\nOpen RollEase on Android → Settings → LAN QR Sync and scan the QR code to merge.",
    "局域网 Wi-Fi 扫码自动同步（免注册、不经云端）": "Local Wi-Fi QR Sync (Offline · No Account)",
    "开启后，用手机「不胶虑 → 设置 → 局域网扫码同步」或系统相机一扫下方二维码，即可自动双向合并胶卷库存、相机、装拍记录与逐张 GPS。":
        "Start the local server, then scan the QR code with RollEase Android (Settings → LAN QR Sync) to merge inventory, cameras, rolls, and per-photo GPS.",
    "停止局域网服务": "Stop LAN Server",
    "启动局域网扫码同步": "Start LAN QR Sync",
    "复制地址": "Copy URL",
    "手机一扫自动双向同步": "Scan with Phone for 2-Way Sync",
    "等待手机扫码连接...": "Waiting for phone scan...",
    "警告：当前仅绑定到本机环回地址 127.0.0.1，手机无法扫码连接，请检查 Wi-Fi 网络或 Windows 防火墙。":
        "Warning: Bound to loopback 127.0.0.1 only; phone cannot connect. Check Wi-Fi or Windows Firewall.",
    "个人 WebDAV 云盘（坚果云 / NAS）与本地成片总根目录": "WebDAV Sync (NAS / Cloud) & Local Photo Library Root",
    "WebDAV 服务器地址": "WebDAV Server URL",
    "WebDAV 账号 / 邮箱": "WebDAV Username / Email",
    "WebDAV 应用密码": "WebDAV App Password",
    "同步文件名": "Remote Backup Path",
    "本地成片总根目录（换机便携）": "Local Photo Library Root (Portable)",
    "选择目录": "Browse...",
    "保存配置": "Save Settings",
    "WebDAV 双向合并": "WebDAV 2-Way Sync",
    "导出本地 JSON": "Export Local JSON",
    "已保存": "Saved",
    "WebDAV（密码已使用本机 DPAPI 加密）与成片总目录配置已保存。": "WebDAV (password encrypted via Windows DPAPI) and library root saved.",
    "不胶虑 · 桌面端": "RollEase · Desktop",
    "纯本地免账号胶片整理与 EXIF/GPS 归档工作台": "Offline Analog Film Organizer & EXIF/GPS Archival Workbench",
    "检查更新": "Check Updates",
    "关闭": "Close",
    "正在检查 GitHub 最新版本…": "Checking latest GitHub release...",
    "检查更新失败（网络或 GitHub API 受限，可点上方 GitHub 地址查看）": "Update check failed (network or GitHub API limit; click the GitHub link above).",
    "反馈与问题：github.com/ceara-bz/RollEaseDesktop/issues": "Feedback & Issues: github.com/ceara-bz/RollEaseDesktop/issues",

    # 各类弹窗
    "胶卷型号": "Film Stock",
    "拍摄相机": "Camera",
    "冲扫店": "Film Lab",
    "整卷备注": "Roll Notes",
    "保存卷信息": "Save Roll Info",
    "取消": "Cancel",
    "文件夹名": "Folder Name",
    "张数": "Photos",
    "本地路径": "Local Path",
    "装卷日期": "Loaded Date",
    "确认归入胶卷相册": "Confirm & Move to Albums",
    "直接浏览其他文件夹...": "Browse Other Folder...",
    "确认绑定到此文件夹": "Bind to This Folder",
    "去扫码同步新记录": "Go to LAN QR Sync",
    "保存 GPS": "Save GPS",
    "清除本帧 GPS": "Clear Frame GPS",
    "为整卷或指定帧区间批量写入 GPS 坐标": "Batch Set GPS Coordinates for Roll or Frame Range",
    "起始帧 #": "Start Frame #",
    "结束帧 #": "End Frame #",
    "GPS 坐标（纬度, 经度 或粘贴地图链接）：": "GPS Coordinates (lat, lon or paste map link):",
    "示例：35.6762, 139.6503  或  https://maps.google.com/@35.6762,139.6503,16z":
        "Example: 35.6762, 139.6503  or  https://maps.google.com/@35.6762,139.6503,16z",
    "批量应用 GPS": "Apply Batch GPS",
    "风格主题：": "Theme:",
    "暗房黑底（贴边齿孔）": "Darkroom Black (35mm Sprockets)",
    "浅色档案白底": "Archival White",
    "暗房黑底": "Darkroom Black",
    "每行张数：": "Columns:",
    "显示文件名（取消勾选后仅保留 01A 齿孔帧号）": "Show Filenames (uncheck for 01A frame numbers only)",
    "显示文件名": "Show Filenames",
    "仅帧号": "Frame # Only",
    "竖图摆放：": "Portraits:",
    "竖图自动横排（贴合 35mm 底片铺满）": "Auto-Rotate Horizontally (35mm Strip Fill)",
    "竖图保持竖放": "Keep Upright",
    "竖图横排": "Strip Fill",
    "竖图竖放": "Upright",
    "负片自动去色罩（翻拍底片直接出正片印样）": "Auto-Invert Negatives (Positive Contact Sheet)",
    "正在渲染接触印样实时预览…": "Rendering live contact sheet preview...",
    "导出高清接触印样": "Export HD Contact Sheet",
    "保存高清接触印样大图": "Save HD Contact Sheet",
    "镜头焦段 (如 50mm)": "Focal Length (e.g. 50mm)",
    "光圈 (如 f/2)": "Aperture (e.g. f/2)",
    "快门 (如 1/500s)": "Shutter (e.g. 1/500s)",
    "ISO (如 400)": "ISO (e.g. 400)",
    "文字笔记": "Frame Note",
    "保存单帧笔记（同步回手机）": "Save Frame Note (Syncs to Phone)",

    # 底片页对齐弹窗
    "未选择整页底片照（支持透光翻拍的 6×6 底片保护页照片或接触印样）":
        "No contact sheet selected (supports backlit 6×6 negative sleeves or contact sheets)",
    "选择整页底片照": "Select Contact Sheet",
    "选择整页底片照 / 接触印样": "Select Negative Sheet / Contact Sheet",
    "行:": "Rows:",
    "列:": "Cols:",
    "留白%:": "Margin %:",
    "类型:": "Type:",
    "行序:": "Row Order:",
    "列序:": "Col Order:",
    "彩负反相": "Color Neg",
    "正片/印样": "Positive",
    "从上到下": "Top → Bottom",
    "从下到上": "Bottom → Top",
    "从左到右": "Left → Right",
    "从右到左": "Right → Left",
    "可视化切分网格预览": "Grid Slice Preview",
    "选择底片照后\n在此实时预览\n绿框切分区域": "Select a negative sheet\nto preview green\ngrid slices here",
    "开始智能对齐": "Run Auto Align",
    "还原默认顺序": "Reset Order",
    "导出重命名副本": "Export Renamed Copies",
    "应用排序到相册": "Apply Order to Album",
    "正在切分底片页并反相识别，请稍候...": "Slicing negative sheet and matching frames...",
    "尚未运行对齐": "Alignment not run yet",
    "该底片格无对应照片": "No photo matched for this slot",
    "（空位/未匹配）": "(Empty / Unmatched)",
    "空帧跳过": "Skip Empty",
    "取消选中": "Deselect",
    "与选中互换": "Swap Here",
    "交换": "Swap",
    "已取消交换选择。": "Swap selection cancelled.",

    # 常见提示框标题与消息
    "提示": "Notice",
    "导出成功": "Export Successful",
    "导出完成": "Export Complete",
    "导入成功": "Import Successful",
    "导入失败": "Import Failed",
    "匹配成功": "Matched Successfully",
    "已复制": "Copied",
    "已还原": "Restored",
    "无法导入": "Cannot Import",
    "无法编辑": "Cannot Edit",
    "无法设置": "Cannot Set",
    "输入无效": "Invalid Input",
    "坐标格式错误": "Invalid Coordinates",
    "配置不完整": "Incomplete Settings",
    "暂无 GPS": "No GPS",
    "暂无结果": "No Results",
    "未找到照片": "No Photos Found",
    "对齐失败": "Alignment Failed",
    "合并导入成功": "Merge Import Successful",
    "WebDAV 双向合并成功": "WebDAV Sync Successful",
    "WebDAV 同步失败": "WebDAV Sync Failed",
    "GPX 导入失败": "GPX Import Failed",
    "批量写入完成": "Batch GPS Saved",
    "EXIF / GPS 写入完成": "EXIF / GPS Written",
    "写入前预览 · 确认批量写入 EXIF + GPS？": "Preview · Write EXIF + GPS to JPGs?",
    "帧数不匹配 · 已中止写入": "Frame Count Mismatch · Aborted",
    "导出 EXIF 参数白边卡": "Export EXIF Border Cards",
    "本地照片文件夹导入成功": "Photo Folder Imported",
    "尚未导入手机拍摄记录": "No Phone Shooting Records Yet",
    "请先选择底片照": "Select Negative Sheet First",
    "已应用底片顺序": "Frame Order Applied",
    "当前卷尚未关联本地冲扫成片目录。": "No local photo folder is linked to this roll yet.",
    "当前卷尚未关联本地成片文件夹。": "No local photo folder is linked to this roll yet.",
    "请先为这一卷关联本地冲扫成片文件夹。": "Please link a local photo folder to this roll first.",
    "当前目录下未找到可写入 EXIF 的 JPG 文件。": "No JPG files found in this folder for EXIF writing.",
    "请先单击选中一张照片。": "Please click to select a photo first.",
    "请先选中一个未同步相册。": "Please select an unsynced album first.",
    "请先选中一条手机拍摄记录。": "Please select a phone shooting record first.",
    "请先填写 WebDAV 地址、账号与应用密码。": "Please enter WebDAV URL, username, and app password.",
    "请先点击「选择整页底片照」导入翻拍的整页底片图。": "Click 'Select Contact Sheet' first to load a negative sheet image.",
    "请先运行「开始智能对齐」。": "Please click 'Run Auto Align' first.",
    "已清除自定义底片对齐排序，恢复按文件名自然排序。": "Custom frame order cleared; restored natural filename sorting.",
    "当前未启用自定义排序。": "No custom frame order is active.",
    "本卷暂无帧级 GPS 坐标，请先扫码同步、导入 GPX 或手动设置 GPS。":
        "No frame GPS coordinates in this roll yet. Sync from phone, import GPX, or set GPS manually.",
    "该卷缺少有效的记录编号，无法绑定帧级 EXIF。": "This roll lacks a valid record ID for frame EXIF.",
    "该卷缺少有效的记录编号，无法绑定 GPX 轨迹。": "This roll lacks a valid record ID for GPX import.",
    "该卷缺少有效的记录编号，无法保存单帧 GPS。": "This roll lacks a valid record ID for saving frame GPS.",
    "该卷缺少有效的记录编号，无法批量写入 GPS。": "This roll lacks a valid record ID for batch GPS.",
    "已归入「胶卷相册」并按文件名顺序自动匹配逐帧快门/镜头/笔记/GPS（原图 EXIF 未改动，需手动点击写入）。":
        "Moved to Film Albums and matched frame notes/GPS by filename order (original JPG EXIF untouched until you click Write EXIF+GPS).",
    "已将手机拍摄信息（相机、胶卷、笔记与帧级 GPS）绑定到该本地照片文件夹！":
        "Linked phone shooting notes (camera, film, frame notes & GPS) to this local folder!",
    "当前还没有来自手机「不胶虑」的拍摄记录。\n\n是否先打开「局域网扫码同步」把手机上的胶卷、相机、笔记与 GPS 同步过来？":
        "No phone shooting records found yet.\n\nOpen 'LAN QR Sync' to sync your rolls, cameras, notes, and GPS from RollEase Android?",
    "像 Classic 一样，先导入电脑里存放冲洗好胶片照片的文件夹吧！\n\n支持选择单卷照片目录，或直接选择整个「胶片成片总目录」（自动识别所有子卷）。\n导入后，随时可通过「扫码同步」或「导入手机拍摄信息」把相机、胶卷型号、笔记与 GPS 匹配写入 EXIF。":
        "Start by importing a local folder of developed film scans!\n\nYou can select a single roll folder or an entire library root (auto-detects all sub-rolls).\nThen use LAN QR Sync anytime to match camera, film stock, notes, and GPS to EXIF.",
    "这一卷还没有关联本地冲扫成片文件夹\n\n点击上方「匹配本地相册 → 归入胶卷相册」即可按文件名顺序自动匹配逐帧快门、镜头、笔记与 GPS。":
        "No local scan folder linked to this roll yet.\n\nClick 'Match Local Folder → Albums' above to match frame notes and GPS by filename order.",
    "图片文件": "Image Files",
    "所有文件": "All Files",
    "JPEG 图像": "JPEG Image",
    "CSV 文件": "CSV Files",
    "GPX 轨迹文件": "GPX Track Files",
    "JSON 文件": "JSON Files",
    "选择本地成片总根目录": "Select Local Photo Library Root",
    "选择手机端导出的 Sync v4 JSON 备份": "Select RollEase Sync v4 JSON Backup",
    "导出 Sync v4 JSON 备份": "Export Sync v4 JSON Backup",
    "选择手机端导出的 ExifTool CSV 文件": "Select ExifTool CSV File",
    "导出 Lightroom GPX 轨迹": "Export Lightroom GPX Track",
    "选择 GPX 轨迹/航点文件": "Select GPX Track File",
    "选择存放冲洗好胶片照片的文件夹（支持单卷或整个成片总目录）": "Select Developed Film Folder (Single Roll or Library Root)",
    "选择翻拍底片或照片（支持 JPG/PNG/TIFF/WEBP 及 ORF/FFF/3FR/DNG/CR2/CR3/NEF/ARW/RAF/RW2）":
        "Select Negative Scan or Photo (JPG/PNG/TIFF/WEBP & RAW: ORF/FFF/DNG/CR3/NEF/ARW)",

    # 离线地图城市标注
    "北京": "Beijing",
    "上海": "Shanghai",
    "广州": "Guangzhou",
    "深圳": "Shenzhen",
    "杭州": "Hangzhou",
    "成都": "Chengdu",
    "重庆": "Chongqing",
    "武汉": "Wuhan",
    "西安": "Xi'an",
    "南京": "Nanjing",
    "香港": "Hong Kong",
    "台北": "Taipei",
    "东京": "Tokyo",
    "大阪": "Osaka",
    "首尔": "Seoul",
    "新加坡": "Singapore",
    "伦敦": "London",
    "巴黎": "Paris",
    "纽约": "New York",
    "洛杉矶": "Los Angeles",
    "悉尼": "Sydney",
    # 「张/照片/编号」自然中文术语补充映射
    "编辑当前照片参数/笔记...": "Edit Current Photo Notes / EXIF...",
    "编辑本张 GPS...": "Edit Photo GPS...",
    "编辑本张 GPS": "Edit Photo GPS",
    "仅选中当前照片": "Select Current Photo Only",
    "单张笔记": "Photo Note",
    "序号": "No.",
    "将此坐标设为当前照片 GPS": "Set as Current Photo GPS",
    "清除本张 GPS": "Clear Photo GPS",
    "为整卷或指定张数区间批量写入 GPS 坐标": "Batch Set GPS Coordinates for Roll or Range",
    "起始张 #": "Start #",
    "结束张 #": "End #",
    "显示文件名（取消勾选后仅保留 01A 底片编号）": "Show Filenames (uncheck for 01A numbers only)",
    "仅编号": "No. Only",
    "保存照片笔记（同步回手机）": "Save Photo Note (Syncs to Phone)",
    "空位跳过": "Skip Empty",
    "正在取消，等待当前照片安全结束...": "Cancelling after current photo...",
    "浅色白底": "Archival White",
    "竖图横排（35mm 铺满）": "Landscape Strip (35mm)",
    "编辑本卷胶卷型号、相机、冲扫店与整卷备注": "Edit film stock, camera, lab, and roll notes",
    "为整卷或指定区间快速写入统一 GPS 坐标": "Apply GPS coordinates across a range of photos",
    "支持直接粘贴经纬度坐标或 Google 地图链接": "Paste lat, lon coordinates or a Google Maps link",
    "保存后支持局域网同步回手机「不胶虑」": "Saved notes sync back to RollEase Android via LAN",
    "实时预览 35mm 齿孔接触印样，支持竖图自动横排与负片去色罩": "Live 35mm contact sheet preview with portrait strip fill & negative inversion",
}


# 动态模板正则翻译表（按从具体到通用排序）
_REGEX_ZH_EN: list[tuple[re.Pattern[str], object]] = [
    (re.compile(r"^胶卷相册 \((\d+)\)$"), r"Film Albums (\1)"),
    (re.compile(r"^未同步相册 \((\d+)\)$"), r"Unsynced Albums (\1)"),
    (re.compile(r"^未同步记录 \((\d+)\)$"), r"Unsynced Records (\1)"),
    (re.compile(r"^\[纯本地\] \((\d+)\)$"), r"[Local] (\1)"),
    (re.compile(r"^筛选 \((\d+)\) ▾$"), r"Filter (\1) ▾"),
    (re.compile(r"^适应 \((\d+%)\)$"), r"Fit (\1)"),
    (re.compile(r"^关于 RollEase Desktop\s*\(?([^)]+)\)?(\.\.\.)?$"), lambda m: f"About RollEase Desktop ({m.group(1)}){m.group(2) or ''}"),
    (re.compile(r"^RollEase Desktop (\S+) · 单击缩略图按文件名顺序预览拍摄参数（不自动改写原图 EXIF）$"),
     r"RollEase Desktop \1 · Click any photo to preview matched shooting specs (EXIF untouched)"),
    (re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日"), r"\1-\2-\3"),
    (re.compile(r"  ·  待匹配相机  ·  "), "  ·  Unassigned Camera  ·  "),
    (re.compile(r"  ·  (\d+) 张  ·  GPS (\d+) [帧张]$"), r"  ·  \1 photos  ·  GPS \2"),
    (re.compile(r"^GPS (\d+) [帧张]$"), r"GPS \1"),
    (re.compile(r"^已标记 GPS：(\d+)\s*/\s*(\d+) [帧张]$"), r"GPS Tagged: \1 / \2"),
    (re.compile(r"^编辑第 #(\d+) [帧张] GPS — (.+)$"), r"Edit Photo #\1 GPS — \2"),
    (re.compile(r"^编辑第 #(\d+) [帧张]拍摄参数与笔记 — (.+)$"), r"Edit Photo #\1 Notes — \2"),
    (re.compile(r"^第 #(\d+) [帧张] GPS 坐标（支持直接粘贴经纬度或 Google 地图链接）$"),
     r"Photo #\1 GPS Coordinates (paste lat, lon or Google Maps link)"),
    (re.compile(r"^第 #(\d+) [帧张]$"), r"Photo #\1"),
    (re.compile(r"^第 #(\d+) [帧张]暂无 GPS，请先点击底部「设 GPS」或「导入 GPX」。$"),
     r"Photo #\1 has no GPS yet. Click 'Set GPS' or 'Import GPX' below."),
    (re.compile(r"^为「(.+)」匹配本地照片文件夹$"), r"Match Local Folder for '\1'"),
    (re.compile(r"^为「(.+)」匹配手机拍摄信息$"), r"Link Phone Shooting Notes for '\1'"),
    (re.compile(r"^为「(.+)」选择本地冲扫成片文件夹$"), r"Select Local Scan Folder for '\1'"),
    (re.compile(r"^在库胶卷总览（共 (\d+) 卷）$"), r"In-Stock Film Inventory (\1 rolls)"),
    (re.compile(r"^上次云同步：(.+)$"), r"Last Cloud Sync: \1"),
    (re.compile(r"^× (\d+) 卷$"), r"× \1"),
    (re.compile(r"^存放位置: (.+)$"), r"Location: \1"),
    (re.compile(r"^有效期至: (.+)$"), r"Expires: \1"),
    (re.compile(r"^单价: (.+)$"), r"Price: \1"),
    (re.compile(r"^我的相机库（共 (\d+) 台）$"), r"My Cameras (\1)"),
    (re.compile(r"^(.+) — GPS 轨迹与坐标台$"), r"\1 — GPS Track & Workbench"),
    (re.compile(r"^相机：(.+?)  ·  已标记 GPS：(\d+)/(\d+) 帧  ·  单击定位 · 双击编辑 · 右键地图拾取$"),
     r"Camera: \1  ·  GPS Tagged: \2/\3  ·  Click to Locate · Double-Click to Edit · Right-Click Map"),
    (re.compile(r"^轨迹地图（(.+?) · GPU 60fps · 右键拾取坐标）$"),
     lambda m: f"Track Map ({tx(m.group(1), LANG_EN)} · GPU 60fps · Right-Click to Pick)"),
    (re.compile(r"^轨迹地图（(.+?) · 右键拾取坐标）$"),
     lambda m: f"Track Map ({tx(m.group(1), LANG_EN)} · Right-Click to Pick)"),
    (re.compile(r"^上次同步：(.+)$"), lambda m: f"Last Sync: {tx(m.group(1), LANG_EN)}"),
    (re.compile(r"^地址：(.+)$"), r"URL: \1"),
    (re.compile(r"^已选 (\d+) 张 \(#(\d+)\)$"), r"\1 selected (#\2)"),
    (re.compile(r"^暗房 #(\d+)/(\d+) · (.+)$"), r"Darkroom #\1/\2 · \3"),
    (re.compile(r"^暗房 · (.+)$"), r"Darkroom · \1"),
    (re.compile(r"^裁切·(.+?) ▾$"), lambda m: f"Crop · {tx(m.group(1), LANG_EN)} ▾"),
    (re.compile(r"^批量导出 \((\d+)\s*张\)$"), r"Batch Export (\1)"),
    (re.compile(r"^整卷批量冲洗 \((\d+)\s*张\)$"), r"Batch Develop (\1)"),
    (re.compile(r"^(.+?)\s+▾$"), lambda m: f"{tx(m.group(1), LANG_EN)}  ▾" if _CJK_RE.search(m.group(1)) else m.group(0)),
    (re.compile(r"^(\d+) 张$"), r"\1 photos"),
    (re.compile(r"^GPS (\d+) 帧$"), r"GPS \1"),
    (re.compile(r"^相机：(.+)$"), lambda m: f"Camera: {tx(m.group(1), LANG_EN)}"),
    (re.compile(r"^已标记 GPS：(\d+)\s*/\s*(\d+) 帧$"), r"GPS Tagged: \1 / \2"),
    (re.compile(r"^单击定位 · 双击编辑 · 右键地图拾取$"), "Click to Locate · Double-Click to Edit · Right-Click Map"),
    (re.compile(r"^导出正片 · (.+)$"), r"Export Positive · \1"),
    (re.compile(r"^正在准备冲洗共 (\d+) 张高清底片\.\.\.$"), r"Preparing to develop \1 HD negatives..."),
    (re.compile(r"^已耗时 (\d+)s$"), r"Elapsed \1s"),
    (re.compile(r"^正在后台解码高清 RAW：(.+)$"), r"Decoding HD RAW in background: \1"),
    (re.compile(r"^编辑卷信息 — (.+)$"), r"Edit Roll Info — \1"),
    (re.compile(r"^导出 35mm 接触印样 — (.+)$"), r"Export 35mm Contact Sheet — \1"),
    (re.compile(r"^底片页自动对齐 — (.+)$"), r"Auto Align Negative Sheet — \1"),
    (re.compile(r"^批量设置 GPS — (.+)$"), r"Batch Set GPS — \1"),
    (re.compile(r"^共 (\d+) [帧张] · 正在生成实时预览…$"), r"\1 photos · Generating live preview..."),
    (re.compile(r"^正在渲染预览（共 (\d+) [帧张] · (\d+) 列 · (.+?) · (.+?)）…$"),
     lambda m: f"Rendering preview ({m.group(1)} photos · {m.group(2)} cols · {tx(m.group(3), LANG_EN)} · {tx(m.group(4), LANG_EN)})..."),
    (re.compile(r"^实时预览 · 共 (\d+) [帧张] · 每行 (\d+) 张 · (.+?) · (.+?) · (.+?)$"),
     lambda m: f"Live Preview · {m.group(1)} photos · {m.group(2)}/row · {tx(m.group(3), LANG_EN)} · {tx(m.group(4), LANG_EN)} · {tx(m.group(5), LANG_EN)}"),
    (re.compile(r"^实时预览 · 共 (\d+) [帧张] · 每行 (\d+) 张 · (.+?) · (.+?)$"),
     lambda m: f"Live Preview · {m.group(1)} photos · {m.group(2)}/row · {tx(m.group(3), LANG_EN)} · {tx(m.group(4), LANG_EN)}"),
    (re.compile(r"^底片页：(.+)$"), r"Sheet: \1"),
    (re.compile(r"^当前相册共 (\d+) 张照片。选择整页底片照可实时预览绿色网格切分框，再点「开始智能对齐」。$"),
     r"\1 photos in album. Select a negative sheet to preview green grid slices, then click 'Run Auto Align'."),
    (re.compile(r"^匹配完成：(\d+)/(\d+) 张已按底片页对齐（点击「交换」可手动微调）。$"),
     r"Matched \1/\2 frames to negative sheet (click 'Swap' to fine-tune)."),
    (re.compile(r"^正在比对第 (\d+)/(\d+) 张冲扫照片（测试 8 种方向）\.\.\.$"),
     r"Matching photo \1/\2 (testing 8 orientations)..."),
    (re.compile(r"^相似度 (\d+)%  ·  方向 (.+)$"), r"Match \1%  ·  Orient \2"),
    (re.compile(r"^已选中 #(\d+)，请点击另一行的「交换」即可互换两张数码照位置。$"),
     r"Selected #\1 — click 'Swap Here' on another row to swap positions."),
    (re.compile(r"^已互换 #(\d+) 与 #(\d+)$"), r"Swapped #\1 and #\2"),
    (re.compile(r"^已将 #(\d+) 标为空帧/跳过（不影响其余帧号对齐）。$"),
     r"Marked #\1 as empty/skipped (other frame numbers unchanged)."),
    (re.compile(r"^本地世界底图（Natural Earth CC0 · 0ms 离线）· (\d+) 个航点 · 滚轮缩放 / 拖拽 / 右键拾取$"),
     r"Offline World Map (Natural Earth CC0 · 0ms) · \1 waypoints · Wheel Zoom / Drag / Right-Click"),
    (re.compile(r"^将此坐标 \(([^)]+)\) 设为当前选中帧 GPS$"), r"Set (\1) as Current Frame GPS"),
    (re.compile(r"^GitHub 最新版本 (\S+) · 更新日期 (\S+) · 已是最新版本$"), r"Latest GitHub Release \1 (\2) · Up to date"),
    (re.compile(r"^GitHub 最新版本 (\S+) · 更新日期 (\S+) · 有新版本，可点上方 GitHub 或到 Release 下载$"),
     r"Latest GitHub Release \1 (\2) · Update available on GitHub"),
    (re.compile(r"^已复制局域网地址：(.+)$"), r"Copied LAN URL: \1"),
    (re.compile(r"^预览渲染失败：(.+)$"), r"Preview render failed: \1"),
    (re.compile(r"^读取失败：(.+)$"), r"Read failed: \1"),
    (re.compile(r"^对齐失败：(.+)$"), r"Alignment failed: \1"),
    (re.compile(r"^去色罩导出失败：(.+)$"), r"Darkroom export failed: \1"),
    (re.compile(r"^二维码生成失败：(.+)$"), r"QR code error: \1"),
    (re.compile(r"^镜头 (.+)$"), r"Lens \1"),
    (re.compile(r"^光圈 (.+)$"), r"\1"),
    (re.compile(r"^快门 (.+)$"), r"\1"),
    (re.compile(r"^笔记：(.+)$"), r"Note: \1"),
]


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


def _tx_single(text: str) -> str:
    s = text.strip()
    if not s or not _CJK_RE.search(s):
        return text
    hit = EXACT_ZH_EN.get(s)
    if hit is not None:
        return hit
    # 先尝试复合分隔符逐段翻译，确保「日期  ·  相机  ·  张数  ·  GPS」每一段都被翻译
    if "   |   " in s:
        parts = [_tx_single(p) for p in s.split("   |   ")]
        out = "   |   ".join(parts)
        if out != s:
            return out
    if "  ·  " in s:
        parts = [_tx_single(p) for p in s.split("  ·  ")]
        out = "  ·  ".join(parts)
        if out != s:
            return out
    for pat, repl in _REGEX_ZH_EN:
        m = pat.match(s)
        if m is not None:
            return repl(m) if callable(repl) else pat.sub(repl, s)
    return text


def tx(text: str, lang: str | None = None) -> str:
    """将中文 UI 文本按当前激活语言翻译为英文；中文模式下原样返回零开销。"""
    use_lang = lang if lang is not None else _ACTIVE_LANG
    if use_lang != LANG_EN or not isinstance(text, str) or not text or not _CJK_RE.search(text):
        return text
    exact = EXACT_ZH_EN.get(text)
    if exact is not None:
        return exact
    res = _tx_single(text)
    if res != text:
        return res
    if "\n" in text:
        lines = [_tx_single(ln) for ln in text.split("\n")]
        joined = "\n".join(lines)
        if joined != text:
            return joined
    return text


_HOOKS_INSTALLED = False


def install_tk_i18n_hooks() -> None:
    """安装轻量 Tkinter UI 翻译钩子：在 en_US 模式下自动将控件/菜单/画布/弹窗/消息框文本转为英文。"""
    global _HOOKS_INSTALLED
    if _HOOKS_INSTALLED:
        return
    _HOOKS_INSTALLED = True

    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    # 1. Label & Radiobutton & Checkbutton & Button
    for cls in (tk.Label, tk.Radiobutton, tk.Checkbutton, tk.Button):
        orig_init = cls.__init__
        orig_cfg = cls.configure

        def _make_init(fn):
            def _wrapped(self, *args, **kw):
                if "text" in kw and isinstance(kw["text"], str):
                    kw["text"] = tx(kw["text"])
                return fn(self, *args, **kw)
            return _wrapped

        def _make_cfg(fn):
            def _wrapped(self, cnf=None, **kw):
                if "text" in kw and isinstance(kw["text"], str):
                    kw["text"] = tx(kw["text"])
                if isinstance(cnf, dict) and "text" in cnf and isinstance(cnf["text"], str):
                    cnf = dict(cnf)
                    cnf["text"] = tx(cnf["text"])
                return fn(self, cnf, **kw)
            return _wrapped

        cls.__init__ = _make_init(orig_init)
        cls.configure = _make_cfg(orig_cfg)
        cls.config = cls.configure

    # 2. StringVar (when initialized or set with UI status text)
    orig_sv_set = tk.StringVar.set
    orig_sv_init = tk.StringVar.__init__

    def _sv_init(self, master=None, value=None, name=None):
        if isinstance(value, str):
            value = tx(value)
        return orig_sv_init(self, master, value, name)

    def _sv_set(self, value):
        if isinstance(value, str):
            value = tx(value)
        return orig_sv_set(self, value)

    tk.StringVar.__init__ = _sv_init
    tk.StringVar.set = _sv_set

    # 3. Toplevel.title
    orig_top_title = tk.Toplevel.title

    def _top_title(self, string=None):
        if isinstance(string, str):
            string = tx(string)
        return orig_top_title(self, string)

    tk.Toplevel.title = _top_title

    # 4. Menu.add_command & add_cascade
    orig_add_cmd = tk.Menu.add_command
    orig_add_cas = tk.Menu.add_cascade

    def _add_cmd(self, cnf=None, **kw):
        if "label" in kw and isinstance(kw["label"], str):
            kw["label"] = tx(kw["label"])
        return orig_add_cmd(self, cnf or {}, **kw)

    def _add_cas(self, cnf=None, **kw):
        if "label" in kw and isinstance(kw["label"], str):
            kw["label"] = tx(kw["label"])
        return orig_add_cas(self, cnf or {}, **kw)

    tk.Menu.add_command = _add_cmd
    tk.Menu.add_cascade = _add_cas

    # 5. Canvas.create_text & itemconfigure
    orig_create_text = tk.Canvas.create_text
    orig_itemcfg = tk.Canvas.itemconfigure

    def _create_text(self, *args, **kw):
        if "text" in kw and isinstance(kw["text"], str):
            kw["text"] = tx(kw["text"])
        return orig_create_text(self, *args, **kw)

    def _itemcfg(self, tagOrId, cnf=None, **kw):
        if "text" in kw and isinstance(kw["text"], str):
            kw["text"] = tx(kw["text"])
        return orig_itemcfg(self, tagOrId, cnf, **kw)

    tk.Canvas.create_text = _create_text
    tk.Canvas.itemconfigure = _itemcfg
    tk.Canvas.itemconfig = _itemcfg

    # 6. Treeview.heading
    orig_heading = ttk.Treeview.heading

    def _heading(self, column, option=None, **kw):
        if "text" in kw and isinstance(kw["text"], str):
            kw["text"] = tx(kw["text"])
        return orig_heading(self, column, option, **kw)

    ttk.Treeview.heading = _heading

    # 7. messagebox & filedialog
    for mname in ("showinfo", "showwarning", "showerror", "askyesno", "askokcancel"):
        orig_mb = getattr(messagebox, mname)

        def _make_mb(fn):
            def _wrapped(title=None, message=None, **options):
                return fn(tx(title) if isinstance(title, str) else title, tx(message) if isinstance(message, str) else message, **options)
            return _wrapped

        setattr(messagebox, mname, _make_mb(orig_mb))

    for fname in ("askopenfilename", "asksaveasfilename", "askdirectory"):
        orig_fd = getattr(filedialog, fname)

        def _make_fd(fn):
            def _wrapped(**options):
                if "title" in options and isinstance(options["title"], str):
                    options["title"] = tx(options["title"])
                if "filetypes" in options and options["filetypes"]:
                    options["filetypes"] = [(tx(lbl), pat) for lbl, pat in options["filetypes"]]
                return fn(**options)
            return _wrapped

        setattr(filedialog, fname, _make_fd(orig_fd))
