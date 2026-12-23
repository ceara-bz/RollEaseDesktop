# -*- coding: utf-8 -*-
"""
RollEase Desktop — 高清「35mm 齿孔接触印样」与「底部留白 EXIF 参数白边卡」导出引擎（Pillow）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _load_mono(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for fp in (r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\cour.ttf"):
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def export_contact_sheet_poster(
    rec: dict[str, Any],
    photos: list[Path],
    out_path: Path,
    theme: str = "dark",
    cols: int = 6,
    date_text: str = "",
) -> Path:
    """将一整卷成片拼成高清 35mm 齿孔接触印样大图（支持 dark 暗房黑底 / light 浅色档案白底）。"""
    if not photos:
        raise ValueError("当前卷没有可导出的照片")
    cols = max(2, min(8, int(cols)))
    rows = (len(photos) + cols - 1) // cols

    dark = theme != "light"
    bg_col = (16, 17, 20) if dark else (250, 249, 246)
    fg_col = (242, 244, 248) if dark else (24, 28, 34)
    muted_col = (148, 156, 168) if dark else (106, 114, 126)
    hole_col = (44, 48, 56) if dark else (26, 28, 32)
    accent_col = (224, 179, 104) if dark else (180, 122, 34)

    cell_w, cell_h = 340, 236
    gap_x, gap_y = 22, 46
    side_pad = 72  # 左右贴边 35mm 齿孔区
    hdr_h = 148
    foot_h = 68

    W = side_pad * 2 + cols * cell_w + (cols - 1) * gap_x
    H = hdr_h + rows * cell_h + max(0, rows - 1) * gap_y + foot_h + 24

    canvas = Image.new("RGB", (W, H), bg_col)
    dr = ImageDraw.Draw(canvas)

    # 左右贴边 35mm 齿孔（无多余外纸边）
    hole_w, hole_h, step_y = 26, 36, 62
    for hy in range(20, H - 20, step_y):
        dr.rounded_rectangle([14, hy, 14 + hole_w, hy + hole_h], radius=5, fill=hole_col)
        dr.rounded_rectangle([W - 14 - hole_w, hy, W - 14, hy + hole_h], radius=5, fill=hole_col)

    # 顶部胶卷抬头
    f_title = _load_font(44, bold=True)
    f_sub = _load_font(22, bold=False)
    f_num = _load_mono(19)
    film_name = str(rec.get("filmName") or "RollEase Film")
    camera = str(rec.get("camera") or "")
    sub_parts = [p for p in [camera, f"{len(photos)} EXP", date_text] if p]
    dr.text((side_pad, 36), film_name, font=f_title, fill=fg_col)
    dr.text((side_pad, 96), "  ·  ".join(sub_parts), font=f_sub, fill=accent_col)
    dr.line([(side_pad, hdr_h - 14), (W - side_pad, hdr_h - 14)], fill=hole_col, width=2)

    # 逐格绘制成片 + 帧号
    for idx, p in enumerate(photos):
        r, c = divmod(idx, cols)
        x0 = side_pad + c * (cell_w + gap_x)
        y0 = hdr_h + r * (cell_h + gap_y)
        try:
            with Image.open(p) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
            im.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
            px = x0 + (cell_w - im.width) // 2
            py = y0 + (cell_h - im.height) // 2
            dr.rectangle([x0, y0, x0 + cell_w, y0 + cell_h], fill=(28, 31, 36) if dark else (236, 238, 242))
            canvas.paste(im, (px, py))
        except Exception:
            dr.rectangle([x0, y0, x0 + cell_w, y0 + cell_h], outline=muted_col, width=1)
        dr.text((x0 + 2, y0 + cell_h + 8), f"{idx + 1:02d}A", font=f_num, fill=accent_col)
        nm = p.name if len(p.name) <= 20 else (p.name[:17] + "…")
        dr.text((x0 + 52, y0 + cell_h + 8), nm, font=f_num, fill=muted_col)

    # 底部落款
    dr.text((side_pad, H - 46), "ROLLEASE ARCHIVAL CONTACT SHEET", font=f_num, fill=muted_col)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "JPEG", quality=94, subsampling=0)
    return out_path


def export_exif_border_card(
    photo_path: Path,
    rec: dict[str, Any],
    frame_no: int,
    specs: dict[str, str | None] | None,
    out_path: Path,
    max_long_side: int = 2400,
) -> Path:
    """为单张成片生成画廊级「底部留白 EXIF 参数白边卡」（印出相机、胶卷、焦段、光圈快门）。"""
    with Image.open(photo_path) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
    if max(im.size) > max_long_side:
        im.thumbnail((max_long_side, max_long_side), Image.Resampling.LANCZOS)

    w, h = im.size
    side_m = max(36, int(min(w, h) * 0.045))
    top_m = side_m
    bot_m = max(130, int(min(w, h) * 0.14))

    cw = w + side_m * 2
    ch = h + top_m + bot_m
    card = Image.new("RGB", (cw, ch), (252, 252, 250))
    card.paste(im, (side_m, top_m))
    dr = ImageDraw.Draw(card)

    # 极细内框线
    dr.rectangle([side_m - 1, top_m - 1, side_m + w, top_m + h], outline=(228, 230, 234), width=1)

    f_big = _load_font(max(24, int(bot_m * 0.24)), bold=True)
    f_sub = _load_mono(max(18, int(bot_m * 0.17)))

    camera = str(rec.get("camera") or "Analog Camera")
    film = str(rec.get("filmName") or "35mm Film")
    sp = specs or {}
    tech_parts = [p for p in [sp.get("focal"), sp.get("aperture"), sp.get("shutter"), f"ISO {sp['iso']}" if sp.get("iso") else None] if p]
    right_txt = "  ·  ".join(tech_parts) if tech_parts else f"FRAME #{frame_no:02d}"

    ty1 = top_m + h + int(bot_m * 0.24)
    ty2 = top_m + h + int(bot_m * 0.58)
    dr.text((side_m, ty1), film, font=f_big, fill=(24, 28, 34))
    dr.text((side_m, ty2), f"{camera}  ·  #{frame_no:02d}", font=f_sub, fill=(110, 118, 128))

    rb = dr.textbbox((0, 0), right_txt, font=f_sub)
    rw = rb[2] - rb[0]
    dr.text((cw - side_m - rw, ty1 + int(bot_m * 0.08)), right_txt, font=f_sub, fill=(52, 58, 68))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "JPEG", quality=95, subsampling=0)
    return out_path
