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


def _open_sheet_photo(
    p: Path,
    max_w: int,
    max_h: int,
    rotate_portrait: bool = False,
    auto_invert_negative: bool = False,
) -> Image.Image:
    """安全打开单张照片（支持普通图片与主流相机 RAW；可选自动识别彩负/黑白负去色罩出正片与竖图自动横排）。"""
    from film_darkroom import RAW_EXTS, DarkroomParams, detect_scan_film_mode, develop_image, load_scan_image

    im = None
    is_raw = p.suffix.lower() in RAW_EXTS
    if not is_raw:
        try:
            with Image.open(p) as raw:
                im = ImageOps.exif_transpose(raw).convert("RGB")
        except Exception:
            im = None
    if im is None:
        if auto_invert_negative and is_raw:
            # 开启「负片自动去色罩」时，RAW 必须走与暗房完全一致的 16-bit 线性负片解码管线
            # 注意：绝不能在 develop_image 前调 .convert("RGB")，否则会丢失 im.info["linear_f32"] 和 raw_negative_space 标记！
            im = load_scan_image(p, max_side=max(max_w, max_h) * 2, raw_negative_space=True)
            if im is None:
                raise ValueError(f"无法读取图像：{p.name}")
        else:
            # 普通印样模式：相机 RAW 优先抽取内嵌 JPEG 预览（2ms 级），失败再回退完整 LibRaw 解码
            try:
                import io
                import rawpy
                with rawpy.imread(str(p)) as rp:
                    th = rp.extract_thumb()
                    if th.format == rawpy.ThumbFormat.JPEG:
                        im = ImageOps.exif_transpose(Image.open(io.BytesIO(th.data))).convert("RGB")
            except Exception:
                im = None
            if im is None:
                im = load_scan_image(p, max_side=max(max_w, max_h) * 2)
                if im is None:
                    raise ValueError(f"无法读取图像：{p.name}")
                im = im.convert("RGB")

    # 翻拍负片自动去色罩（与暗房共享同一套彩负/黑白负/正片识别器，仅对真实负片反相，正片保持原样）
    if auto_invert_negative:
        det_mode = "color_neg" if is_raw else detect_scan_film_mode(im)
        if det_mode in ("color_neg", "bw_neg"):
            work_side = max(max_w, max_h) * 2
            if max(im.size) > work_side:
                im.thumbnail((work_side, work_side), Image.Resampling.LANCZOS)
            im = develop_image(im, DarkroomParams(film_mode=det_mode))

    if rotate_portrait and im.height > im.width:
        im = im.rotate(-90, expand=True)
    im.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    return im


def render_contact_sheet_image(
    rec: dict[str, Any],
    photos: list[Path],
    theme: str = "dark",
    cols: int = 6,
    date_text: str = "",
    show_filename: bool = True,
    scale: float = 1.0,
    auto_rotate_portrait: bool = True,
    auto_invert_negative: bool = False,
) -> Image.Image:
    """渲染 35mm 齿孔接触印样 PIL 图像（自动跳过无法读取的损坏文件不留黑框，支持负片自动去色罩与竖图自动横排）。"""
    if not photos:
        raise ValueError("当前卷没有可导出的照片")
    sc = max(0.2, float(scale))

    def _s(v: int) -> int:
        return max(1, int(round(v * sc)))

    cell_w, cell_h = _s(340), _s(236)

    # 先预读所有可解码的照片，跳过无法读取的文件，彻底杜绝空黑框占位
    loaded_items: list[tuple[Path, Image.Image]] = []
    for p in photos:
        try:
            im = _open_sheet_photo(
                p, cell_w, cell_h,
                rotate_portrait=auto_rotate_portrait,
                auto_invert_negative=auto_invert_negative,
            )
            loaded_items.append((p, im))
        except Exception:
            continue
    if not loaded_items:
        raise ValueError("当前卷中没有可读取的照片文件（如为 RAW 请确认已启用 rawpy）")

    cols = max(2, min(8, int(cols)))
    rows = (len(loaded_items) + cols - 1) // cols

    dark = theme != "light"
    bg_col = (16, 17, 20) if dark else (250, 249, 246)
    fg_col = (242, 244, 248) if dark else (24, 28, 34)
    muted_col = (148, 156, 168) if dark else (106, 114, 126)
    hole_col = (44, 48, 56) if dark else (26, 28, 32)
    accent_col = (224, 179, 104) if dark else (180, 122, 34)

    gap_x, gap_y = _s(22), _s(46)
    side_pad = _s(72)  # 左右贴边 35mm 齿孔区
    hdr_h = _s(148)
    foot_h = _s(68)

    W = side_pad * 2 + cols * cell_w + (cols - 1) * gap_x
    H = hdr_h + rows * cell_h + max(0, rows - 1) * gap_y + foot_h + _s(24)

    canvas = Image.new("RGB", (W, H), bg_col)
    dr = ImageDraw.Draw(canvas)

    # 左右贴边 35mm 齿孔（无多余外纸边）
    hole_w, hole_h, step_y = _s(26), _s(36), max(2, _s(62))
    margin_x = _s(14)
    rad = max(1, _s(5))
    for hy in range(_s(20), H - _s(20), step_y):
        dr.rounded_rectangle([margin_x, hy, margin_x + hole_w, hy + hole_h], radius=rad, fill=hole_col)
        dr.rounded_rectangle([W - margin_x - hole_w, hy, W - margin_x, hy + hole_h], radius=rad, fill=hole_col)

    # 顶部胶卷抬头
    f_title = _load_font(max(10, _s(44)), bold=True)
    f_sub = _load_font(max(8, _s(22)), bold=False)
    f_num = _load_mono(max(8, _s(19)))
    film_name = str(rec.get("filmName") or "RollEase Film")
    raw_cam = str(rec.get("camera") or "").strip()
    camera = "" if raw_cam in ("", "待匹配相机") else raw_cam
    sub_parts = [p for p in [camera, f"{len(loaded_items)} EXP", date_text] if p]
    dr.text((side_pad, _s(36)), film_name, font=f_title, fill=fg_col)
    dr.text((side_pad, _s(96)), "  ·  ".join(sub_parts), font=f_sub, fill=accent_col)
    dr.line([(side_pad, hdr_h - _s(14)), (W - side_pad, hdr_h - _s(14))], fill=hole_col, width=max(1, _s(2)))

    # 逐格绘制成片 + 帧号（+ 可选文件名）
    for idx, (p, im) in enumerate(loaded_items):
        r, c = divmod(idx, cols)
        x0 = side_pad + c * (cell_w + gap_x)
        y0 = hdr_h + r * (cell_h + gap_y)
        px = x0 + (cell_w - im.width) // 2
        py = y0 + (cell_h - im.height) // 2
        dr.rectangle([x0, y0, x0 + cell_w, y0 + cell_h], fill=(28, 31, 36) if dark else (236, 238, 242))
        canvas.paste(im, (px, py))
        dr.text((x0 + _s(2), y0 + cell_h + _s(8)), f"{idx + 1:02d}A", font=f_num, fill=accent_col)
        if show_filename:
            nm = p.name if len(p.name) <= 20 else (p.name[:17] + "…")
            dr.text((x0 + _s(52), y0 + cell_h + _s(8)), nm, font=f_num, fill=muted_col)

    # 底部落款
    dr.text((side_pad, H - _s(46)), "ROLLEASE ARCHIVAL CONTACT SHEET", font=f_num, fill=muted_col)
    return canvas


def export_contact_sheet_poster(
    rec: dict[str, Any],
    photos: list[Path],
    out_path: Path,
    theme: str = "dark",
    cols: int = 6,
    date_text: str = "",
    show_filename: bool = True,
    auto_rotate_portrait: bool = True,
    auto_invert_negative: bool = False,
) -> Path:
    """将一整卷成片拼成高清 35mm 齿孔接触印样大图（支持 dark 暗房黑底 / light 浅色档案白底，可选文件名、竖图横排与负片自动去色罩）。"""
    canvas = render_contact_sheet_image(
        rec=rec,
        photos=photos,
        theme=theme,
        cols=cols,
        date_text=date_text,
        show_filename=show_filename,
        scale=1.0,
        auto_rotate_portrait=auto_rotate_portrait,
        auto_invert_negative=auto_invert_negative,
    )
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

    raw_cam = str(rec.get("camera") or "").strip()
    camera = "" if raw_cam in ("", "待匹配相机") else raw_cam
    film = str(rec.get("filmName") or "35mm Film")
    sp = specs or {}
    tech_parts = [p for p in [sp.get("focal"), sp.get("aperture"), sp.get("shutter"), f"ISO {sp['iso']}" if sp.get("iso") else None] if p]
    right_txt = "  ·  ".join(tech_parts) if tech_parts else f"FRAME #{frame_no:02d}"

    ty1 = top_m + h + int(bot_m * 0.24)
    ty2 = top_m + h + int(bot_m * 0.58)
    dr.text((side_m, ty1), film, font=f_big, fill=(24, 28, 34))
    sub_left = f"{camera}  ·  #{frame_no:02d}" if camera else f"#{frame_no:02d}"
    dr.text((side_m, ty2), sub_left, font=f_sub, fill=(110, 118, 128))

    rb = dr.textbbox((0, 0), right_txt, font=f_sub)
    rw = rb[2] - rb[0]
    dr.text((cw - side_m - rw, ty1 + int(bot_m * 0.08)), right_txt, font=f_sub, fill=(52, 58, 68))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_path, "JPEG", quality=95, subsampling=0)
    return out_path
