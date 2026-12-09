"""
Notifier Agent - Sends finished clips to Telegram.
Handles HTML escaping, caption formatting, and Telegram video delivery.
"""

import os
import re
import sys
import html
from pathlib import Path
from typing import Optional, Dict, Any, List
import requests

# Handle both direct script execution and package imports
if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys


def escape_html(text: str) -> str:
    """Escape HTML special characters for Telegram HTML parse mode.
    
    Telegram HTML mode supports: <b>, <i>, <a href="...">, <code>, <pre>, <strong>, <em>
    We need to escape all other HTML characters.
    """
    # First escape HTML entities
    text = html.escape(text)
    # Now unescape the safe tags we want to support
    # This is a simple approach - we escape everything then allow specific tags
    return text


def format_caption(
    clip_result: Dict[str, Any],
    campaign: Dict[str, Any],
    video_id: Optional[str] = None
) -> str:
    """Format a clean caption for Telegram.
    
    Includes:
    - Campaign name
    - CPM info
    - Min views reminder
    - Required hashtags
    - Clean video description
    
    Args:
        clip_result: Result from clipper_agent
        campaign: Campaign configuration
        video_id: Optional video ID
        
    Returns:
        Formatted caption string (max 1024 chars)
    """
    campaign_name = campaign.get('name', 'Campaign')
    cpm = campaign.get('cpm_usd', 0)
    min_views = campaign.get('min_views', 0)
    hashtags = campaign.get('required_hashtags', [])
    
    # Build caption parts
    lines = []
    
    # Campaign header
    lines.append(f"<b>{escape_html(campaign_name)}</b>")
    lines.append("")
    
    # CPM and payout info
    lines.append(f"CPM: ${cpm} | Min Views: {min_views:,}")
    lines.append("")
    
    # Clip info
    if clip_result.get('title'):
        lines.append(f"<i>{escape_html(clip_result['title'])}</i>")
    
    # Duration
    if clip_result.get('duration'):
        lines.append(f"Duration: {clip_result['duration']:.1f}s")
    
    lines.append("")
    
    # Hashtags for easy copy-paste
    if hashtags:
        lines.append("Hashtags: " + " ".join(hashtags))
    
    lines.append("")
    lines.append("#viral #shorts #trending")
    
    caption = '\n'.join(lines)
    
    # Truncate to 1024 chars
    if len(caption) > 1024:
        caption = caption[:1020] + "..."
    
    return caption


def send_video_to_telegram(
    video_path: Path,
    caption: str,
    bot_token: str,
    chat_id: str
) -> Optional[Dict[str, Any]]:
    """Send a video to Telegram using Bot API.
    
    Args:
        video_path: Path to video file
        caption: Video caption with HTML formatting
        bot_token: Telegram bot token
        chat_id: Target chat ID
        
    Returns:
        API response dict or None on failure
    """
    url = f"https://api.telegram.org/bot{bot_token}/sendVideo"
    
    if not video_path.exists():
        print(f"Video file not found: {video_path}")
        return None
    
    try:
        with open(video_path, 'rb') as video_file:
            files = {'video': (video_path.name, video_file, 'video/mp4')}
            data = {'caption': caption, 'parse_mode': 'HTML'}
            
            response = requests.post(url, files=files, data=data, timeout=60)
            response.raise_for_status()
            result = response.json()
            
            if result.get('ok'):
                return result
            else:
                print(f"Telegram API error: {result}")
                return None
                
    except requests.RequestException as e:
        print(f"Telegram request error: {e}")
        return None
    except Exception as e:
        print(f"Telegram send error: {e}")
        return None


def send_clipped_video(
    video_path: Path,
    clip_result: Dict[str, Any],
    campaign: Dict[str, Any],
    video_id: Optional[str] = None
) -> bool:
    """Send a processed clip to Telegram.
    
    Args:
        video_path: Path to processed video
        clip_result: Clip processing result
        campaign: Campaign configuration
        video_id: Optional video ID
        
    Returns:
        True if sent successfully, False otherwise
    """
    api_keys = get_api_keys()
    bot_token = api_keys.get('telegram_bot_token')
    chat_id = api_keys.get('telegram_chat_id')
    
    if not bot_token or not chat_id:
        print("Telegram credentials not configured")
        return False
    
    caption = format_caption(clip_result, campaign, video_id)
    
    print(f"Sending video to Telegram...")
    print(f"Caption: {caption[:200]}...")
    
    result = send_video_to_telegram(video_path, caption, bot_token, chat_id)
    
    if result:
        print(f"Video sent successfully to Telegram")
        return True
    else:
        print(f"Failed to send video to Telegram")
        return False


def send_multiple_clips(
    video_results: List[Dict[str, Any]],
    campaign: Dict[str, Any],
    video_id: str
) -> Dict[str, Any]:
    """Send multiple processed clips to Telegram.
    
    Args:
        video_results: List of clip processing results
        campaign: Campaign configuration
        video_id: YouTube video ID
        
    Returns:
        Dict with send counts and errors
    """
    sent_count = 0
    errors = []
    
    for clip in video_results:
        video_path = Path(clip.get('output_path', ''))
        
        if not video_path.exists():
            errors.append(f"Video not found: {video_path}")
            continue
        
        success = send_clipped_video(video_path, clip, campaign, video_id)
        if success:
            sent_count += 1
        else:
            errors.append(f"Failed to send: {video_path}")
    
    return {
        'sent': sent_count,
        'total': len(video_results),
        'errors': errors
    }


if __name__ == "__main__":
    # Test the notifier agent
    test_caption = format_caption(
        {'title': 'Test Clip', 'duration': 30.5},
        {'name': 'Test Campaign', 'cpm_usd': 2.5, 'min_views': 10000, 'required_hashtags': ['#viral', '#shorts']},
        'test123'
    )
    print("Test caption:")
    print(test_caption)