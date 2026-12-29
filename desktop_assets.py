# -*- coding: utf-8 -*-
"""
RollEase Desktop — 图标资源缓存（Classic 图标、173 款胶卷封面、36 款相机品牌 LOGO）与基础日期/标题条工具。
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageTk

from sync_store import FILM_ICON_DIR, RESOURCE_DIR

CLASSIC_ICON_DIR = (
    (RESOURCE_DIR / "assets" / "classic")
    if (RESOURCE_DIR / "assets" / "classic").exists()
    else (Path(__file__).resolve().parent / "assets" / "classic")
)
# 2026-12-24：相册分栏/全屏看图的预览边长。旧的历史行为是 _get_base_preview_pil 统一缩到 640，
# 看大图偏糊；这里单独给看图档位 1920，缩略图仍用 640 基图。暗房滑条 fast proxy(480) 与此无关。
VIEWER_PREVIEW_MAX_SIDE = 1920


def fmt_date(ms: int | None) -> str:
    if not ms:
        return "—"
    # 不用 strftime 的中文格式：Windows 非中文 locale 下会 UnicodeEncodeError
    d = datetime.datetime.fromtimestamp(ms / 1000)
    return f"{d.year}年{d.month}月{d.day}日"


def fmt_year(ms: int | None) -> str:
    if not ms:
        return "未归档年份"
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y")


def render_classic_blue_bar(width: int, height: int = 24) -> ImageTk.PhotoImage:
    """经典 标志性底部蓝色渐变信息条（#6B9BD2 → #4675B0）。"""
    w = max(200, int(width))
    h = max(20, int(height))
    im = Image.new("RGB", (w, h), (78, 125, 184))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(112 + (66 - 112) * t)
        g = int(158 + (114 - 158) * t)
        b = int(212 + (174 - 212) * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
    d.line([(0, 0), (w, 0)], fill=(142, 182, 228))
    d.line([(0, h - 1), (w, h - 1)], fill=(52, 92, 144))
    return ImageTk.PhotoImage(im)


class AssetCache:
    """加载经典光泽拟物桌面图标 + 173 款自制矢量胶卷封面 + 36 款相机品牌 LOGO。"""

    _CAM_BRAND_RULES: list[tuple[str, tuple[str, ...]]] = [
        ("hasselblad", ("hasselblad", "哈苏", "500c", "500cm", "503cw", "907x", "xpan")),
        ("voigtlander", ("voigtländer", "voigtlander", "福伦达", "bessa")),
        ("lomography", ("lomography", "lomo", "lc-a", "diana")),
        ("polaroid", ("polaroid", "宝丽来", "sx-70")),
        ("fujifilm", ("fujifilm", "fuji", "富士", "gw690", "ga645", "gs645", "tx-1")),
        ("olympus", ("olympus", "奥林巴斯", "om-1", "om1", "om-2", "om2", "om-4", "om4", "om-10", "mju", "xa2", "pen-f")),
        ("minolta", ("minolta", "美能达", "x-700", "x700", "cle", "srt", "tc-1", "himatic")),
        ("pentax", ("pentax", "宾得", "k1000", "lx", "67ii", "mx", "me super")),
        ("mamiya", ("mamiya", "玛米亚", "rb67", "rz67", "mamiya 7", "645")),
        ("bronica", ("bronica", "勃朗尼卡", "etrs", "sq-a", "gs-1")),
        ("contax", ("contax", "康泰时", "g1", "g2", "t2", "t3", "aria")),
        ("yashica", ("yashica", "雅西卡", "electro 35", "mat-124", "t4")),
        ("konica", ("konica", "柯尼卡", "hexar", "big mini")),
        ("rollei", ("rollei", "rolleiflex", "rolleicord", "禄来", "rollei 35")),
        ("leica", ("leica", "徕卡", "m3", "m4", "m6", "m7", "mp", "minilux")),
        ("nikon", ("nikon", "尼康", "fm2", "fe2", "fm3a", "f2", "f3", "f4", "f5", "f6", "f100", "fa", "fg")),
        ("canon", ("canon", "佳能", "ae-1", "ae1", "a-1", "f-1", "eos", "ql17", "p ", "canonet")),
        ("ricoh", ("ricoh", "理光", "gr1", "gr21")),
        ("kyocera", ("kyocera", "京瓷")),
        ("kodak", ("kodak", "柯达", "retina")),
        ("plaubel", ("plaubel", "makina")),
        ("cosina", ("cosina", "确善能")),
        ("chinon", ("chinon", "启农")),
        ("agfa", ("agfa", "爱克发")),
        ("zeiss_ikon", ("zeiss", "蔡司", "ikon")),
        ("seagull", ("seagull", "海鸥", "4a", "4b", "df-")),
        ("phoenix", ("phoenix", "phenix", "凤凰")),
        ("praktica", ("praktica", "百佳")),
        ("zenit", ("zenit", "泽尼特")),
        ("kiev", ("kiev", "基辅")),
        ("holga", ("holga",)),
        ("linhof", ("linhof", "林哈夫")),
        ("chamonix", ("chamonix", "沙慕尼")),
        ("sinar", ("sinar", "仙娜")),
        ("exakta", ("exakta",)),
        ("argus", ("argus",)),
    ]

    def __init__(self):
        self._film_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._cam_logos: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._classic_icons: dict[tuple[str, int], ImageTk.PhotoImage] = {}
        self._catalog_meta: dict[str, dict] = {}
        self._name_to_key: dict[str, str] = {}
        self._norm_index: list[tuple[str, str, str, dict]] = []
        self._parse_film_catalog()

    @staticmethod
    def _norm_token_str(s: str) -> str:
        s_clean = re.sub(r"\([^)]*\)", " ", s.lower())
        s_clean = re.sub(r"（[^）]*）", " ", s_clean)
        return re.sub(r"[\s\-_/·]+", "", s_clean)

    def _parse_film_catalog(self) -> dict[str, str]:
        raw_map: dict[str, dict] = {}
        for cand_json in (
            RESOURCE_DIR / "assets" / "film_catalog.json",
            Path(__file__).resolve().parent / "assets" / "film_catalog.json",
        ):
            if cand_json.exists():
                try:
                    loaded = json.loads(cand_json.read_text(encoding="utf-8"))
                    for k, v in loaded.items():
                        if isinstance(v, dict):
                            raw_map[k] = dict(v)
                        elif isinstance(v, str):
                            raw_map[k] = {"icon": v}
                    break
                except Exception:
                    pass
        if not raw_map:
            kt = Path(__file__).resolve().parent.parent / "FilmStock" / "app" / "src" / "main" / "java" / "com" / "filmstock" / "data" / "FilmCatalog.kt"
            if kt.exists():
                txt = kt.read_text(encoding="utf-8", errors="ignore")
                pat = re.compile(r'CatalogFilm\(\s*"([^"]+)"\s*,\s*"([^"]*)"\s*,\s*"([^"]+)"\s*,\s*"([^"]*)"\s*,\s*FilmColor\.\w+\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*\)')
                for m in pat.finditer(txt):
                    raw_map[m.group(1)] = {
                        "format": m.group(2),
                        "icon": m.group(3),
                        "manufacturer": m.group(4),
                        "category": m.group(5),
                        "iso": m.group(6),
                    }
        self._catalog_meta = raw_map
        self._name_to_key = {k: str(v.get("icon") or "") for k, v in raw_map.items() if v.get("icon")}
        self._norm_index = [
            (k, k.lower(), self._norm_token_str(k), v)
            for k, v in raw_map.items()
            if v.get("icon")
        ]
        return self._name_to_key

    def resolve_film_meta(self, film_name: str | None) -> dict | None:
        if not film_name:
            return None
        s = str(film_name).strip()
        if not s:
            return None
        # 纯数字/符号名称（如本地文件夹 "123"、"2026"）绝不误匹配胶卷图标
        if not re.search(r"[A-Za-z\u4e00-\u9fff]", s):
            return None
        s_lo = s.lower()
        # 1. 精确不区分大小写
        for k, k_lo, _kn, meta in self._norm_index:
            if k_lo == s_lo:
                return {"name": k, **meta}
        # 2. 去括号/空格/连字符规范化匹配
        s_norm = self._norm_token_str(s)
        if not s_norm:
            return None
        for k, _k_lo, k_norm, meta in self._norm_index:
            if k_norm == s_norm:
                return {"name": k, **meta}
        # 3. 词元包含匹配（输入 >= 3 字符，且全部词元均出现在候选胶卷名中，优先选名称最短最精准的）
        if len(s_norm) >= 3:
            tokens = [t for t in re.split(r"[\s\-_/()（）]+", s_lo) if t]
            if tokens:
                hits = []
                for k, k_lo, k_norm, meta in self._norm_index:
                    if all(t in k_lo for t in tokens) or (len(s_norm) >= 5 and s_norm in k_norm):
                        hits.append((len(k), k, meta))
                if hits:
                    hits.sort(key=lambda x: x[0])
                    _, best_k, best_m = hits[0]
                    return {"name": best_k, **best_m}
        return None

    def resolve_film_icon_key(self, film_name: str | None) -> str | None:
        meta = self.resolve_film_meta(film_name)
        return str(meta["icon"]) if (meta and meta.get("icon")) else None

    def get_film_icon(self, film_name: str | None, size: int = 32, icon_base64: str | None = None) -> ImageTk.PhotoImage | None:
        sz = max(12, int(size))
        if icon_base64:
            try:
                import base64 as _b64
                import io as _io
                b_key = (f"b64:{hash(icon_base64)}", sz)
                if b_key in self._film_icons:
                    return self._film_icons[b_key]
                raw_bytes = _b64.b64decode(icon_base64)
                im = Image.open(_io.BytesIO(raw_bytes)).convert("RGBA").resize((sz, sz), Image.Resampling.LANCZOS)
                rad = max(3, sz // 6)
                mask = Image.new("L", (sz, sz), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, fill=255)
                out = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
                out.paste(im, (0, 0), mask)
                ImageDraw.Draw(out).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, outline=(0, 0, 0, 42), width=1)
                tk_im = ImageTk.PhotoImage(out)
                self._film_icons[b_key] = tk_im
                return tk_im
            except Exception:
                pass
        icon_key = self.resolve_film_icon_key(film_name)
        if not icon_key:
            return None
        ck = (icon_key.lower(), sz)
        if ck in self._film_icons:
            return self._film_icons[ck]
        p = FILM_ICON_DIR / f"film_{icon_key}.webp"
        if not p.exists():
            return None
        try:
            im = Image.open(p).convert("RGBA").resize((sz, sz), Image.Resampling.LANCZOS)
            rad = max(3, sz // 6)
            mask = Image.new("L", (sz, sz), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, fill=255)
            out = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            out.paste(im, (0, 0), mask)
            ImageDraw.Draw(out).rounded_rectangle([0, 0, sz - 1, sz - 1], radius=rad, outline=(0, 0, 0, 42), width=1)
            tk_im = ImageTk.PhotoImage(out)
            self._film_icons[ck] = tk_im
            return tk_im
        except Exception:
            return None

    def resolve_cam_logo_key(
        self,
        cam_name: str | None,
        explicit_key: str | None = None,
        cameras: list[dict] | None = None,
    ) -> str | None:
        if explicit_key and str(explicit_key).strip():
            ek = str(explicit_key).strip().lower()
            if (FILM_ICON_DIR / f"cam_{ek}.webp").exists():
                return ek
        cname = str(cam_name or "").strip()
        if not cname or cname == "待匹配相机":
            return None
        c_lo = cname.lower()
        if cameras:
            for c in cameras:
                if str(c.get("name") or "").strip().lower() == c_lo:
                    lk = str(c.get("logoKey") or "").strip().lower()
                    if lk and (FILM_ICON_DIR / f"cam_{lk}.webp").exists():
                        return lk
        padded = f" {c_lo} "
        for lk, keywords in self._CAM_BRAND_RULES:
            for kw in keywords:
                if kw in padded:
                    if (FILM_ICON_DIR / f"cam_{lk}.webp").exists():
                        return lk
        return None

    def get_classic_icon(self, name: str, size: int = 34) -> ImageTk.PhotoImage | None:
        ck = (name, size)
        if ck in self._classic_icons:
            return self._classic_icons[ck]
        p = CLASSIC_ICON_DIR / f"{name}.png"
        if not p.exists():
            return None
        im = Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        self._classic_icons[ck] = tk_im
        return tk_im

    def get_cam_logo(self, logo_key: str | None, height: int = 20) -> ImageTk.PhotoImage | None:
        if not logo_key:
            return None
        ck = (logo_key.lower(), height)
        if ck in self._cam_logos:
            return self._cam_logos[ck]
        p = FILM_ICON_DIR / f"cam_{logo_key.lower()}.webp"
        if not p.exists():
            return None
        im = Image.open(p).convert("RGBA")
        w = max(1, int(im.width * (height / im.height)))
        im = im.resize((w, height), Image.LANCZOS)
        tk_im = ImageTk.PhotoImage(im)
        self._cam_logos[ck] = tk_im
        return tk_im
