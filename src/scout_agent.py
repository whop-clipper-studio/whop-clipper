"""
Scout Agent - Identifies and fetches potential video content.
Extracts YouTube video IDs, fetches latest videos from RSS feeds, and gets transcripts.
"""

import re
import requests
from typing import Optional, List, Dict, Any
from urllib.parse import urlparse, parse_qs
from pathlib import Path

from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound


def extract_video_id(url: str) -> Optional[str]:
    """Extract YouTube video ID from various URL formats.
    
    Supports:
    - Standard YouTube URLs: https://www.youtube.com/watch?v=VIDEO_ID
    - You.be short URLs: https://youtu.be/VIDEO_ID
    - YouTube Shorts: https://www.youtube.com/shorts/VIDEO_ID
    - Embedded URLs: https://www.youtube.com/embed/VIDEO_ID
    
    Args:
        url: YouTube video URL
        
    Returns:
        Video ID string or None if not found
    """
    # Pattern for standard YouTube URLs
    patterns = [
        r'(?:youtube\.com\/watch\?v=|youtube\.com\/embed\/|youtube\.com\/v\/|youtu\.be\/)([a-zA-Z0-9_-]{11})',
        r'(?:youtube\.com\/shorts\/)([a-zA-Z0-9_-]{11})',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    
    return None


def extract_channel_id(url: str) -> Optional[str]:
    """Extract YouTube channel ID from various URL formats.
    
    Supports:
    - Channel URL: https://www.youtube.com/channel/UC...
    - Custom URL: https://www.youtube.com/@username
    - User URL: https://www.youtube.com/user/username
    
    Args:
        url: YouTube channel URL
        
    Returns:
        Channel ID string or custom username
    """
    patterns = [
        r'youtube\.com\/channel\/([a-zA-Z0-9_-]{24})',
        r'youtube\.com\/@([a-zA-Z0-9_-]+)',
        r'youtube\.com\/user\/([a-zA-Z0-9_-]+)',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    
    return None


def fetch_channel_rss_feed(channel_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Fetch latest video URLs from a YouTube channel RSS feed.
    
    Uses the YouTube RSS feed endpoint which doesn't require API quota.
    
    Args:
        channel_id: YouTube channel ID
        limit: Maximum number of videos to return
        
    Returns:
        List of dictionaries containing video_id and title
    """
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    
    try:
        response = requests.get(rss_url, timeout=30)
        response.raise_for_status()
    except requests.RequestException as e:
        print(f"Error fetching RSS feed: {e}")
        return []
    
    # Simple XML parsing for video entries
    # Entry format: <entry><id>yt:video:VIDEO_ID</id><title>VIDEO_TITLE</title>...</entry>
    entries = []
    content = response.text
    
    # Extract video entries
    entry_pattern = r'<entry>(.*?)</entry>'
    for entry_match in re.finditer(entry_pattern, content, re.DOTALL):
        entry = entry_match.group(1)
        
        # Extract video ID
        id_match = re.search(r'<id>yt:video:([a-zA-Z0-9_-]{11})</id>', entry)
        if not id_match:
            continue
        video_id = id_match.group(1)
        
        # Extract title
        title_match = re.search(r'<title>([^<]*)</title>', entry)
        title = title_match.group(1) if title_match else "Untitled"
        
        # Extract published date
        pub_match = re.search(r'<published>([^<]*)</published>', entry)
        published = pub_match.group(1) if pub_match else None
        
        entries.append({
            'video_id': video_id,
            'title': title,
            'published': published,
            'url': f"https://www.youtube.com/watch?v={video_id}"
        })
    
    return entries[:limit]


def fetch_transcript(video_id: str) -> Optional[str]:
    """Fetch transcript for a YouTube video.
    
    Uses youtube-transcript-api which fetches transcripts without downloading video.
    This is the Transcript-First strategy.
    
    Args:
        video_id: YouTube video ID
        
    Returns:
        Transcript text or None if not available
    """
    try:
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        
        # Try to get the transcript
        try:
            transcript = transcript_list.find_transcript(['en', 'en-US', 'auto', 'fr', 'es', 'de'])
        except Exception:
            # Try auto-translate if no English transcript
            try:
                transcript = transcript_list.transcript
            except Exception:
                transcript = transcript_list.find_transcript([], languages=['en'])
        
        # Get the actual transcript text
        transcript_data = transcript.fetch()
        
        # Combine all segments into a single text
        text_parts = []
        for segment in transcript_data:
            text_parts.append(segment['text'])
        
        return '\n'.join(text_parts)
        
    except TranscriptsDisabled:
        print(f"Transcripts disabled for video {video_id}")
        return None
    except NoTranscriptFound:
        print(f"No transcript found for video {video_id}")
        return None
    except Exception as e:
        print(f"Error fetching transcript for {video_id}: {e}")
        return None


def fetch_transcript_with_timestamps(video_id: str) -> Optional[List[Dict[str, Any]]]:
    """Fetch transcript with timestamps for a YouTube video.
    
    Args:
        video_id: YouTube video ID
        
    Returns:
        List of segments with 'text', 'start', and 'duration' keys
    """
    try:
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
        
        # Try to get the transcript
        try:
            transcript = transcript_list.find_transcript(['en', 'en-US', 'auto', 'fr', 'es', 'de'])
        except Exception:
            # Try auto-translate if no English transcript
            try:
                transcript = transcript_list.transcript
            except Exception:
                transcript = transcript_list.find_transcript([], languages=['en'])
        
        return transcript.fetch()
        
    except TranscriptsDisabled:
        print(f"Transcripts disabled for video {video_id}")
        return None
    except NoTranscriptFound:
        print(f"No transcript found for video {video_id}")
        return None
    except Exception as e:
        print(f"Error fetching transcript for {video_id}: {e}")
        return None


def scout_video(url: str) -> Dict[str, Any]:
    """Full scouting process for a single video URL.
    
    Args:
        url: YouTube video URL
        
    Returns:
        Dictionary with video info and transcript
    """
    video_id = extract_video_id(url)
    if not video_id:
        return {'error': 'Could not extract video ID from URL', 'url': url}
    
    transcript = fetch_transcript(video_id)
    transcript_with_timestamps = fetch_transcript_with_timestamps(video_id)
    
    return {
        'video_id': video_id,
        'url': url,
        'title': f"Video {video_id}",  # Title would need additional API call
        'transcript': transcript,
        'transcript_with_timestamps': transcript_with_timestamps
    }


def scout_channel_videos(channel_url: str, limit: int = 10) -> Dict[str, Any]:
    """Scout latest videos from a channel.
    
    Args:
        channel_url: YouTube channel URL
        limit: Maximum number of videos to check
        
    Returns:
        Dictionary with videos and their info
    """
    channel_id = extract_channel_id(channel_url)
    if not channel_id:
        return {'error': 'Could not extract channel ID from URL', 'url': channel_url}
    
    videos = fetch_channel_rss_feed(channel_id, limit)
    
    results = {
        'channel_id': channel_id,
        'video_count': len(videos),
        'videos': []
    }
    
    for video in videos:
        transcript = fetch_transcript(video['video_id'])
        video['transcript'] = transcript
        video['transcript_available'] = transcript is not None
        results['videos'].append(video)
    
    return results


if __name__ == "__main__":
    # Test the scout agent
    import sys
    
    if len(sys.argv) > 1:
        url = sys.argv[1]
        print(f"Scouting: {url}")
        result = scout_video(url)
        print(f"Video ID: {result.get('video_id')}")
        print(f"Transcript length: {len(result.get('transcript', '')) if result.get('transcript') else 0}")