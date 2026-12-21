import re
import html, sys
from pathlib import Path
from typing import Optional, Dict, Any
import requests

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

def format_caption(clip_result: Dict[str, Any], campaign: Dict[str, Any], video_id: Optional[str] = None) -> str:
    name = html.escape(str(campaign.get("name", "Campaign")))
    title = html.escape(str(clip_result.get("title", "Viral Clip")))
    cap_txt = html.escape(str(clip_result.get("caption", "")))
    tags = " ".join(campaign.get("required_hashtags") or clip_result.get("hashtags") or ["#shorts"])
    mention = campaign.get("required_mention", "")
    if campaign.get("no_ads"):
        cap_txt = re.sub(r"(?i)(?<!\S)#ad\b", "", cap_txt).strip()
        raw_tags = [t for t in (campaign.get("required_hashtags") or clip_result.get("hashtags") or ["#Shorts"]) if str(t).lower() != "#ad"]
        tags = " ".join(raw_tags or ["#Shorts"])
    lines = [
        f"<b>{name}</b>",
        f"Virality Score: <b>{clip_result.get('virality_score', 80)}/100</b> | Duration: {clip_result.get('duration', 0):.1f}s",
        f"CPM: ${campaign.get('cpm_usd', 0)} | Min Views: {campaign.get('min_views', 0):,}",
        f"<i>{title}</i>",
        "",
        f"Caption: {cap_txt} {mention} {tags}".strip(),
    ]
    if video_id:
        lines.append(f"Source: https://youtube.com/watch?v={video_id}")
    return "\n".join(lines)[:1024]

def send_clipped_video(video_path: Path, clip_result: Dict[str, Any], campaign: Dict[str, Any], video_id: Optional[str] = None) -> bool:
    keys = get_api_keys()
    tok = (keys.get("telegram_bot_token") or "").strip()
    cid = (keys.get("telegram_chat_id") or "").strip()
    if not tok or not cid or not video_path.exists():
        print("Telegram not configured or file missing")
        return False
    cap = format_caption(clip_result, campaign, video_id)
    try:
        with open(video_path, "rb") as vf:
            r = requests.post(
                f"https://api.telegram.org/bot{tok}/sendVideo",
                files={"video": (video_path.name, vf, "video/mp4")},
                data={"chat_id": cid, "caption": cap, "parse_mode": "HTML"},
                timeout=180,
            )
        res = r.json()
        if res.get("ok"):
            print(f"Sent {video_path.name} to Telegram!")
            return True
        print(f"Telegram API error: {res}")
        return False
    except Exception as e:
        print(f"Telegram send error: {e}")
        return False
