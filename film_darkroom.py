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
    border_trim_pct: float = 8.0  # 计算黑白场/片基时忽略四周边缘百分比 (0..25)
    black_clip_pct: float = 0.4   # 暗部截断百分位 (0..5)
    white_clip_pct: float = 99.5  # 亮部截断百分位 (95..100)
    base_rgb: tuple[float, float, float] | None = None  # 手动吸管采样的片基 (0..255)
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
        {"film_mode": "color_neg", "exposure": 0.0, "contrast": 6.0, "highlights": -8.0, "shadows": 8.0, "temperature": 2.0, "tint": 0.0, "saturation": 4.0},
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


def _center_roi(arr: np.ndarray, trim_pct: float) -> np.ndarray:
    """按比例裁剪中心区域用于统计直方图，避免片边黑框/片孔干扰自动色阶。"""
    h, w = arr.shape[:2]
    frac = max(0.0, min(0.30, trim_pct / 100.0))
    dy = int(h * frac)
    dx = int(w * frac)
    if h - 2 * dy < 8 or w - 2 * dx < 8:
        return arr
    return arr[dy : h - dy, dx : w - dx]


def _invert_color_negative(arr_01: np.ndarray, params: DarkroomParams) -> np.ndarray:
    """
    彩负光学密度反相（Clean-Room 实现）：
      1. 除以片基透射率（消除 C-41 橙色片基色罩）
      2. 转换为光学密度 D = -log10(T)
      3. 按去除边缘后的中心区域逐通道百分位拉伸并归一化到 [0, 1]
    """
    roi = _center_roi(arr_01, params.border_trim_pct)
    if params.base_rgb is not None:
        base = np.array(params.base_rgb, dtype=np.float32) / 255.0
    else:
        # 自动估算片基：取中心区域各通道高百分位（最透亮处近似未曝光片基）
        base = np.percentile(roi.reshape(-1, 3), 99.6, axis=0).astype(np.float32)
    base = np.clip(base, 0.05, 1.0)

    # 相对透射率 -> 光学密度
    trans = np.clip(arr_01 / base[None, None, :], 1e-4, 1.0)
    density = -np.log10(trans)

    # 仅统计中心画面，逐通道映射到 [0, 1] 消除色偏
    d_roi = _center_roi(density, params.border_trim_pct)
    lo = np.percentile(d_roi.reshape(-1, 3), max(0.0, min(5.0, params.black_clip_pct)), axis=0).astype(np.float32)
    hi = np.percentile(d_roi.reshape(-1, 3), max(90.0, min(100.0, params.white_clip_pct)), axis=0).astype(np.float32)
    span = np.maximum(hi - lo, 1e-4)

    out = (density - lo[None, None, :]) / span[None, None, :]
    out = np.clip(out, 0.0, 1.0)
    # 柔和胶片肩部高光保护（gamma 0.92 略提中灰通透度）
    return np.power(out, 0.92)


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
