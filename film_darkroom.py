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

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageOps


@dataclass
class DarkroomParams:
    film_mode: str = "color_neg"  # "color_neg" | "bw_neg" | "positive"
    border_trim_pct: float = 8.0  # 计算黑白场时忽略四周黑边百分比 (0..25)；自动估算片基时优先在外圈寻找片基
    black_clip_pct: float = 0.4   # 暗部截断百分位 (0..5)
    white_clip_pct: float = 99.5  # 亮部截断百分位 (95..100)
    base_rgb: tuple[float, float, float] | None = None     # 手动吸管采样的片基原图 RGB (0..255)
    neutral_rgb: tuple[float, float, float] | None = None  # P1: 手动吸管采样的中性灰参考点原图 RGB (0..255)
    auto_levels: bool = False     # 默认关闭逐通道自动色阶（避免偏蓝），仅在严重偏色老片时手动开启
    exposure: float = 0.0         # -2.0 .. +2.0 EV
    contrast: float = 0.0         # -50 .. +50
    highlights: float = 0.0       # -50 .. +50
    shadows: float = 0.0          # -50 .. +50
    temperature: float = 0.0      # -50 (冷蓝) .. +50 (暖黄)
    tint: float = 0.0             # -50 (偏绿) .. +50 (偏品红)
    saturation: float = 0.0       # -50 .. +50

    def to_dict(self) -> dict:
        return asdict(self)


DARKROOM_PRESETS: dict[str, tuple[str, dict]] = {
    "natural_c41": (
        "彩负 · 自然还原",
        {"film_mode": "color_neg", "exposure": 0.0, "contrast": 6.0, "highlights": -8.0, "shadows": 8.0, "temperature": 0.0, "tint": 0.0, "saturation": 4.0},
    ),
    "kodak_warm": (
        "彩负 · 柯达暖金",
        {"film_mode": "color_neg", "exposure": 0.1, "contrast": 10.0, "highlights": -10.0, "shadows": 10.0, "temperature": 12.0, "tint": 4.0, "saturation": 10.0},
    ),
    "fuji_cool": (
        "彩负 · 富士清爽",
        {"film_mode": "color_neg", "exposure": 0.05, "contrast": 8.0, "highlights": -6.0, "shadows": 12.0, "temperature": -8.0, "tint": -5.0, "saturation": 6.0},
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


def load_scan_image(path: Path, max_side: int | None = None) -> Image.Image:
    """加载翻拍底片或正片（支持 JPG/PNG/TIFF/WEBP；若安装 rawpy 亦可读取常见相机 RAW）。"""
    ext = path.suffix.lower()
    if ext in {".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2"}:
        try:
            import rawpy  # type: ignore

            with rawpy.imread(str(path)) as raw:
                rgb = raw.postprocess(use_camera_wb=True, no_auto_bright=True, output_bps=8)
            im = Image.fromarray(rgb, mode="RGB")
        except Exception as exc:
            raise RuntimeError(f"读取 RAW 文件需要安装 rawpy（pip install rawpy）：{exc}") from exc
    else:
        with Image.open(path) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
    if max_side and max(im.width, im.height) > max_side:
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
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
        orange = px[
            (px[:, 0] > px[:, 1] * 1.15)
            & (px[:, 1] > px[:, 2] * 1.15)
            & (px[:, 0] > px[:, 2] * 1.50)
            & (luma > 0.02)
            & (luma < 0.88)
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

    ring = _border_ring_pixels(lin, border_trim_pct)
    if ring is not None:
        med = _pick_orange(ring, 75.0)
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


def _invert_color_negative(arr_01: np.ndarray, params: DarkroomParams) -> np.ndarray:
    """
    彩负光学密度反相（Linear + Dmin + 染料斜率平衡管线，杜绝偏蓝）：
      1. sRGB → Linear RGB（真实光学透射率空间）
      2. 获取片基 Dmin（手动吸管优先；否则优先在外圈边框环带取橙色片基中位数，线性下限 0.002 避免误截蓝通道）
      3. 计算相对光学密度 D_c = -log10(clip(lin_c / Dmin_c, 0.005, 1))（片基=0，Dmax≈2.3 防止 8-bit 零值爆蓝）
      4. 染料层高光斜率平衡（类似 darktable negadoctor wb_high / RawTherapee 通道指数比）：
         对齐三通道在 98% 高密度处的染料响应斜率（中性灰阶下三通道斜率相等，系数恒为 1.0）
      5. 若用户用中性灰吸管采样了参考灰点，再按该灰点对齐三通道密度实现精准白平衡
      6. 默认使用【统一亮度密度区间】做黑白场映射；仅当 params.auto_levels=True 时启用逐通道自动色阶
      7. 经胶片印相线性伽马曲线后编码回 sRGB 输出
    """
    lin = _srgb_to_linear(arr_01)

    if params.base_rgb is not None:
        dmin = _srgb_to_linear(np.array(params.base_rgb, dtype=np.float32) / 255.0)
        dmin = np.clip(dmin, 0.002, 1.0)
    else:
        dmin = _estimate_film_base_linear(lin, params.border_trim_pct)

    # 相对透射率 -> 相对光学密度（片基处 D=0；下限 0.005 对应 Dmax≈2.30，防 8-bit 蓝通道死黑噪点放大）
    trans = np.clip(lin / dmin[None, None, :], 0.005, 1.0)
    density = -np.log10(trans)

    # 染料层高光斜率平衡（wb_high）：消除 C-41 蓝/绿/红三层染料对比度斜率差异导致的整体偏蓝
    if not params.auto_levels:
        d_roi_init = _center_roi(density, params.border_trim_pct)
        d_hi_c = np.percentile(d_roi_init.reshape(-1, 3), 98.0, axis=0).astype(np.float32)
        d_hi_luma = float(0.299 * d_hi_c[0] + 0.587 * d_hi_c[1] + 0.114 * d_hi_c[2])
        if d_hi_luma > 0.10:
            wb_high = np.clip(d_hi_luma / np.maximum(d_hi_c, 0.10), 0.55, 1.65).astype(np.float32)
            density = density * wb_high[None, None, :]

    # P1: 中性灰参考点白平衡（在密度空间将采样灰点的三通道对齐到其平均密度）
    if params.neutral_rgb is not None:
        neu_lin = _srgb_to_linear(np.array(params.neutral_rgb, dtype=np.float32) / 255.0)
        neu_trans = np.clip(neu_lin / dmin, 0.005, 1.0)
        neu_d = -np.log10(neu_trans)
        if not params.auto_levels:
            neu_d = neu_d * wb_high if "wb_high" in locals() else neu_d
        neu_mean = float(np.mean(neu_d))
        if neu_mean > 0.02:
            wb_scale = np.clip(neu_mean / np.maximum(neu_d, 0.02), 0.5, 2.0).astype(np.float32)
            density = density * wb_scale[None, None, :]

    d_roi = _center_roi(density, params.border_trim_pct)
    lo_pct = max(0.0, min(5.0, params.black_clip_pct))
    hi_pct = max(90.0, min(100.0, params.white_clip_pct))

    if params.auto_levels:
        # 可选：老片/严重偏色时开启逐通道自动色阶
        lo = np.percentile(d_roi.reshape(-1, 3), lo_pct, axis=0).astype(np.float32)
        hi = np.percentile(d_roi.reshape(-1, 3), hi_pct, axis=0).astype(np.float32)
        span = np.maximum(hi - lo, 0.15)
        norm = np.clip((density - lo[None, None, :]) / span[None, None, :], 0.0, 1.0)
    else:
        # 默认：三通道共享同一条亮度密度动态范围，彻底消除逐通道拉伸导致的偏蓝
        d_luma = 0.299 * d_roi[:, :, 0] + 0.587 * d_roi[:, :, 1] + 0.114 * d_roi[:, :, 2]
        d_black = float(np.percentile(d_luma, lo_pct))
        d_white = float(np.percentile(d_luma, hi_pct))
        span = max(d_white - d_black, 0.20)
        norm = np.clip((density - d_black) / span, 0.0, 1.0)

    # 线性光正片印相伽马（中灰自然、高光不过曝、中性灰三通道完全同步）→ 编码回 sRGB
    out_lin = np.power(norm, 1.85)
    return _linear_to_srgb(out_lin)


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

    # 4. 对比度（中灰 0.5 柔顺 S-曲线）
    if abs(params.contrast) > 1e-3:
        c = 1.0 + (params.contrast / 100.0) * 1.15
        out = np.clip((out - 0.5) * c + 0.5, 0.0, 1.0)

    # 5. 饱和度
    if params.film_mode != "bw_neg" and abs(params.saturation) > 1e-3:
        luma = (0.299 * out[:, :, 0] + 0.587 * out[:, :, 1] + 0.114 * out[:, :, 2])[:, :, None]
        sat = max(0.0, 1.0 + params.saturation / 50.0)
        out = np.clip(luma + (out - luma) * sat, 0.0, 1.0)

    return np.clip(out, 0.0, 1.0)


def develop_image(pil_im: Image.Image, params: DarkroomParams) -> Image.Image:
    """将输入的底片或正片 PIL 图像按 params 实时冲洗并调色，返回 RGB PIL 图像。"""
    arr = np.asarray(pil_im.convert("RGB"), dtype=np.float32) / 255.0
    if params.film_mode == "color_neg":
        work = _invert_color_negative(arr, params)
    elif params.film_mode == "bw_neg":
        work = _invert_bw_negative(arr, params)
    else:
        work = arr
    graded = _apply_color_grading(work, params)
    return Image.fromarray(np.round(graded * 255.0).astype(np.uint8), mode="RGB")


def batch_develop_photos(
    photo_paths: list[Path],
    params: DarkroomParams,
    out_dir: Path,
    quality: int = 94,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> list[Path]:
    """将一整卷底片按当前参数非破坏性批量冲洗输出到 out_dir（绝不覆盖原文件）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    total = len(photo_paths)
    for idx, src in enumerate(photo_paths, start=1):
        im = load_scan_image(src, max_side=None)
        developed = develop_image(im, params)
        dst = out_dir / f"{src.stem}_dev.jpg"
        developed.save(dst, "JPEG", quality=quality, subsampling=0)
        outputs.append(dst)
        if on_progress:
            on_progress(idx, total, dst.name)
    return outputs
