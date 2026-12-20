# 不胶虑 · 桌面端（RollEase Desktop）

面向胶片摄影爱好者的 Windows 桌面端胶卷管理与暗房工具，可与 Android 端「不胶虑」配合使用。

使用 **Python 3.11 + Tkinter** 构建，数据保存在本地 SQLite 数据库，支持局域网扫码同步与 WebDAV 同步。

- 官网 / 下载：https://ceara-bz.github.io/RollEaseDesktop/
- 隐私政策：https://ceara-bz.github.io/RollEaseDesktop/privacy.html
- 反馈（GitHub Issues）：https://github.com/ceara-bz/RollEaseDesktop/issues

> 本项目为个人摄影工具，与任何相机、胶卷或软件厂商无关联；文中出现的产品名仅用于说明兼容性。

## 下载

- **最新版 v0.3.3**：[GitHub Releases](https://github.com/ceara-bz/RollEaseDesktop/releases/latest)
  - 直接下载：[RollEaseDesktop_v0.3.3_win64.exe](https://github.com/ceara-bz/RollEaseDesktop/releases/download/v0.3.3/RollEaseDesktop_v0.3.3_win64.exe)
- 单文件 exe，免安装，双击运行；数据库会生成在 exe 同目录的 `rollease_desktop.db`。
- 版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 功能

- **胶卷库存与拍摄记录**：管理胶卷批次、相机、在拍/拍完/冲扫记录；按年份分组的胶卷文件夹视图，支持搜索、筛选、缩略图浏览。
- **相机库**：登记常用相机，按相机统计拍摄卷数。
- **照片 ↔ 胶卷关联**：把本地照片文件夹绑定到某卷胶卷，逐张/批量查看与编辑拍摄信息。
- **EXIF / GPS 批量写入**：把手机同步来的逐帧 GPS、相机、镜头、迫冲等信息写进 JPG 的 EXIF；支持 ExifTool CSV 导入、GPX 1.1 导入/导出、GPS 地图选点与批量设置。写入前会预览与校验，写坏/错位会被拒绝。
- **暗房翻拍**：底片翻拍负转正（彩色负片 / 黑白负片 / 正片），自动或手动片基采样，曝光、对比度、高光、阴影、色温、色调、饱和度调节与预设；只导出结果，不破坏原片。
- **局域网扫码同步**：手机「不胶虑」扫码 / 输入 PIN，同 Wi‑Fi 下直连同步（Sync v4 双向合并），离线可用，无账号、无云端。
- **WebDAV 同步**：兼容坚果云、群晖、Nextcloud 等的 WebDAV 双向同步。
- **界面**：Windows 11 原生 Acrylic 磨砂玻璃，浅色 / 深色皮肤，高 DPI 自适应。

## 运行环境

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11（64 位） |
| Python | 3.11+（需自带 tkinter；官方安装包默认包含） |
| 依赖 | 见 [requirements.txt](requirements.txt) |

## 快速开始

```powershell
cd RollEaseDesktop
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

也可以直接双击 `启动_不胶虑桌面端.bat`：它会依次尝试 `.venv` 和系统 Python，缺依赖会给出提示。

常用第三方库：Pillow、numpy、piexif、requests、qrcode、tkintermapview。

> 地图瓦片由 `tkintermapview` 使用在线地图服务加载，需要联网；其余核心功能（库存、EXIF、暗房、局域网同步）可离线使用。

## 数据与隐私

- 数据库：程序目录下的 `rollease_desktop.db`（已在 `.gitignore` 中忽略，不会上传）。
- 原始照片始终留在你选择的本地文件夹；暗房处理只写 `developed/` 输出文件。
- 局域网同步仅在本地网络内点对点传输；WebDAV 只连接你填写的服务器。
- Windows 下的 WebDAV 密码使用系统 DPAPI 加密后存储，不保存明文。
- 本仓库不包含任何密钥、账号或私人数据。

## 目录结构

```text
RollEaseDesktop/
├── app.py                  # Tkinter 主窗口与全部界面逻辑
├── glass_theme.py          # 经典银白拟物控件与主题引擎
├── sync_store.py           # SQLite 存储、Sync v4 合并、EXIF/GPS、WebDAV
├── lan_sync.py             # 局域网 HTTP 同步服务（PIN 防护）
├── film_darkroom.py        # 负片翻拍暗房调色引擎（NumPy + Pillow）
├── version.py              # 版本号
├── requirements.txt
├── test_desktop.py         # 自动化回归测试
├── assets/classic/         # 界面图标（自制 PNG）
├── assets/app.ico          # exe 图标
├── docs/                   # GitHub Pages：官网首页 + 隐私政策
├── .github/                # CI 与 Issue 模板
├── CHANGELOG.md
└── 启动_不胶虑桌面端.bat   # Windows 一键启动脚本
```

## 测试

```powershell
.venv\Scripts\python test_desktop.py
```

覆盖：Sync v4 + GPS/EXIF 写回校验、局域网同步并发与 PIN 锁定、皮肤、手机记录与本地文件夹绑定、GPS 工作台与 GPX 导入、暗房引擎、UI 缩放/平移等。

## 打包 Windows exe

```powershell
.venv\Scripts\pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean --windowed --onefile ^
  --name RollEaseDesktop --icon assets\app.ico ^
  --add-data "assets;assets" --collect-all tkintermapview app.py
```

产物在 `dist\RollEaseDesktop.exe`。单文件 exe 首次启动需解包，稍慢；数据库与设置保存在 **exe 同目录**的 `rollease_desktop.db`（不是临时目录），因此请把 exe 放到一个可写目录运行。

## 相关链接

- 官网：https://ceara-bz.github.io/RollEaseDesktop/
- 隐私政策：https://ceara-bz.github.io/RollEaseDesktop/privacy.html
- 反馈 / Issue：https://github.com/ceara-bz/RollEaseDesktop/issues
- 发布页：https://github.com/ceara-bz/RollEaseDesktop/releases

## 许可

[MIT License](LICENSE)
