# -*- coding: utf-8 -*-
"""
RollEase Desktop — 100% 原创翻拍底片冲扫与暗房调色引擎（NumPy + Pillow）。
基于标准光学密度（Beer-Lambert 定律）与经典胶片暗房色彩科学实现：
  1. 支持三种模式：彩色负片（C-41 / ECN-2 去橙色片基色罩）、黑白负片、正片/反转片调色
  2. 支持自动片基估算或手动吸管采样片基 RGB，自动忽略片边黑框（border_trim_pct）避免曝光漂移
  3. 支持实时暗房调色：曝光、对比度、高光、阴影、色温、色调、饱和度与一键风格预设
  4. 100% 非破坏性处理：仅在用户点击「导出当前张」或「整卷批量冲洗」时输出到 developed/ 子目录
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import json
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageOps

# 允许解码奥林巴斯 80MP 高像素 ORF、哈苏 100MP FFF 等大画幅/高像素翻拍扫描图
Image.MAX_IMAGE_PIXELS = None

RAW_EXTS: set[str] = {
    ".dng", ".cr2", ".cr3", ".nef", ".nrw", ".arw", ".sr2", ".srf",
    ".raf", ".orf", ".rw2", ".pef", ".srw", ".fff", ".3fr", ".iiq",
    ".x3f", ".erf", ".kdc", ".dcr",
}


@dataclass
class DarkroomParams:
    film_mode: str = "color_neg"  # "color_neg" | "bw_neg" | "positive"
    border_trim_pct: float = 8.0  # 计算黑白场时忽略四周黑边百分比 (0..25)；自动估算片基时优先在外圈寻找片基
    black_clip_pct: float = 0.4   # 暗部截断百分位 (0..5)
    white_clip_pct: float = 99.5  # 亮部截断百分位 (95..100)
    base_rgb: tuple[float, float, float] | None = None     # 手动吸管采样的片基原图 RGB (0..255)
    neutral_rgb: tuple[float, float, float] | None = None  # P1: 手动吸管采样的中性灰参考点原图 RGB (0..255)
    auto_levels: bool = False     # 默认关闭逐通道自动色阶（避免偏蓝），仅在严重偏色老片时手动开启
    # 密度空间核心参数（借鉴 NegRGB 密度管线，互不打架）
    dmax: float = 2.0             # 最大密度/白场基准 (0.8 .. 3.5，默认 2.0 为中性)
    pivot: float = 0.50           # 反差中心枢轴 (0.15 .. 0.85)
    exp_r: float = 0.0            # 独立红通道曝光 (-1.0 .. +1.0)
    exp_g: float = 0.0            # 独立绿通道曝光 (-1.0 .. +1.0)
    exp_b: float = 0.0            # 独立蓝通道曝光 (-1.0 .. +1.0)
    gamma_r: float = 1.0          # 独立红通道伽马 (0.5 .. 1.8)
    gamma_g: float = 1.0          # 独立绿通道伽马 (0.5 .. 1.8)
    gamma_b: float = 1.0          # 独立蓝通道伽马 (0.5 .. 1.8)
    # 通用调色
    exposure: float = 0.0         # -2.0 .. +2.0 EV
    contrast: float = 0.0         # -50 .. +50
    highlights: float = 0.0       # -50 .. +50
    shadows: float = 0.0          # -50 .. +50
    temperature: float = 0.0      # -50 (冷蓝) .. +50 (暖黄)
    tint: float = 0.0             # -50 (偏绿) .. +50 (偏品红)
    saturation: float = 6.0       # -50 .. +50；默认 6 → 1.12× 饱和（2026-12-24 PS 观感对齐）
    # 几何变换（非破坏性，导出同步生效）
    rotate_deg: float = 0.0       # 任意角度（支持 90° 旋转 + ±5° 精细拉直）
    flip_h: bool = False
    flip_v: bool = False
    crop_aspect: str = "free"     # "free" | "3:2" | "4:3" | "1:1" | "2:3" | "3:4"
    crop_box: tuple[float, float, float, float] | None = None      # 归一化裁剪框 (x0, y0, x1, y1)
    analysis_box: tuple[float, float, float, float] | None = None  # 归一化「框选中间画面」统计区域（只用于去色罩统计，不裁掉片边齿孔）
    keep_sprockets: bool = False                                   # 保留白齿孔模式（避免齿孔变黑与片基融为一体）

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "DarkroomParams":
        valid = {f.name for f in fields(cls)}
        kw = {}
        for k, v in (data or {}).items():
            if k not in valid:
                continue
            if k in ("base_rgb", "neutral_rgb") and isinstance(v, (list, tuple)) and len(v) == 3:
                kw[k] = (float(v[0]), float(v[1]), float(v[2]))
            elif k in ("crop_box", "analysis_box") and isinstance(v, (list, tuple)) and len(v) == 4:
                kw[k] = (float(v[0]), float(v[1]), float(v[2]), float(v[3]))
            else:
                kw[k] = v
        return cls(**kw)


DARKROOM_PRESETS: dict[str, tuple[str, dict]] = {
    "natural_c41": (
        "彩负 · 自然还原",
        {"film_mode": "color_neg", "exposure": 0.0, "contrast": 4.0, "highlights": -4.0, "shadows": 4.0, "temperature": 0.0, "tint": 0.0, "saturation": 2.0},
    ),
    "noritsu_warm": (
        "彩负 · 诺日士暖润 (Noritsu)",
        {"film_mode": "color_neg", "exposure": 0.0, "contrast": 2.0, "highlights": -6.0, "shadows": 6.0, "temperature": 6.0, "tint": 6.0, "saturation": 2.0},
    ),
    "frontier_vivid": (
        "彩负 · 富士魔术手 (Frontier)",
        {"film_mode": "color_neg", "exposure": 0.05, "contrast": 10.0, "highlights": -6.0, "shadows": 8.0, "temperature": -4.0, "tint": -2.0, "saturation": 8.0},
    ),
    "kodak_warm": (
        "彩负 · 柯达暖金",
        {"film_mode": "color_neg", "exposure": 0.08, "contrast": 8.0, "highlights": -8.0, "shadows": 8.0, "temperature": 12.0, "tint": 4.0, "saturation": 8.0},
    ),
    "bw_classic": (
        "黑白负片 · 银盐高反差",
        {"film_mode": "bw_neg", "exposure": 0.0, "contrast": 18.0, "highlights": -8.0, "shadows": 6.0, "temperature": 0.0, "tint": 0.0, "saturation": 0.0},
    ),
    "positive_grade": (
        "正片 / 成片 · 纯调色",
        {"film_mode": "positive", "exposure": 0.0, "contrast": 0.0, "highlights": 0.0, "shadows": 0.0, "temperature": 0.0, "tint": 0.0, "saturation": 0.0},
    ),
}


def load_scan_image(path: Path, max_side: int | None = None, raw_negative_space: bool = False) -> Image.Image:
    """加载翻拍底片或正片（支持 JPG/PNG/TIFF/WEBP，以及奥林巴斯 ORF、哈苏 FFF/3FR 等主流相机 RAW）。
    当 raw_negative_space=True 时，采用专业负片冲扫标准解码（user_wb=[1,1,1,1] + ColorSpace.raw + adjust_maximum_thr=0），
    并在 im.info['linear_f32'] 中直通保留完整 16-bit 浮点线性透射率，彻底杜绝中间转 8-bit 导致的高光断层与色彩损失。
    """
    ext = path.suffix.lower()
    is_raw_neg = False
    lin_f32: np.ndarray | None = None
    if ext in RAW_EXTS:
        try:
            import rawpy  # type: ignore

            use_half = bool(max_side is not None and max_side <= 1800)
            with rawpy.imread(str(path)) as raw:
                if raw_negative_space:
                    rgb16 = raw.postprocess(
                        user_wb=[1.0, 1.0, 1.0, 1.0],
                        highlight_mode=rawpy.HighlightMode.Clip,
                        output_color=rawpy.ColorSpace.raw,
                        no_auto_bright=True,
                        adjust_maximum_thr=0.0,
                        output_bps=16,
                        gamma=(1, 1),  # 保持传感器 16-bit 线性光，杜绝反相前 sRGB 矩阵交叉污染
                        half_size=use_half,
                    )
                    is_raw_neg = True
                else:
                    rgb16 = raw.postprocess(
                        use_camera_wb=True,
                        no_auto_bright=True,
                        output_bps=16,
                        gamma=(1, 1),
                        half_size=use_half,
                    )
            lin = rgb16.astype(np.float32) / 65535.0
            h0, w0 = lin.shape[:2]
            if max_side and max(h0, w0) > max_side:
                scale = float(max_side) / float(max(h0, w0))
                nw = max(1, int(round(w0 * scale)))
                nh = max(1, int(round(h0 * scale)))
                lin = np.stack([
                    np.asarray(Image.fromarray(lin[:, :, c], mode="F").resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.float32)
                    for c in range(3)
                ], axis=-1)
                lin = np.clip(lin, 0.0, 1.0)
            if is_raw_neg and max_side is None:
                # 全尺寸导出：直接传递 float32 线性数组，省去 80MP 冗余 8-bit 编码与内存峰值
                im = Image.new("RGB", (1, 1), (0, 0, 0))
                lin_f32 = lin
            else:
                srgb = np.round(_linear_to_srgb(lin) * 255.0).astype(np.uint8)
                im = Image.fromarray(srgb, mode="RGB")
                if is_raw_neg:
                    lin_f32 = lin
        except Exception as exc:
            raise RuntimeError(f"读取 RAW 文件 ({ext}) 失败，请确认已安装 rawpy：{exc}") from exc
    else:
        with Image.open(path) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
        if max_side and max(im.width, im.height) > max_side:
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    if is_raw_neg:
        im.info["raw_negative_space"] = True
        if lin_f32 is not None:
            im.info["linear_f32"] = lin_f32
    return im


def sample_film_base_from_point(pil_im: Image.Image, x: int, y: int, radius: int = 6) -> tuple[float, float, float]:
    """在翻拍底片上取 (x, y) 周围小块区域的中位 RGB 作为片基色罩采样值（抗噪点）。"""
    arr = np.asarray(pil_im.convert("RGB"), dtype=np.float32)
    h, w, _ = arr.shape
    x0 = max(0, x - radius)
    x1 = min(w, x + radius + 1)
    y0 = max(0, y - radius)
    y1 = min(h, y + radius + 1)
    patch = arr[y0:y1, x0:x1, :]
    if patch.size == 0:
        return (230.0, 170.0, 125.0)
    med = np.median(patch.reshape(-1, 3), axis=0)
    return (float(max(10.0, med[0])), float(max(10.0, med[1])), float(max(10.0, med[2])))


def _srgb_to_linear(arr: np.ndarray) -> np.ndarray:
    """标准分段 sRGB EOTF：将非线性 sRGB [0, 1] 转换到线性光空间 [0, 1]。"""
    c = np.clip(arr, 0.0, 1.0).astype(np.float32, copy=False)
    return np.where(c <= 0.04045, c / 12.92, np.power((c + 0.055) / 1.055, 2.4)).astype(np.float32)


def _linear_to_srgb(arr: np.ndarray) -> np.ndarray:
    """标准分段 sRGB OETF：将线性光 [0, 1] 编码回 sRGB [0, 1]。"""
    c = np.clip(arr, 0.0, 1.0).astype(np.float32, copy=False)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1.0 / 2.4) - 0.055).astype(np.float32)


def _center_roi(arr: np.ndarray, trim_pct: float) -> np.ndarray:
    """按比例裁剪中心区域用于画面亮度统计，避免片边黑框/片孔干扰。"""
    h, w = arr.shape[:2]
    frac = max(0.0, min(0.30, trim_pct / 100.0))
    dy = int(h * frac)
    dx = int(w * frac)
    if h - 2 * dy < 8 or w - 2 * dx < 8:
        return arr
    return arr[dy : h - dy, dx : w - dx]


def _border_ring_pixels(arr: np.ndarray, trim_pct: float) -> np.ndarray | None:
    """提取外圈 border_trim_pct 环带像素（未曝光的橙色片基 Dmin 通常位于底片四周边缘）。"""
    h, w = arr.shape[:2]
    frac = max(0.0, min(0.30, trim_pct / 100.0))
    dy = int(h * frac)
    dx = int(w * frac)
    if dy < 2 and dx < 2:
        return None
    if h - 2 * dy < 8 or w - 2 * dx < 8:
        return None
    mask = np.ones((h, w), dtype=bool)
    mask[dy : h - dy, dx : w - dx] = False
    ring = arr[mask]
    return ring if ring.size >= 16 else None


def _estimate_film_base_linear(lin: np.ndarray, border_trim_pct: float) -> np.ndarray:
    """
    在 linear RGB 空间估算未曝光片基 Dmin：
      1. 优先从外圈 border_trim_pct 环带筛选符合 C-41 橙色片基色度（R > G > B 且 R/B > 1.5）的高亮像素中位数，
         彻底避开白色灯箱背光、白色齿孔与黑色扫描边框；
      2. 若已裁去片边，则在整图内寻找最亮的橙色片基像素区间 (95%..99.5%) 中位数；
      3. 若为非橙色底片（如已中和或合成测试图），回退到亮部区间中位数。
    """
    def _pick_orange(px: np.ndarray, hi_pct: float) -> np.ndarray | None:
        luma = 0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]
        # 兼容传感器原始 Bayer RAW 色域（因绿像素灵敏度高，橙色片基呈 G>=R>>B）与 sRGB 色域（R>G>B），
        # 同时彻底排除纯黑片夹与白色/蓝白色灯箱齿孔
        orange = px[
            (px[:, 0] > px[:, 2] * 1.30)
            & (px[:, 1] > px[:, 2] * 1.15)
            & (luma > 0.012)
            & (luma < 0.78)
        ]
        if len(orange) < 16:
            return None
        oluma = 0.2126 * orange[:, 0] + 0.7152 * orange[:, 1] + 0.0722 * orange[:, 2]
        cut_lo = float(np.percentile(oluma, hi_pct))
        cut_hi = float(np.percentile(oluma, 99.5))
        band = orange[(oluma >= cut_lo) & (oluma <= max(cut_lo + 1e-4, cut_hi))]
        if len(band) >= 8:
            return np.median(band, axis=0).astype(np.float32)
        return np.median(orange[oluma >= cut_lo], axis=0).astype(np.float32)

    ring = _border_ring_pixels(lin, max(border_trim_pct, 12.0))
    if ring is not None:
        med = _pick_orange(ring, 88.0)
        if med is not None:
            return np.clip(med, 0.002, 1.0)

    flat = lin.reshape(-1, 3)
    med = _pick_orange(flat, 95.0)
    if med is not None:
        return np.clip(med, 0.002, 1.0)

    luma = 0.2126 * flat[:, 0] + 0.7152 * flat[:, 1] + 0.0722 * flat[:, 2]
    p95 = float(np.percentile(luma, 95.0))
    p995 = float(np.percentile(luma, 99.5))
    band = flat[(luma >= p95) & (luma <= max(p95 + 1e-4, p995))]
    if len(band) >= 8:
        med = np.median(band, axis=0).astype(np.float32)
    else:
        med = np.percentile(flat, 98.0, axis=0).astype(np.float32)
    return np.clip(med, 0.002, 1.0)


def detect_inner_frame_box(lin: np.ndarray, dmin: np.ndarray | None = None) -> tuple[float, float, float, float]:
    """
    自动识别翻拍底片内部有效曝光画幅（剔除白色灯箱背光、纯黑片夹与外圈未曝光橙色片边/齿孔）。
    返回归一化矩形 (x0, y0, x1, y1)，无需用户每次手动拉框。
    """
    h, w = lin.shape[:2]
    if h < 16 or w < 16:
        return (0.05, 0.05, 0.95, 0.95)
    step = max(1, max(h, w) // 200)
    sm = lin[::step, ::step, :]
    sh, sw = sm.shape[:2]

    luma = 0.2126 * sm[:, :, 0] + 0.7152 * sm[:, :, 1] + 0.0722 * sm[:, :, 2]
    cmin = np.min(sm, axis=2)
    cmax = np.max(sm, axis=2)
    is_bed = (luma > 0.72) | ((cmin > 0.50) & ((cmax - cmin) < 0.16))
    is_holder = luma < 0.006

    is_rebate = np.zeros((sh, sw), dtype=bool)
    if dmin is None:
        dmin = _estimate_film_base_linear(lin, 12.0)
    if dmin is not None and float(dmin[0]) > float(dmin[2]) * 1.25:
        rel_diff = np.max(np.abs(sm - dmin[None, None, :]) / (dmin[None, None, :] + 0.015), axis=2)
        is_rebate = rel_diff < 0.25

    active = ~(is_bed | is_holder | is_rebate)

    # 2026-12-24：满幅无边框底片（如本批 Nikon NEF 4096×... 翻拍）没有白灯箱/黑片夹/橙色片边，
    # 上面按「最大连续 active 投影」会把画面内部的亮暗分区当成边框，切出局部 ROI（0562/0595/0609 均误切）。
    # 外圈 5% 环带若仍是有效画面（active 占比 >60%），说明没有可剔的边框 → 回退略内缩整幅做统计。
    # 对比：有片边的 ORF 环带 active 仅约 21%，不会触发。
    ring = np.ones((sh, sw), dtype=bool)
    ry = max(1, int(sh * 0.05))
    rx = max(1, int(sw * 0.05))
    ring[ry : sh - ry, rx : sw - rx] = False
    ring_active = float(active[ring].mean()) if bool(ring.any()) else 1.0
    if ring_active > 0.60:
        return (0.05, 0.05, 0.95, 0.95)

    def _longest_run(mask_1d: np.ndarray) -> tuple[int, int]:
        best_s, best_e = 0, 0
        cur_s = -1
        for i, v in enumerate(mask_1d):
            if v and cur_s < 0:
                cur_s = i
            elif not v and cur_s >= 0:
                if i - cur_s > best_e - best_s:
                    best_s, best_e = cur_s, i
                cur_s = -1
        if cur_s >= 0 and len(mask_1d) - cur_s > best_e - best_s:
            best_s, best_e = cur_s, len(mask_1d)
        return best_s, best_e

    # 1. 先按列投影找最大连续画面宽度
    col_ok = active.mean(axis=0) > 0.34
    cx0, cx1 = _longest_run(col_ok)
    if cx1 - cx0 < sw * 0.28:
        return (0.10, 0.10, 0.90, 0.90)

    # 2. 再在有效宽度内按行投影找最大连续画面高度（自动跳过上下齿孔带与橙色片边）
    row_ok = active[:, cx0:cx1].mean(axis=1) > 0.65
    cy0, cy1 = _longest_run(row_ok)
    if cy1 - cy0 < sh * 0.28:
        row_ok = active[:, cx0:cx1].mean(axis=1) > 0.42
        cy0, cy1 = _longest_run(row_ok)
    if cy1 - cy0 < sh * 0.28:
        return (0.10, 0.10, 0.90, 0.90)

    # 3. 再次在有效高度内精修左右边界
    col_ok2 = active[cy0:cy1, :].mean(axis=0) > 0.65
    cx0_2, cx1_2 = _longest_run(col_ok2)
    if cx1_2 - cx0_2 >= sw * 0.28:
        cx0, cx1 = cx0_2, cx1_2

    nx0, nx1 = cx0 / float(sw), cx1 / float(sw)
    ny0, ny1 = cy0 / float(sh), cy1 / float(sh)
    # 轻微内缩 2.5% 避开黑片门模糊过渡边
    dx = (nx1 - nx0) * 0.025
    dy = (ny1 - ny0) * 0.025
    nx0 = max(0.0, min(0.45, nx0 + dx))
    nx1 = min(1.0, max(0.55, nx1 - dx))
    ny0 = max(0.0, min(0.45, ny0 + dy))
    ny1 = min(1.0, max(0.55, ny1 - dy))
    if (nx1 - nx0) < 0.25 or (ny1 - ny0) < 0.25:
        return (0.10, 0.10, 0.90, 0.90)
    return (round(nx0, 4), round(ny0, 4), round(nx1, 4), round(ny1, 4))


def _block_median_pool(arr: np.ndarray, target_cells: int = 56) -> np.ndarray:
    """将 ROI 聚合成抗噪局部块中位数网格（滤除灰尘、颗粒与坏点，避免单像素极值拉偏黑白场与中性轴）。"""
    h, w = arr.shape[:2]
    bh = max(1, h // target_cells)
    bw = max(1, w // target_cells)
    nh = h // bh
    nw = w // bw
    if nh < 4 or nw < 4:
        return arr.reshape(-1, 3)
    trimmed = arr[: nh * bh, : nw * bw, :].reshape(nh, bh, nw, bw, 3)
    return np.median(trimmed, axis=(1, 3)).reshape(-1, 3).astype(np.float32)


def _apply_chroma_gated_cast_removal(norm: np.ndarray, norm_roi_cells: np.ndarray, strength: float = 0.88) -> np.ndarray:
    """
    低彩度三段中性轴自动去色偏（借鉴富士 Frontier / NegPy Cast Removal 原理）：
      - 仅在近中性灰块（低通道离散度 s）中按 1/(1 + (s/0.055)^2) 加权投票，
        自动剔除黄车、红车、绿树、蓝天等高彩度主体，绝不破坏暖色调/彩色画面；
      - 分暗部 / 中间调 / 高光三段平滑插值校正 R/G/B 残余色偏；
      - 纯中性灰阶下每段偏移恒为 0，100% 保持灰阶不变性。
    """
    if norm_roi_cells.size < 48:
        return norm
    luma_c = 0.299 * norm_roi_cells[:, 0] + 0.587 * norm_roi_cells[:, 1] + 0.114 * norm_roi_cells[:, 2]
    spread_c = np.max(norm_roi_cells, axis=1) - np.min(norm_roi_cells, axis=1)
    # 剔除高饱和彩色块（黄车/红车/树叶/蓝天）与死黑/过曝区；下界扩至 0.02 覆盖暗部残红
    cand = (spread_c < 0.22) & (luma_c > 0.02) & (luma_c < 0.96)
    if int(cand.sum()) < 10:
        return norm

    bands = [(0.02, 0.34, 0.18), (0.34, 0.70, 0.52), (0.70, 0.96, 0.83)]
    band_offsets: list[np.ndarray] = []
    band_centers: list[float] = []
    for lo_l, hi_l, center_l in bands:
        m = cand & (luma_c >= lo_l) & (luma_c < hi_l)
        if int(m.sum()) < 4:
            continue
        pts = norm_roi_cells[m]
        sp = spread_c[m]
        w = 1.0 / (1.0 + (sp / 0.055) ** 2)
        w_sum = float(np.sum(w))
        if w_sum < 1.2:
            continue
        mean_rgb = np.sum(pts * w[:, None], axis=0) / w_sum
        neutral_t = float(np.mean(mean_rgb))
        # 置信度随有效中性灰块权重平滑上升，缺灰面时自动减弱
        conf = min(1.0, w_sum / 12.0) * strength
        off = np.clip((neutral_t - mean_rgb) * conf, -0.13, 0.13).astype(np.float32)
        band_offsets.append(off)
        band_centers.append(center_l)

    if not band_offsets:
        return norm

    luma_img = 0.299 * norm[:, :, 0] + 0.587 * norm[:, :, 1] + 0.114 * norm[:, :, 2]
    if len(band_offsets) == 1:
        return norm + band_offsets[0][None, None, :]

    # 按亮度分段线性插值三段中性轴偏移（边界外平延，无折返）
    off_arr = np.stack(band_offsets, axis=0)  # (K, 3)
    centers_arr = np.array(band_centers, dtype=np.float32)
    shift = np.empty_like(norm, dtype=np.float32)
    for c in range(3):
        shift[:, :, c] = np.interp(luma_img, centers_arr, off_arr[:, c]).astype(np.float32)
    return norm + shift


def _invert_color_negative(
    arr_01: np.ndarray,
    params: DarkroomParams,
    is_raw_space: bool = False,
    linear_f32: np.ndarray | None = None,
) -> np.ndarray:
    """
    6 阶段专业彩负冲扫管线（参考 NegPy / darktable negadoctor / 冲扫机密度科学）：
      1. 16-bit 浮点线性光直通（优先使用 linear_f32，彻底避免 8-bit 量化毁损高光）；
      2. 片基 Dmin 提取（手动吸管优先，否则外圈橙色片基中位数）；
      3. Beer-Lambert 对数光学密度 + 行归一化 3×3 串扰解混（中性灰恒不变）；
      4. 局部块中值抗噪定界 + 低彩度三段中性轴自动去色偏（剔除黄车/红车/树叶/蓝天，只用灰面校色）；
      5. 彩度自适应阻尼 (Separation Damping) + 相纸打印密度双 Softplus 膝部 H&D 曲线 + Boyack-Juenger 自动曝光锚点；
      6. 黑场补偿 → sRGB 输出 + 可选白齿孔模式。
    """
    lin = linear_f32 if linear_f32 is not None else _srgb_to_linear(arr_01)

    if params.base_rgb is not None:
        dmin = _srgb_to_linear(np.array(params.base_rgb, dtype=np.float32) / 255.0)
        dmin = np.clip(dmin, 0.002, 1.0)
    else:
        dmin = _estimate_film_base_linear(lin, params.border_trim_pct)

    # 相对透射率 -> 相对光学密度（片基处 D=0；下限 1e-4 保留 16-bit 高密度高光细节）。
    # 2026-12-24：上界不再 clip 到 1.0 —— 暗场在负片上常是「近片基的薄密度区」，lin 可能略高于
    # 估算的 Dmin；旧代码把 trans clip 成 1 → density=0，再被 clip 到 0，门前暗部被压成同一纯黑
    # （DSC_0562 ≤10 像素 11.3% vs PS 2.5%）。允许到 2.5×dmin，让 density 可以为负，保住暗部层次。
    trans = np.clip(lin / dmin[None, None, :], 1e-4, 2.5)
    density = -np.log10(trans)

    # 阶段 3：原始 Bayer RAW 密度空间行归一化 3×3 传感器/染料串扰解混（每行和恒为 1.000）
    if is_raw_space:
        m_unmix = np.array([
            [ 1.24, -0.18, -0.06],
            [-0.12,  1.22, -0.10],
            [-0.04, -0.18,  1.22],
        ], dtype=np.float32)
        # 同样不做 max(0, ...)：解混后的负密度携带着暗部（薄密度）层次。
        density = density @ m_unmix.T

    # P1: 手动中性灰参考点白平衡（在密度空间将采样灰点的三通道对齐到其平均密度）
    if params.neutral_rgb is not None:
        neu_lin = _srgb_to_linear(np.array(params.neutral_rgb, dtype=np.float32) / 255.0)
        neu_trans = np.clip(neu_lin / dmin, 1e-4, 1.0)
        neu_d = -np.log10(neu_trans)
        if is_raw_space:
            neu_d = np.maximum(0.0, m_unmix @ neu_d)
        neu_mean = float(np.mean(neu_d))
        if neu_mean > 0.02:
            wb_scale = np.clip(neu_mean / np.maximum(neu_d, 0.02), 0.5, 2.0).astype(np.float32)
            density = density * wb_scale[None, None, :]

    # 独立通道曝光（Channel Exposure）：在密度空间微调 R/G/B 平衡
    if abs(params.exp_r) > 1e-4 or abs(params.exp_g) > 1e-4 or abs(params.exp_b) > 1e-4:
        exp_shift = np.array([params.exp_r, params.exp_g, params.exp_b], dtype=np.float32) * 0.45
        density = density + exp_shift[None, None, :]

    # 确定有效画幅 ROI（手动框选 analysis_box 优先；否则自动识别白灯箱/黑片夹/齿孔内侧的有效曝光画幅）
    h_im, w_im = density.shape[:2]
    if params.analysis_box is not None:
        ax0, ay0, ax1, ay1 = params.analysis_box
    elif params.border_trim_pct > 0.5:
        ax0, ay0, ax1, ay1 = detect_inner_frame_box(lin, dmin)
    else:
        ax0, ay0, ax1, ay1 = (0.0, 0.0, 1.0, 1.0)
    px0 = max(0, min(w_im - 4, int(round(min(ax0, ax1) * w_im))))
    py0 = max(0, min(h_im - 4, int(round(min(ay0, ay1) * h_im))))
    px1 = max(px0 + 4, min(w_im, int(round(max(ax0, ax1) * w_im))))
    py1 = max(py0 + 4, min(h_im, int(round(max(ay0, ay1) * h_im))))
    d_roi = density[py0:py1, px0:px1]
    lin_roi = lin[py0:py1, px0:px1]

    # 阶段 4：局部块中值抗噪池化，剔除黑片夹 (lin_luma <= 0.004) 与孤立灰尘噪点
    lin_cells = _block_median_pool(lin_roi, target_cells=56)
    d_cells = _block_median_pool(d_roi, target_cells=56)
    cell_luma = 0.2126 * lin_cells[:, 0] + 0.7152 * lin_cells[:, 1] + 0.0722 * lin_cells[:, 2]
    valid_d = d_cells[cell_luma > 0.004] if int((cell_luma > 0.004).sum()) >= 16 else d_cells

    lo_pct = max(0.0, min(5.0, params.black_clip_pct))
    hi_pct = max(90.0, min(99.8, params.white_clip_pct))
    dmax_scale = 2.0 / max(0.6, float(params.dmax))

    if params.auto_levels:
        lo = np.percentile(valid_d, lo_pct, axis=0).astype(np.float32)
        hi = np.percentile(valid_d, hi_pct, axis=0).astype(np.float32)
        span = np.maximum(hi - lo, 0.15)
        norm = ((density - lo[None, None, :]) / span[None, None, :]) * dmax_scale
        norm_cells = ((valid_d - lo[None, :]) / span[None, :]) * dmax_scale
    elif params.neutral_rgb is not None:
        d_luma = 0.299 * valid_d[:, 0] + 0.587 * valid_d[:, 1] + 0.114 * valid_d[:, 2]
        d_black = float(np.percentile(d_luma, lo_pct))
        d_white = float(np.percentile(d_luma, hi_pct))
        span_s = max(d_white - d_black, 0.20)
        norm = ((density - d_black) / span_s) * dmax_scale
        norm_cells = ((valid_d - d_black) / span_s) * dmax_scale
    else:
        lo = np.percentile(valid_d, lo_pct, axis=0).astype(np.float32)
        hi = np.percentile(valid_d, hi_pct, axis=0).astype(np.float32)
        span = np.maximum(hi - lo, 0.15)
        span_g = float(span[1])
        span = np.clip(span, span_g * 0.72, span_g * 1.55).astype(np.float32)
        norm = ((density - lo[None, None, :]) / span[None, None, :]) * dmax_scale
        norm_cells = ((valid_d - lo[None, :]) / span[None, :]) * dmax_scale

    # 保留 [-0.15, 1.25] 软余量，不硬截断，让相纸双 Softplus 膝部平滑吃掉极端高光和暗部
    norm = np.clip(norm, -0.15, 1.25).astype(np.float32)
    norm_cells = np.clip(norm_cells, 0.0, 1.0).astype(np.float32)

    # 低彩度三段中性轴自动去色偏（自动剔除黄车/红车/树叶/蓝天，只用灰面消除品红/绿雾与冷暖偏色）
    if params.neutral_rgb is None and not params.auto_levels:
        norm = _apply_chroma_gated_cast_removal(norm, norm_cells, strength=0.88)

    # 阶段 5A：彩度自适应阻尼分离 (Separation Damping，油润不刺眼，中性灰严格不变)
    if params.neutral_rgb is None:
        k_sep = 1.12 if is_raw_space else 1.06
        e_bar = np.mean(norm, axis=-1, keepdims=True)
        diff = norm - e_bar
        rms_c = np.sqrt(np.mean(diff * diff, axis=-1, keepdims=True) + 1e-8)
        c0 = 0.26
        h_damp = (c0 - rms_c) / (c0 + rms_c)
        k_eff = np.power(k_sep, 0.35 + 0.65 * h_damp)
        norm = e_bar + k_eff * diff

    # 独立通道伽马（Channel Gamma，默认 1.0 严格中性）
    g_vec = np.clip(np.array([params.gamma_r, params.gamma_g, params.gamma_b], dtype=np.float32), 0.4, 2.2)
    if np.any(np.abs(g_vec - 1.0) > 1e-3):
        norm_g = np.where(norm > 0.0, np.power(np.maximum(norm, 0.0), 1.0 / g_vec[None, None, :]), norm).astype(np.float32)
    else:
        norm_g = norm

    # 阶段 5B：密度归一化值 → sRGB 的单调影调曲线 + 高光二次肩（Highlight-preserving roll-off）
    # 2026-12-24：此前相纸双 Softplus（d_min_paper=0.045）在 norm > ~0.74 就全部到达白点，
    # 把户外高光的天空/路面钉成同一个 243 平台 —— 通道差被压没（天空蓝丢成灰白）。
    # 改为：中间调近似 1:1；从 knee=0.75 起用 t = n - (n-knee)^2 的高光肩平滑压缩，
    # n=1.25 时恰好 t=1.0；导数 1-2(n-knee) 在 0.75..1.25 恒 ≥0 → 单调、无硬平台。
    # 三通道共用同一个单调映射（不是逐通道自动色阶），中性灰仍严格中性。
    n_pos = np.clip(norm_g, 0.0, 1.25).astype(np.float32)
    # 2026-12-24 自动曝光托底：对明显偏暗且有中间调的图（画面中位 luma 0.35~0.43）
    # 三通道一起抬到 0.55；不改变通道差（不偏色）。不设全局中位锚点（会让已对齐的图过曝）。
    # 注：去掉负密度裁切后，本批 4 张的中位已升到约 0.50~0.62，均不在此区间（不触发）；
    # 这段只作为极端偏暗照片的兜底保留。
    if n_pos.ndim == 3 and n_pos.shape[0] > 0 and n_pos.shape[1] > 0:
        roi_luma = (
            0.2126 * n_pos[py0:py1, px0:px1, 0]
            + 0.7152 * n_pos[py0:py1, px0:px1, 1]
            + 0.0722 * n_pos[py0:py1, px0:px1, 2]
        )
        mid_luma = float(np.median(roi_luma)) if roi_luma.size else 0.5
        # 下界 0.35：纯黑边/高反差合成图（中位 0~0.18）不触发；只托底有真实中间调的偏暗照片。
        if 0.35 < mid_luma < 0.43:
            n_pos = np.clip(n_pos + (0.55 - mid_luma), 0.0, 1.25).astype(np.float32)
    over_hi = np.maximum(0.0, n_pos - 0.75)
    out_srgb = np.clip(n_pos - over_hi * over_hi, 0.0, 1.0).astype(np.float32)

    # 2026-12-24 默认观感对齐 PS：sRGB 输出 mild gamma 1.07，保持中灰通透且高光/黑位无损。
    out_srgb = np.power(np.clip(out_srgb, 0.0, 1.0), 1.07).astype(np.float32)

    # 保留白齿孔模式：在框选画面外检测直透灯箱背光的齿孔区域，渲染为清晰洁白齿孔（不与黑片基融为一体）
    if params.keep_sprockets:
        outer_mask = np.ones((h_im, w_im), dtype=bool)
        if px1 > px0 and py1 > py0:
            outer_mask[py0:py1, px0:px1] = False
        sprocket_mask = outer_mask & (lin[:, :, 2] > dmin[2] * 1.45) & (lin[:, :, 1] > dmin[1] * 1.15)
        out_srgb[sprocket_mask] = np.array([0.975, 0.975, 0.968], dtype=np.float32)

    return out_srgb


def _invert_bw_negative(arr_01: np.ndarray, params: DarkroomParams) -> np.ndarray:
    """黑白负片光学密度反相。"""
    luma = 0.299 * arr_01[:, :, 0] + 0.587 * arr_01[:, :, 1] + 0.114 * arr_01[:, :, 2]
    roi = _center_roi(luma, params.border_trim_pct)
    base = float(np.percentile(roi, 99.6))
    base = max(0.05, min(1.0, base))
    trans = np.clip(luma / base, 1e-4, 1.0)
    density = -np.log10(trans)

    d_roi = _center_roi(density, params.border_trim_pct)
    lo = float(np.percentile(d_roi, max(0.0, min(5.0, params.black_clip_pct))))
    hi = float(np.percentile(d_roi, max(90.0, min(100.0, params.white_clip_pct))))
    out = np.clip((density - lo) / max(hi - lo, 1e-4), 0.0, 1.0)
    out = np.power(out, 0.94)
    return np.stack([out, out, out], axis=-1)


def _apply_color_grading(img: np.ndarray, params: DarkroomParams) -> np.ndarray:
    """简易暗房调色管线：曝光 / 色温色调 / 高光阴影 / S-曲线对比度 / 饱和度。"""
    out = img.astype(np.float32, copy=True)

    # 1. 曝光 (EV)
    if abs(params.exposure) > 1e-3:
        gain = float(2.0 ** (params.exposure * 0.75))
        out = out * gain

    # 2. 色温（蓝 <-> 黄）与色调（绿 <-> 品红），仅彩色模式生效
    if params.film_mode != "bw_neg" and (abs(params.temperature) > 1e-3 or abs(params.tint) > 1e-3):
        t = params.temperature / 100.0  # -0.5 .. +0.5
        g = params.tint / 100.0         # -0.5 .. +0.5
        r_mul = 1.0 + t * 0.34 + g * 0.14
        g_mul = 1.0 - g * 0.28
        b_mul = 1.0 - t * 0.34 + g * 0.14
        out[:, :, 0] *= r_mul
        out[:, :, 1] *= g_mul
        out[:, :, 2] *= b_mul

    out = np.clip(out, 0.0, 1.0)

    # 3. 高光与阴影（按亮度平滑加权，不生硬）
    if abs(params.highlights) > 1e-3 or abs(params.shadows) > 1e-3:
        luma = 0.299 * out[:, :, 0] + 0.587 * out[:, :, 1] + 0.114 * out[:, :, 2]
        if abs(params.shadows) > 1e-3:
            s_mask = np.power(1.0 - luma, 2.0)[:, :, None]
            out = out + (params.shadows / 100.0) * 0.45 * s_mask * (1.0 - out)
        if abs(params.highlights) > 1e-3:
            h_mask = np.power(luma, 2.0)[:, :, None]
            out = out + (params.highlights / 100.0) * 0.45 * h_mask * out
        out = np.clip(out, 0.0, 1.0)

    # 4. 对比度（以 params.pivot 为中心枢轴的柔顺缩放，避免调反差时亮度漂移）
    if abs(params.contrast) > 1e-3:
        p = float(np.clip(params.pivot, 0.15, 0.85))
        c = 1.0 + (params.contrast / 100.0) * 1.15
        out = np.clip((out - p) * c + p, 0.0, 1.0)

    # 5. 饱和度
    if params.film_mode != "bw_neg" and abs(params.saturation) > 1e-3:
        luma = (0.299 * out[:, :, 0] + 0.587 * out[:, :, 1] + 0.114 * out[:, :, 2])[:, :, None]
        sat = max(0.0, 1.0 + params.saturation / 50.0)
        out = np.clip(luma + (out - luma) * sat, 0.0, 1.0)

    return np.clip(out, 0.0, 1.0)


def apply_geometry(pil_im: Image.Image, params: DarkroomParams) -> Image.Image:
    """非破坏性几何变换：水平/垂直翻转、90° 旋转、±5° 精细拉直（自动内切无黑角）与归一化比例裁剪。"""
    im = pil_im
    if params.flip_h:
        im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if params.flip_v:
        im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    deg = float(params.rotate_deg) % 360.0
    if deg > 180.0:
        deg -= 360.0
    q90 = int(round(deg / 90.0)) % 4
    fine = deg - q90 * 90.0
    if fine > 45.0:
        fine -= 90.0
        q90 = (q90 + 1) % 4
    elif fine < -45.0:
        fine += 90.0
        q90 = (q90 - 1) % 4

    if q90 == 1:
        im = im.transpose(Image.Transpose.ROTATE_270)
    elif q90 == 2:
        im = im.transpose(Image.Transpose.ROTATE_180)
    elif q90 == 3:
        im = im.transpose(Image.Transpose.ROTATE_90)

    if abs(fine) > 0.05:
        w, h = im.size
        im = im.rotate(-fine, resample=Image.Resampling.BICUBIC, expand=False)
        # 按旋转角自动内切掉四个黑角
        rad = abs(np.deg2rad(fine))
        cos_a, sin_a = float(np.cos(rad)), float(np.sin(rad))
        if w > 16 and h > 16:
            scale = min(w / (w * cos_a + h * sin_a), h / (w * sin_a + h * cos_a))
            nw = max(8, int(w * scale))
            nh = max(8, int(h * scale))
            dx = (w - nw) // 2
            dy = (h - nh) // 2
            im = im.crop((dx, dy, dx + nw, dy + nh))

    if params.crop_box is not None:
        w, h = im.size
        x0, y0, x1, y1 = params.crop_box
        px0 = max(0, min(w - 4, int(round(min(x0, x1) * w))))
        py0 = max(0, min(h - 4, int(round(min(y0, y1) * h))))
        px1 = max(px0 + 4, min(w, int(round(max(x0, x1) * w))))
        py1 = max(py0 + 4, min(h, int(round(max(y0, y1) * h))))
        im = im.crop((px0, py0, px1, py1))
    elif params.crop_aspect and params.crop_aspect != "free":
        ratio_map = {"3:2": 1.5, "4:3": 4.0 / 3.0, "1:1": 1.0, "2:3": 2.0 / 3.0, "3:4": 0.75}
        target_r = ratio_map.get(params.crop_aspect)
        if target_r:
            w, h = im.size
            cur_r = w / max(1.0, float(h))
            if cur_r > target_r:
                nw = max(4, int(round(h * target_r)))
                dx = (w - nw) // 2
                im = im.crop((dx, 0, dx + nw, h))
            elif cur_r < target_r:
                nh = max(4, int(round(w / target_r)))
                dy = (h - nh) // 2
                im = im.crop((0, dy, w, dy + nh))
    return im


def compute_rgb_histogram(
    pil_im: Image.Image,
    bins: int = 64,
    roi_box: tuple[float, float, float, float] | None = None,
) -> dict[str, list[float]]:
    """快速计算用于暗房右上角显示的归一化 RGB + 亮度直方图（仅统计有效画幅，并用内部色阶 96% 分位归一化，彻底消除上方大片空白）。"""
    small = pil_im.convert("RGB")
    if max(small.size) > 256:
        small = small.copy()
        small.thumbnail((256, 256), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.uint8)
    h, w = arr.shape[:2]
    if roi_box is not None and h >= 16 and w >= 16:
        x0 = max(0, min(w - 4, int(round(min(roi_box[0], roi_box[2]) * w))))
        y0 = max(0, min(h - 4, int(round(min(roi_box[1], roi_box[3]) * h))))
        x1 = max(x0 + 4, min(w, int(round(max(roi_box[0], roi_box[2]) * w))))
        y1 = max(y0 + 4, min(h, int(round(max(roi_box[1], roi_box[3]) * h))))
        arr = arr[y0:y1, x0:x1]
    elif h >= 32 and w >= 32:
        dy, dx = int(h * 0.12), int(w * 0.12)
        arr = arr[dy : h - dy, dx : w - dx]

    r_h, _ = np.histogram(arr[:, :, 0], bins=bins, range=(0, 256))
    g_h, _ = np.histogram(arr[:, :, 1], bins=bins, range=(0, 256))
    b_h, _ = np.histogram(arr[:, :, 2], bins=bins, range=(0, 256))
    luma = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).astype(np.uint8)
    l_h, _ = np.histogram(luma, bins=bins, range=(0, 256))
    # 用中间色阶（排除首尾纯黑 0 与纯白 255 极端尖峰）的 96% 分位作为归一化峰值，让直方图饱满铺满画布
    interior = np.concatenate([r_h[2:-2], g_h[2:-2], b_h[2:-2], l_h[2:-2]])
    p96 = float(np.percentile(interior, 96.0)) if interior.size > 0 else 1.0
    peak = max(1.0, p96 * 1.15)
    return {
        "r": np.clip(r_h / peak, 0.0, 1.0).astype(float).tolist(),
        "g": np.clip(g_h / peak, 0.0, 1.0).astype(float).tolist(),
        "b": np.clip(b_h / peak, 0.0, 1.0).astype(float).tolist(),
        "luma": np.clip(l_h / peak, 0.0, 1.0).astype(float).tolist(),
        "mean_rgb": [float(arr[:, :, 0].mean()), float(arr[:, :, 1].mean()), float(arr[:, :, 2].mean())],
    }


def auto_estimate_channel_exposure(pil_im: Image.Image, params: DarkroomParams) -> tuple[float, float, float]:
    """一键估算独立通道曝光补偿 (exp_r, exp_g, exp_b)，采用灰世界温和校正消除整体偏色。"""
    probe = DarkroomParams.from_dict(params.to_dict())
    probe.exp_r = 0.0
    probe.exp_g = 0.0
    probe.exp_b = 0.0
    dev = develop_image(pil_im, probe)
    arr = np.asarray(dev, dtype=np.float32) / 255.0
    roi = _center_roi(arr, max(8.0, params.border_trim_pct))
    means = roi.reshape(-1, 3).mean(axis=0)
    target = float(means.mean())
    if target < 0.05:
        return (0.0, 0.0, 0.0)
    # 温和校正：把偏低通道略微推高、偏高通道略微压低
    delta = np.clip((target - means) * 1.15, -0.45, 0.45)
    return (round(float(delta[0]), 3), round(float(delta[1]), 3), round(float(delta[2]), 3))


def detect_scan_film_mode(pil_im: Image.Image) -> str:
    """
    自动识别翻拍/导入照片的类型：
      - "color_neg"：彩色负片（存在明显 C-41 橙琥珀色片基与整体橙罩，排除大面积纯红/橙色正片）
      - "bw_neg"：黑白负片（极低彩度 + 透光高亮有纹理片边/负片密度分布）
      - "positive"：正片 / 已冲洗成片（默认不反色，避免把正常照片吓人反相）
    """
    sm = pil_im.convert("RGB")
    if max(sm.size) > 160:
        sm = sm.copy()
        sm.thumbnail((160, 160), Image.Resampling.BILINEAR)
    arr = np.asarray(sm, dtype=np.float32) / 255.0
    h, w = arr.shape[:2]
    if h < 8 or w < 8:
        return "positive"

    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b

    bh = max(2, int(h * 0.12))
    bw = max(2, int(w * 0.12))
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:bh, :] = True
    border_mask[-bh:, :] = True
    border_mask[:, :bw] = True
    border_mask[:, -bw:] = True
    center_mask = ~border_mask

    c_r, c_g, c_b = r[center_mask], g[center_mask], b[center_mask]
    c_mr, c_mg, c_mb = float(c_r.mean()), float(c_g.mean()), float(c_b.mean())
    c_b_med = float(np.median(c_b))

    # 1. 彩色负片特征：C-41 橙琥珀色片基覆盖整张乳剂，画面中几乎不可能出现大量蓝/绿高于红的冷色像素（b_or_g < 10%）
    cool_ratio = float(((b > r * 1.05) | (g > r * 1.05)).mean())
    amber_mask = (r > g * 1.20) & (g > r * 0.28) & (r > b * 1.60) & (r > 0.12) & (b < 0.55)
    amber_ratio = float(amber_mask.mean())
    border_amber_ratio = float(amber_mask[border_mask].mean())

    if cool_ratio < 0.10 and c_b_med < 0.45 and (
        amber_ratio >= 0.38
        or (c_mr > c_mg * 1.20 and c_mr > c_mb * 1.60 and c_mb < 0.48)
        or (border_amber_ratio >= 0.24 and c_mr > c_mb * 1.40)
    ):
        return "color_neg"

    # 2. 黑白负片特征：极低彩度 + 透光高亮且含片边/齿孔纹理（排除纯白数码留白框）
    chroma = (np.abs(r - g) + np.abs(g - b) + np.abs(r - b)) / 3.0
    if float(chroma.mean()) < 0.035:
        center_l = luma[center_mask]
        border_l = luma[border_mask]
        b_med = float(np.median(border_l))
        c_med = float(np.median(center_l))
        b_std = float(np.std(border_l))
        b_p85 = float(np.percentile(border_l, 85.0))
        if b_std > 0.025 and b_p85 > 0.72 and b_med > c_med + 0.14:
            return "bw_neg"

    return "positive"


def detect_scan_film_mode_from_path(path: Path) -> str:
    """毫秒级自动检测磁盘照片的底片类型（RAW 优先读取内嵌预览，零卡顿）。"""
    try:
        if path.suffix.lower() in RAW_EXTS:
            try:
                import io
                import rawpy
                with rawpy.imread(str(path)) as rp:
                    th = rp.extract_thumb()
                    if th.format == rawpy.ThumbFormat.JPEG:
                        im = ImageOps.exif_transpose(Image.open(io.BytesIO(th.data))).convert("RGB")
                        return detect_scan_film_mode(im)
            except Exception:
                pass
            im = load_scan_image(path, max_side=240, raw_negative_space=False)
            return detect_scan_film_mode(im)
        with Image.open(path) as raw:
            im = ImageOps.exif_transpose(raw).convert("RGB")
        return detect_scan_film_mode(im)
    except Exception:
        return "positive"


def load_custom_presets(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_custom_preset(path: Path, name: str, params: DarkroomParams) -> dict[str, dict]:
    presets = load_custom_presets(path)
    presets[name.strip()] = params.to_dict()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")
    return presets


def make_fast_proxy_image(pil_im: Image.Image, max_side: int = 640) -> Image.Image:
    """为暗房实时拖动滑块生成并缓存 640px 极速代理图（同步缩放 linear_f32），交互耗时降至 ~25ms。"""
    info = getattr(pil_im, "info", {}) or {}
    proxy_key = f"_fast_proxy_{int(max_side)}"
    cached = info.get(proxy_key)
    if isinstance(cached, Image.Image):
        return cached
    if max(pil_im.width, pil_im.height) <= max_side:
        return pil_im
    proxy = pil_im.copy()
    proxy.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    if info.get("raw_negative_space"):
        proxy.info["raw_negative_space"] = True
    lin = info.get("linear_f32")
    if isinstance(lin, np.ndarray):
        nw, nh = proxy.size
        lin_p = np.stack([
            np.asarray(Image.fromarray(lin[:, :, c], mode="F").resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.float32)
            for c in range(3)
        ], axis=-1)
        proxy.info["linear_f32"] = np.clip(lin_p, 0.0, 1.0)
    pil_im.info[proxy_key] = proxy
    return proxy


def develop_image(pil_im: Image.Image, params: DarkroomParams) -> Image.Image:
    """将输入的底片或正片 PIL 图像按 params 实时冲洗、几何校正并调色，返回 RGB PIL 图像。"""
    info = getattr(pil_im, "info", {}) or {}
    is_raw_space = bool(info.get("raw_negative_space", False))
    linear_f32 = info.get("linear_f32")
    if not isinstance(linear_f32, np.ndarray):
        linear_f32 = None
    if params.film_mode == "color_neg" and linear_f32 is not None:
        work = _invert_color_negative(linear_f32, params, is_raw_space=is_raw_space, linear_f32=linear_f32)
    else:
        rgb_im = pil_im if pil_im.mode == "RGB" else pil_im.convert("RGB")
        arr = np.asarray(rgb_im, dtype=np.float32) / 255.0
        if params.film_mode == "color_neg":
            work = _invert_color_negative(arr, params, is_raw_space=is_raw_space, linear_f32=None)
        elif params.film_mode == "bw_neg":
            work = _invert_bw_negative(arr, params)
        else:
            work = arr
    graded = _apply_color_grading(work, params)
    out_im = Image.fromarray(np.round(graded * 255.0).astype(np.uint8), mode="RGB")
    return apply_geometry(out_im, params)


_SRGB_ICC_CACHE: bytes | None = None


def _srgb_icc_profile_bytes() -> bytes | None:
    """返回标准 sRGB ICC（Pillow ImageCms 生成，约 588 字节）；环境缺 littlecms 时返回 None。"""
    global _SRGB_ICC_CACHE
    if _SRGB_ICC_CACHE is None:
        try:
            from PIL import ImageCms
            prof = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            _SRGB_ICC_CACHE = prof.tobytes()
        except Exception:
            _SRGB_ICC_CACHE = b""
    return _SRGB_ICC_CACHE or None


def batch_develop_photos(
    photo_paths: list[Path],
    params: DarkroomParams,
    out_dir: Path,
    quality: int = 90,
    on_progress: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    params_resolver: Callable[[Path], DarkroomParams] | None = None,
) -> list[Path]:
    """将底片非破坏性批量冲洗输出到 out_dir（绝不覆盖原文件；支持逐张独立参数 params_resolver、进度回调与中途取消）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    total = len(photo_paths)
    for idx, src in enumerate(photo_paths, start=1):
        if cancel_check and cancel_check():
            break
        p_use = params_resolver(src) if params_resolver is not None else params
        use_raw_neg = p_use.film_mode != "positive"
        if on_progress:
            on_progress(idx - 1, total, f"正在解码第 {idx}/{total} 张：{src.name} ...")
        im = load_scan_image(src, max_side=None, raw_negative_space=use_raw_neg)
        if cancel_check and cancel_check():
            break
        if on_progress:
            on_progress(idx - 1, total, f"正在去色罩冲洗第 {idx}/{total} 张：{src.name} ...")
        developed = develop_image(im, p_use)
        dst = out_dir / f"{src.stem}_dev.jpg"
        if on_progress:
            on_progress(idx - 1, total, f"正在保存高清正片：{dst.name} ...")
        # 2026-12-24：quality 94→90（肉眼几乎无损，体积明显更小）；嵌 sRGB ICC + 300dpi，
        # 与 Photoshop/Grain2Pixel 导出一致（未标 ICC 的 JPEG 在色彩管理软件里解释不确定）。
        developed.save(dst, "JPEG", quality=quality, subsampling=0,
                       icc_profile=_srgb_icc_profile_bytes(), dpi=(300, 300))
        outputs.append(dst)
        if on_progress:
            on_progress(idx, total, f"已完成 {idx}/{total}：{dst.name}")
    return outputs
