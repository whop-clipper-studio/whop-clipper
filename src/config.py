import os, json
from pathlib import Path
from typing import List, Dict, Any, Optional

BASE_DIR = Path(__file__).parent.parent
RAW_CLIPS_DIR = BASE_DIR / "raw_clips"
READY_TO_POST_DIR = BASE_DIR / "ready_to_post"
CAMPAIGNS_FILE = BASE_DIR / "campaigns" / "campaigns.json"
PROCESSED_FILE = BASE_DIR / "campaigns" / "processed_videos.json"
ENV_FILE = BASE_DIR / ".env"

def load_env_safely() -> Dict[str, str]:
    env_vars: Dict[str, str] = {}
    if ENV_FILE.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(dotenv_path=ENV_FILE)
        except Exception:
            pass
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env_vars[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "YT_COOKIES_PATH"):
        val = (os.environ.get(k) or env_vars.get(k) or "").strip().strip('"').strip("'")
        if val:
            env_vars[k] = val
    return env_vars

def ensure_directories() -> None:
    RAW_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    READY_TO_POST_DIR.mkdir(parents=True, exist_ok=True)

def load_campaigns() -> List[Dict[str, Any]]:
    with open(CAMPAIGNS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def get_active_campaigns(campaigns: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    return [c for c in (campaigns or load_campaigns()) if c.get("active", False)]

def get_campaign_by_id(campaign_id: str, campaigns: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    for c in (campaigns or load_campaigns()):
        if c.get("id") == campaign_id:
            return c
    return None

def get_api_keys() -> Dict[str, Optional[str]]:
    e = load_env_safely()
    return {
        "gemini_api_key": e.get("GEMINI_API_KEY"),
        "groq_api_key": e.get("GROQ_API_KEY"),
        "openrouter_api_key": e.get("OPENROUTER_API_KEY"),
        "telegram_bot_token": e.get("TELEGRAM_BOT_TOKEN"),
        "telegram_chat_id": e.get("TELEGRAM_CHAT_ID"),
        "yt_cookies_path": e.get("YT_COOKIES_PATH"),
    }

ensure_directories()
