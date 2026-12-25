# 不胶虑 · 桌面端（RollEase Desktop）

<p align="left">
  <strong>简体中文</strong> | <a href="README_EN.md">English</a> ·
  <a href="https://ceara-bz.github.io/RollEaseDesktop/">官网 / Website</a> ·
  <a href="https://github.com/ceara-bz/RollEaseDesktop/releases/latest">最新下载 / Releases</a> ·
  <a href="https://ceara-bz.github.io/RollEaseDesktop/privacy.html">隐私政策 / Privacy</a>
</p>

面向胶片摄影爱好者的 Windows 桌面端胶卷管理与暗房工具，可与 Android 端「不胶虑」配合使用。

使用 **Python 3.11 + Tkinter** 构建，数据保存在本地 SQLite 数据库，支持局域网扫码同步与 WebDAV 同步。

- 官网 / 下载：https://ceara-bz.github.io/RollEaseDesktop/
- 隐私政策：https://ceara-bz.github.io/RollEaseDesktop/privacy.html
- 反馈（GitHub Issues）：https://github.com/ceara-bz/RollEaseDesktop/issues

> 本项目为个人摄影工具，与任何相机、胶卷或软件厂商无关联；文中出现的产品名仅用于说明兼容性。

## 下载

- **最新版 v0.3.4**：[GitHub Releases](https://github.com/ceara-bz/RollEaseDesktop/releases/latest)
  - 直接下载：[RollEaseDesktop_v0.3.4_win64.exe](https://github.com/ceara-bz/RollEaseDesktop/releases/download/v0.3.4/RollEaseDesktop_v0.3.4_win64.exe)
- 单文件 exe，免安装，双击运行；数据库会生成在 exe 同目录的 `rollease_desktop.db`。
- 版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 功能

- **胶卷库存、相机库与拍摄记录**：管理胶卷批次、相机、在拍/拍完/冲扫记录；支持**手机同步卷**与**纯本地相册**双模式（纯本地相册日后随时可补绑手机拍摄记录），按年份分组展示，支持搜索、筛选、星标与缩略图浏览。
- **EXIF / GPS 批量原子写入**：把手机同步来的逐张 GPS、相机、镜头、迫冲等信息写入照片 EXIF；支持 ExifTool CSV 导入、GPX 1.1 轨迹导入/导出、交互式 GPS 坐标工作台与批量设置。写入前自动预览校验，避免写坏或错位。
- **16-bit 线性光学密度暗房翻拍**：支持彩色负片 / 黑白负片 / 正片模式，以及 JPG / PNG / TIFF 与主流相机 RAW（`.ORF` / `.FFF` / `.3FR` / `.DNG` / `.NEF` / `.CR2` / `.CR3` / `.ARW` / `.RAF` / `.RW2` 等）；提供片基与中性灰吸管、自动识别有效画幅、九宫格比例裁切、白齿孔保留、风格预设与无损批量导出（绝不破坏原片）。
- **整页底片对齐与接触印样**：支持整页底片照自动分格对齐编号，以及导出带预览、可选文件名、竖图横排/竖放与负片自动去色罩的接触印样（Contact Sheet）。
- **局域网扫码同步**：手机「不胶虑」扫码 / 输入 PIN，同 Wi‑Fi 下直连同步（Sync v4 双向合并），离线可用，无账号、无云端。
- **WebDAV 同步**：兼容坚果云、群晖、Nextcloud 等的 WebDAV 双向同步。
- **经典银白拟物界面**：支持高分屏三级字号缩放（小 / 中 / 大）与 **简体中文 / English** 双语界面切换。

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

常用第三方库：Pillow、numpy、piexif、requests、qrcode、rawpy、tkintermapview。

> 在线地图瓦片需要联网；其余核心功能（库存、EXIF、暗房、接触印样、局域网同步）可离线使用。

## 数据与隐私

- 数据库：程序目录下的 `rollease_desktop.db`（已在 `.gitignore` 中忽略，不会上传）。
- 原始照片始终留在你选择的本地文件夹；暗房处理只写 `developed/` 输出文件。
- 局域网同步仅在本地网络内点对点传输；WebDAV 只连接你填写的服务器。
- Windows 下的 WebDAV 密码使用系统 DPAPI 加密后存储，不保存明文。
- 本仓库不包含任何密钥、账号或私人数据。

## 目录结构

```text
RollEaseDesktop/
├── app.py                     # Tkinter 主窗口与全部界面逻辑
├── glass_theme.py             # 经典银白拟物控件与主题引擎
├── i18n.py                    # 中 / 英双语词条与切换引擎
├── sync_store.py              # SQLite 存储、Sync v4 合并、EXIF/GPS、WebDAV
├── lan_sync.py                # 局域网 HTTP 同步服务（PIN 防护）
├── film_darkroom.py           # 16-bit 线性负片翻拍暗房调色引擎
├── contact_sheet_matcher.py   # 整页底片照自动分格对齐
├── export_sheets.py           # 接触印样（Contact Sheet）渲染与导出
├── version.py                 # 版本号
├── requirements.txt
├── test_desktop.py            # 自动化回归测试
├── assets/classic/            # 界面图标（自制 PNG）
├── assets/app.ico             # exe 图标
├── docs/                      # GitHub Pages：双语官网 + 桌面端下载页 + 隐私政策
├── .github/                   # CI 与 Issue 模板
├── CHANGELOG.md
└── 启动_不胶虑桌面端.bat      # Windows 一键启动脚本
```

## 测试

```powershell
.venv\Scripts\python test_desktop.py
```

覆盖：Sync v4 + GPS/EXIF 写回校验、局域网同步并发与 PIN 锁定、皮肤、手机记录与本地文件夹绑定、GPS 工作台与 GPX 导入、暗房引擎、整页底片对齐、接触印样导出、中英双语切换与 UI 缩放/平移等。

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
