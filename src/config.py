"""
Configuration module for the Whop Content Rewards clipping pipeline.
Loads .env (if present) and campaigns/campaigns.json, creates necessary directories.
"""

import os
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

# Base directory
BASE_DIR = Path(__file__).parent.parent

# Directory paths
RAW_CLIPS_DIR = BASE_DIR / "raw_clips"
READY_TO_POST_DIR = BASE_DIR / "ready_to_post"
CAMPAIGNS_FILE = BASE_DIR / "campaigns" / "campaigns.json"
ENV_FILE = BASE_DIR / ".env"


def load_env_safely() -> Dict[str, str]:
    """Load environment variables from .env file if it exists.
    
    Cleans whitespace from values safely to prevent API key errors.
    """
    env_vars = {}
    
    if ENV_FILE.exists():
        from dotenv import load_dotenv
        # Load from .env file
        load_dotenv(dotenv_path=ENV_FILE)
        
        # Read file directly to clean whitespace
        with open(ENV_FILE, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    # Remove surrounding quotes and whitespace
                    value = value.strip().strip('"').strip("'")
                    env_vars[key.strip()] = value
    
    return env_vars


def ensure_directories() -> None:
    """Create required directories if they don't exist."""
    RAW_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    READY_TO_POST_DIR.mkdir(parents=True, exist_ok=True)


def load_campaigns() -> List[Dict[str, Any]]:
    """Load campaigns from campaigns.json file.
    
    Returns:
        List of campaign dictionaries.
    
    Raises:
        FileNotFoundError: If campaigns.json doesn't exist.
        json.JSONDecodeError: If campaigns.json is invalid JSON.
    """
    if not CAMPAIGNS_FILE.exists():
        raise FileNotFoundError(f"Campaigns file not found: {CAMPAIGNS_FILE}")
    
    with open(CAMPAIGNS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def get_active_campaigns(campaigns: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Filter and return only active campaigns."""
    if campaigns is None:
        campaigns = load_campaigns()
    return [c for c in campaigns if c.get('active', False)]


def get_campaign_by_id(campaign_id: str, campaigns: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    """Get a specific campaign by its ID."""
    if campaigns is None:
        campaigns = load_campaigns()
    for campaign in campaigns:
        if campaign.get('id') == campaign_id:
            return campaign
    return None


def get_api_keys() -> Dict[str, Optional[str]]:
    """Get all configured API keys from environment.
    
    Returns:
        Dictionary with API key names and their values (or None if not set).
    """
    env_vars = load_env_safely()
    return {
        'gemini_api_key': env_vars.get('GEMINI_API_KEY'),
        'groq_api_key': env_vars.get('GROQ_API_KEY'),
        'openrouter_api_key': env_vars.get('OPENROUTER_API_KEY'),
        'telegram_bot_token': env_vars.get('TELEGRAM_BOT_TOKEN'),
        'telegram_chat_id': env_vars.get('TELEGRAM_CHAT_ID'),
        'yt_cookies_path': env_vars.get('YT_COOKIES_PATH'),
    }


# Initialize directories on module import
ensure_directories()

# Global config values
API_KEYS = get_api_keys()
CAMPAIGNS = load_campaigns()
ACTIVE_CAMPAIGNS = get_active_campaigns(CAMPAIGNS)