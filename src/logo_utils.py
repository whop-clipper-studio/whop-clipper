import os
import re
import shutil
import zipfile
import requests
from pathlib import Path
from io import BytesIO
from typing import Dict


def extract_logo_config(custom_prompt: str) -> Dict[str, str]:
    cp = custom_prompt or ""
    url_m = re.search(r"\[LOGO_URL:\s*([^\]\s]+)\s*\]", cp, re.IGNORECASE)
    match_m = re.search(r"\[LOGO_MATCH:\s*([^\]]+)\]", cp, re.IGNORECASE)
    pos_m = re.search(r"\[LOGO_POS:\s*(top-left|top-right|bottom-left|bottom-right)\s*\]", cp, re.IGNORECASE)
    return {
        "logo_url": url_m.group(1).strip() if url_m else "",
        "preferred_match": match_m.group(1).strip() if match_m else "",
        "logo_pos": pos_m.group(1).strip().lower() if pos_m else "top-left",
    }


def is_valid_image(path: Path) -> bool:
    try:
        from PIL import Image
        with Image.open(path) as img:
            img.verify()
        return True
    except Exception:
        return False


def _mean_visible_brightness(path: Path) -> float:
    try:
        from PIL import Image
        with Image.open(path) as img:
            rgba = img.convert("RGBA")
            pixels = [
                (r + g + b) / 3.0
                for (r, g, b, a) in rgba.getdata()
                if a > 40
            ]
            if not pixels:
                return 128.0
            return sum(pixels) / len(pixels)
    except Exception:
        return 128.0


def resolve_logo_asset(logo_url: str, work_dir: str, preferred_match: str = "") -> str:
    cache_dir = Path(work_dir) / ".logo_cache"
    shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    clean_url = logo_url.split("?")[0]
    ext = Path(clean_url).suffix.lower()

    try:
        response = requests.get(logo_url, headers={"User-Agent": "Whop-Clipper/1.0"}, timeout=30)
        response.raise_for_status()
    except Exception as e:
        raise RuntimeError(f"Failed to download logo: {e}")

    content = response.content
    is_zip = (
        ext == ".zip"
        or response.headers.get("Content-Type", "").lower().endswith("zip")
        or zipfile.is_zipfile(BytesIO(content))
    )

    if is_zip:
        candidates = []
        try:
            with zipfile.ZipFile(BytesIO(content)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    fname = info.filename
                    parts = Path(fname).parts
                    if any(p == "__MACOSX" or p.startswith(".") or p.startswith("._") for p in parts):
                        continue
                    if info.file_size < 500:
                        continue
                    fext = Path(fname).suffix.lower()
                    if fext not in (".png", ".webp", ".jpg", ".jpeg"):
                        continue
                    target = (cache_dir / fname).resolve()
                    if not str(target).startswith(str(cache_dir.resolve())):
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    if is_valid_image(target):
                        candidates.append(target)
                    else:
                        target.unlink(missing_ok=True)
        except Exception as e:
            raise RuntimeError(f"Failed to extract valid logo from zip: {e}")

        if not candidates:
            raise RuntimeError("No valid raster logo images found inside zip archive")

        def score(p: Path) -> tuple:
            name = p.stem.lower()
            is_png = 1 if p.suffix.lower() == ".png" else 0
            pm = (preferred_match or "").strip().lower()
            name_hit = 1 if (pm and pm in name) else 0
            light_kw = 1 if any(k in name for k in ("white", "light", "wht", "inverse", "horizontal", "full")) else 0
            dark_kw = 1 if any(k in name for k in ("black", "dark", "blk")) else 0
            brightness = _mean_visible_brightness(p)
            want_white = (not pm) or pm in ("white", "light", "wht", "inverse")
            bright_score = brightness if want_white else (255.0 - brightness)
            return (is_png, name_hit, light_kw - dark_kw, round(bright_score, 2))

        candidates.sort(key=score, reverse=True)
        selected = candidates[0]
        info_list = [f"{c.name}(bright={_mean_visible_brightness(c):.0f})" for c in candidates]
        print(f"Logo candidates in zip: {', '.join(info_list)}")
        print(f"Selected logo: {selected.name}")
        return str(selected)
    else:
        fname = Path(clean_url).name or f"logo{ext or '.png'}"
        logo_path = cache_dir / fname
        logo_path.write_bytes(content)
        if not is_valid_image(logo_path):
            raise RuntimeError("Downloaded logo is not a valid image")
        print(f"Selected direct logo: {logo_path.name}")
        return str(logo_path)
