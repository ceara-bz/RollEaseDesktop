# -*- coding: utf-8 -*-
"""
RollEase Desktop — 整页底片照自动对齐乱序冲扫数码照引擎（纯本地离线 · NumPy + Pillow）：
  1. 导入透光拍摄的整页底片照（如 6 条 × 6 格 = 36 张），按网格自动切分单帧负片小格
  2. 复用 film_darkroom.py 光学密度反相引擎，将负片小格转为正片缩略图
  3. 对每个底片小格与文件夹内乱序数码正片，测试全部 8 种方向（0°/90°/180°/270° × 正常/镜像）
     提取归一化结构与色彩特征，并用匈牙利算法求全局最优 1-to-1 帧序匹配
  4. 非破坏性持久化到相册目录的 `_rollease_frame_order.json`（不改写原文件名，随时可一键还原）
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageOps

from film_darkroom import DarkroomParams, develop_image, load_scan_image

ORDER_FILE_NAME = "_rollease_frame_order.json"


@dataclass
class SheetMatchItem:
    frame_no: int           # 1-based 底片页格序（#01..#36）
    cell_image: Image.Image # 反相后的底片正片缩略图
    photo_path: Path | None # 匹配到的本地数码正片路径（空格/废片可为 None）
    score: float            # 相似度分数 (0.0 .. 1.0)
    orientation: str        # 命中方向描述（如 "0°" / "90°" / "180°" / "水平镜像"）


def slice_contact_sheet(
    sheet_path: Path,
    rows: int = 6,
    cols: int = 6,
    margin_left_pct: float = 1.5,
    margin_right_pct: float = 1.5,
    margin_top_pct: float = 2.0,
    margin_bottom_pct: float = 2.0,
    cell_trim_pct: float = 12.0,
    row_order: str = "top_to_bottom",
    col_order: str = "left_to_right",
    film_mode: str = "color_neg",
    thumb_size: int = 160,
) -> list[Image.Image]:
    """将整页底片保护页照片切分为有序的单个反相正片缩略图列表。"""
    sheet = load_scan_image(sheet_path, max_side=2400)
    sw, sh = sheet.size
    x0 = int(sw * max(0.0, min(0.3, margin_left_pct / 100.0)))
    x1 = int(sw * (1.0 - max(0.0, min(0.3, margin_right_pct / 100.0))))
    y0 = int(sh * max(0.0, min(0.3, margin_top_pct / 100.0)))
    y1 = int(sh * (1.0 - max(0.0, min(0.3, margin_bottom_pct / 100.0))))
    crop_w = max(16, x1 - x0)
    crop_h = max(16, y1 - y0)

    r_indices = list(range(rows)) if row_order == "top_to_bottom" else list(range(rows - 1, -1, -1))
    c_indices = list(range(cols)) if col_order == "left_to_right" else list(range(cols - 1, -1, -1))

    params = DarkroomParams(film_mode=film_mode, border_trim_pct=6.0, contrast=8.0)
    trim = max(0.0, min(0.28, cell_trim_pct / 100.0))

    cells: list[Image.Image] = []
    for r in r_indices:
        cy0 = y0 + int(crop_h * r / rows)
        cy1 = y0 + int(crop_h * (r + 1) / rows)
        ch = max(4, cy1 - cy0)
        iy0 = cy0 + int(ch * trim)
        iy1 = max(iy0 + 4, cy1 - int(ch * trim))
        for c in c_indices:
            cx0 = x0 + int(crop_w * c / cols)
            cx1 = x0 + int(crop_w * (c + 1) / cols)
            cw = max(4, cx1 - cx0)
            ix0 = cx0 + int(cw * trim)
            ix1 = max(ix0 + 4, cx1 - int(cw * trim))
            patch = sheet.crop((ix0, iy0, ix1, iy1))
            patch.thumbnail((thumb_size * 2, thumb_size * 2), Image.Resampling.LANCZOS)
            pos = develop_image(patch, params)
            pos.thumbnail((thumb_size, thumb_size), Image.Resampling.LANCZOS)
            cells.append(pos)
    return cells


def _feature_vector(im: Image.Image, grid: int = 16) -> np.ndarray:
    """提取归一化亮度结构 + 边缘梯度 + 色彩分布组合指纹（抗亮度与色温偏移）。"""
    small = im.convert("RGB").resize((grid, grid), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32) / 255.0
    # 1. 零均值归一化亮度结构（主权重）
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    lum_flat = lum.reshape(-1)
    lum_flat = lum_flat - lum_flat.mean()
    lum_norm = np.linalg.norm(lum_flat) + 1e-6
    lum_feat = lum_flat / lum_norm

    # 2. 水平 + 垂直空间梯度结构（抗色偏/曝光差异）
    gx = np.diff(lum, axis=1).reshape(-1)
    gy = np.diff(lum, axis=0).reshape(-1)
    g = np.concatenate([gx, gy])
    g = g / (np.linalg.norm(g) + 1e-6)

    # 3. 相对色度特征（R-L, B-L）
    cr = (arr[:, :, 0] - lum).reshape(-1)
    cb = (arr[:, :, 2] - lum).reshape(-1)
    chroma = np.concatenate([cr, cb])
    chroma = chroma - chroma.mean()
    chroma = chroma / (np.linalg.norm(chroma) + 1e-6)

    vec = np.concatenate([lum_feat * 0.55, g * 0.30, chroma * 0.15]).astype(np.float32)
    return vec / (np.linalg.norm(vec) + 1e-6)


def _dihedral_variants(im: Image.Image) -> list[tuple[str, Image.Image]]:
    """生成全部 8 种旋转/翻转方向（兼容倒放底片条、竖构图照片与左右镜像）。"""
    r0 = im
    r90 = im.transpose(Image.Transpose.ROTATE_90)
    r180 = im.transpose(Image.Transpose.ROTATE_180)
    r270 = im.transpose(Image.Transpose.ROTATE_270)
    return [
        ("0°", r0),
        ("90°", r90),
        ("180°", r180),
        ("270°", r270),
        ("0°·镜像", ImageOps.mirror(r0)),
        ("90°·镜像", ImageOps.mirror(r90)),
        ("180°·镜像", ImageOps.mirror(r180)),
        ("270°·镜像", ImageOps.mirror(r270)),
    ]


def hungarian_max_assign(sim_matrix: np.ndarray) -> list[tuple[int, int]]:
    """
    纯 NumPy 匈牙利算法（Jonker-Volgenant / Kuhn-Munkres 标准 O(n^3) 势能法），
    在矩形相似度矩阵 sim_matrix (M x N) 上求全局最大总分一对一匹配，零 scipy 依赖。
    """
    m, n = sim_matrix.shape
    if m == 0 or n == 0:
        return []
    transposed = False
    mat = sim_matrix.astype(np.float64)
    if m > n:
        mat = mat.T
        m, n = n, m
        transposed = True

    # 转为非负最小化代价矩阵
    cost = float(mat.max()) - mat
    u = np.zeros(m + 1, dtype=np.float64)
    v = np.zeros(n + 1, dtype=np.float64)
    p = np.zeros(n + 1, dtype=np.int64)
    way = np.zeros(n + 1, dtype=np.int64)

    for i in range(1, m + 1):
        p[0] = i
        j0 = 0
        minv = np.full(n + 1, np.inf, dtype=np.float64)
        used = np.zeros(n + 1, dtype=bool)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = np.inf
            j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1, j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(0, n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: list[tuple[int, int]] = []
    for j in range(1, n + 1):
        if p[j] > 0:
            r_idx, c_idx = int(p[j] - 1), int(j - 1)
            pairs.append((c_idx, r_idx) if transposed else (r_idx, c_idx))
    pairs.sort(key=lambda x: x[0])
    return pairs


def match_photos_to_sheet(
    cell_images: list[Image.Image],
    photo_paths: list[Path],
    progress_cb: Callable[[int, int], None] | None = None,
) -> list[SheetMatchItem]:
    """将反相后的底片格列表与本地乱序冲扫照片做全局最优一对一匹配。"""
    if not cell_images or not photo_paths:
        return []
    m = len(cell_images)
    n = len(photo_paths)

    cell_vecs = np.stack([_feature_vector(im) for im in cell_images], axis=0)  # (M, D)

    sim = np.zeros((m, n), dtype=np.float32)
    best_orient: list[list[str]] = [["0°"] * n for _ in range(m)]

    for j, p in enumerate(photo_paths):
        if progress_cb:
            progress_cb(j + 1, n)
        try:
            pim = load_scan_image(p, max_side=256)
        except Exception:
            continue
        variants = _dihedral_variants(pim)
        var_vecs = np.stack([_feature_vector(v) for _, v in variants], axis=0)  # (8, D)
        scores_8 = cell_vecs @ var_vecs.T  # (M, 8)
        best_v = np.argmax(scores_8, axis=1)
        for i in range(m):
            bi = int(best_v[i])
            sim[i, j] = float(scores_8[i, bi])
            best_orient[i][j] = variants[bi][0]

    assigned = dict(hungarian_max_assign(sim))
    results: list[SheetMatchItem] = []
    for i in range(m):
        j = assigned.get(i)
        if j is not None:
            raw_s = float(sim[i, j])
            # 归一化到 [0, 1] 便于展示置信度
            conf = max(0.0, min(1.0, (raw_s + 1.0) / 2.0))
            results.append(
                SheetMatchItem(
                    frame_no=i + 1,
                    cell_image=cell_images[i],
                    photo_path=photo_paths[j],
                    score=conf,
                    orientation=best_orient[i][j],
                )
            )
        else:
            results.append(
                SheetMatchItem(
                    frame_no=i + 1,
                    cell_image=cell_images[i],
                    photo_path=None,
                    score=0.0,
                    orientation="",
                )
            )
    return results


def save_album_frame_order(album_dir: Path, ordered_photo_names: list[str]) -> Path:
    """将对齐后的照片文件名顺序非破坏性写入相册目录 `_rollease_frame_order.json`。"""
    out = album_dir / ORDER_FILE_NAME
    payload = {"version": 1, "ordered_files": [str(x) for x in ordered_photo_names if x]}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def clear_album_frame_order(album_dir: Path) -> bool:
    out = album_dir / ORDER_FILE_NAME
    if out.exists():
        out.unlink()
        return True
    return False
