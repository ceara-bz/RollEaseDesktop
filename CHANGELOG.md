# 更新日志

更早记录与完整源码提交历史见 [Releases](https://github.com/ceara-bz/RollEaseDesktop/releases) 与 `git log`。

## 未发布（待定版本号）

- 「关于」弹窗：新增可点击的 GitHub / 反馈链接，以及「检查更新」→ 读取 GitHub 最新 Release，显示版本号 + 更新日期（失败时提示）
- **暗房高光保真修复（2026-12-24）**：彩负反相第 5B 阶段的相纸双 Softplus 在 `norm>0.74` 就把高光钉在白点（高光层次/天空蓝丢失，暗部灰）。改为单调二次高光肩（knee=0.75，`n=1.25` 恰好到 1.0），保留三通道差；`test_desktop.py` 新增合成高密度灰阶回归。对照 `P9100126` 的 PS 反色，ROI 亮度分位已基本对齐。
- **满幅 NEF 自动画幅回退 + 欠曝自动托底（2026-12-24 第二轮）**：`detect_inner_frame_box` 对无片边满幅图（外圈 active>60%）回退 `(0.05,0.05,0.95,0.95)`，修复 3 张 Nikon NEF 被误切局部框；`0.35<中位luma<0.43` 的偏暗图三通道自动抬到 0.55（只命中 DSC_0609，误差 24.6→7.9，其它 3 张不动）。新增满幅回退回归断言。
- **暗部薄密度修复（2026-12-24 第三轮，DSC_0562 门前暗部丢失）**：`trans` 上端由 clip 1.0 放宽到 2.5（允许 Dmin 之上的近片基负密度），并去掉 RAW 解混/通道曝光处的 `np.maximum(0, …)`；修复暗场近片基像素被 density=0 压成纯黑（≤10 像素 11.3%→回到 PS 水平）。新增 `2b4` 六阶暗部灰阶回归；全部 10 组测试通过。
- **默认观感对齐 PS + 导出规范（2026-12-24）**：彩负 5B 后 sRGB gamma 1.13（DSC_0562 亮度误差 5.8→1.4，高光 0/1 端点保留），`DarkroomParams.saturation` 默认 0→6（×1.12）；`batch_develop_photos` 默认 quality 94→90，JPEG 嵌 sRGB ICC + 300dpi；测试新增 ICC/DPI 断言。
- **暗房滑条防闪 + 九宫格裁切（2026-12-24）**：`_render_preview(fast=False)` 先取消待执行 fast；`_schedule_preview` 只做 25ms/480px fast，松手一次 1200 精修；`ZoomPanCanvas.set_image(..., schedule_hq=False)` 关闭暗房 fast 自带 90ms HQ；fast proxy 640→480。裁切从固定比例循环改为「模式菜单（自由/1:1/4:3/3:2/2:3/3:4）→ 九宫格可拖裁切框（四角锁比例、框内拖动、框外拉新框）→ 完成裁切」；「角度拉直」改名「旋转角度」；新增裁切 UI 冒烟。
- **相册看图预览 640→1920 + 原图分辨率（2026-12-24）**：`_get_base_preview_pil(..., max_side)` 新增 1920 viewer 档（独立 12 张 viewer LRU + `|viewer1920` 磁盘 key）供分栏/全屏；缩略图仍 640。`res_str` 改由 `_get_original_image_dims` 读原图/RAW 尺寸（6064×4040、10388×7792），不再显示 640×426。480 fast proxy 仅暗房拖动临时预览，与相册无关。

## v0.3.3 — 2026-12-20

- **公开仓库准备**：去除品牌/设计流派命名（Picasa → Classic），补充 README、MIT LICENSE、Issue 模板、GitHub Pages 官网与隐私政策
- **构建**：冻结路径适配（exe 同目录存数据库）、exe 图标、PyInstaller 打包说明、Windows CI
- **CI 修复**：中文日期改用 f-string，避免非中文 locale 下 `strftime` 编码错误
- 修复暗房界面细节与按钮验证（v0.3.3 原本的视觉审计修复）

## v0.3.2

- 暗房「胶片基色」一行改为 grid 布局，Auto 按钮不再被裁切

## v0.3.1

- 重建暗房标签前清理 `stage_host`，避免重复堆叠

## v0.3.0

- 新增 Darkroom 底片翻拍负转正 + 调色引擎（彩负 / 黑白 / 正片）
- 预设、片基采样、批量导出；侧栏行统一、零抖动

## v0.2.x

- v0.2.8 交互式 GPS 轨迹地图（打点、路线、OSM/高德/卫星）
- v0.2.7 小/中/大 4K UI 缩放；暗房 HUD
- v0.2.6 同步软删除 tombstone（`deletedAtMillis`）与 LWW
- v0.2.5 快捷键、Ctrl/Shift 多选、7 菜单栏、可折叠侧栏
- v0.2.4 修复 UI 裁切、搜索失焦、默认密度
- v0.2.3 连续缩放/平移、零闪烁完整查看器、UI 回归测试
- v0.2.0 Classic 风格拟物控件包（金属滚动条、分栏、缩放滑块、滤镜条）
- v0.1.x 建立相册墙、文件夹树、照片查看、EXIF/GPS 与局域网同步

## 许可证

MIT。见 [LICENSE](LICENSE)。
