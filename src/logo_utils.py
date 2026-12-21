import os
import re
import requests
import zipfile
from pathlib import Path
from io import BytesIO
from typing import Optional


def resolve_logo_asset(logo_url: str, work_dir: str, preferred_match: str = "") -> str:
    cache_dir = Path(work_dir) / ".logo_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    # Generate filename from URL
    url_path = Path(logo_url)
    ext = url_path.suffix.lower()
    filename = url_path.name if url_path.name != '' else 'logo' + (ext if ext else '.png')
    logo_path = cache_dir / filename

    # Download file
    try:
        response = requests.get(logo_url, headers={"User-Agent": "Whop-Clipper/1.0"}, timeout=30, stream=True)
        response.raise_for_status()
    except Exception as e:
        raise RuntimeError(f"Failed to download logo: {e}")

    content = response.content
    is_zip = False
    # Check for zip content
    if (ext == '.zip' or (not ext and zipfile.is_zipfile(BytesIO(content))) or
            response.headers.get('Content-Type', '').endswith('zip')):
        is_zip = True

    if is_zip:
        # Extract zip safely
        try:
            with zipfile.ZipFile(BytesIO(content)) as zf:
                # Prevent zip slip
                for file_info in zf.infolist():
                    file_name = file_info.filename
                    if file_name.startswith('__MACOSX/') or file_name.startswith('.') or file_name.startswith('._'):
                        continue
                    if file_info.file_size < 500:
                        continue
                    # Check extensions
                    file_ext = Path(file_name).suffix.lower()
                    if file_ext not in ['.png', '.webp', '.jpg', '.jpeg']:
                        continue
                    # Prefer PNG
                    if not logo_path.exists() or (file_ext == '.png' and (preferred_match and preferred_match.lower() in file_name.lower())):
                        zf.extract(file_info, path=cache_dir)
                        logo_path = cache_dir / file_name
                        # Check if it's a valid image
                        if not is_valid_image(logo_path):
                            logo_path.unlink()
                            continue
                        # Select based on preferred match or whitelist
                        candidates = sorted(cache_dir.glob('*'), key=lambda p: p.suffix.lower())
                        selected = None
                        if preferred_match:
                            for candidate in candidates:
                                if preferred_match.lower() in candidate.stem.lower():
                                    selected = candidate
                                    break
                        else:
                            # Default preference order: white, light, wht, inverse, horizontal, full
                            keywords = ['white', 'light', 'wht', 'inverse', 'horizontal', 'full']
                            for kw in keywords:
                                for candidate in candidates:
                                    if kw in candidate.stem.lower():
                                        selected = candidate
                                        break
                                if selected:
                                    break
                        if selected:
                            logo_path = selected
                        # Log candidates and selection
                        print(f"Logo candidates in zip: {', '.join(c.name for c in candidates)}")
                        print(f"Selected logo: {logo_path.name}")
        except Exception as e:
            raise RuntimeError(f"Failed to extract valid logo from zip: {e}")
    else:
        # Save direct image
        logo_path.write_bytes(content)
        # Verify image validity
        if not is_valid_image(logo_path):
            raise RuntimeError("Downloaded logo is not a valid image")

    return str(logo_path)


def is_valid_image(path: Path) -> bool:
    try:
        from PIL import Image
        Image.open(path).verify()
        return True
    except:
        return False