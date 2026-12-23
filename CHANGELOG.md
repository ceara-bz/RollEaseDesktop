# 更新日志

更早记录与完整源码提交历史见 [Releases](https://github.com/ceara-bz/RollEaseDesktop/releases) 与 `git log`。

## 未发布（待定版本号）

- 「关于」弹窗：新增可点击的 GitHub / 反馈链接，以及「检查更新」→ 读取 GitHub 最新 Release，显示版本号 + 更新日期（失败时提示）
- **暗房高光保真修复（2026-12-24）**：彩负反相第 5B 阶段的相纸双 Softplus 在 `norm>0.74` 就把高光钉在白点（高光层次/天空蓝丢失，暗部灰）。改为单调二次高光肩（knee=0.75，`n=1.25` 恰好到 1.0），保留三通道差；`test_desktop.py` 新增合成高密度灰阶回归。对照 `P9100126` 的 PS 反色，ROI 亮度分位已基本对齐。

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
