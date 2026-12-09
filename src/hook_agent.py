"""
Hook Agent - Identifies climactic hooks and generates clip suggestions.
Processes transcripts and applies campaign rules to produce optimal clip segments.
"""

import os
import re
import sys
import json
import requests
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, asdict

# Handle both direct script execution and package imports
if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

from pathlib import Path


@dataclass
class ClipProposal:
    """A proposed clip with all metadata."""
    title: str
    start_sec: float
    end_sec: float
    climax_hook_sec: float
    caption: str
    hashtags: List[str]
    why_viral: str


def call_gemini(prompt: str, api_key: str) -> Optional[str]:
    """Call Gemini API for LLM completion."""
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    
    headers = {
        "Content-Type": "application/json"
    }
    
    payload = {
        "contents": [{
            "role": "user",
            "parts": [{"text": prompt}]
        }],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json"
        }
    }
    
    try:
        response = requests.post(
            f"{url}?key={api_key}",
            headers=headers,
            json=payload,
            timeout=60
        )
        response.raise_for_status()
        data = response.json()
        
        if 'candidates' in data and len(data['candidates']) > 0:
            return data['candidates'][0]['content']['parts'][0]['text']
        return None
    except Exception as e:
        print(f"Gemini API error: {e}")
        return None


def call_groq(prompt: str, api_key: str) -> Optional[str]:
    """Call Groq API for LLM completion."""
    url = "https://api.groq.com/v1/chat/completions"
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    
    payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": [{
            "role": "user",
            "content": prompt
        }],
        "temperature": 0.7,
        "max_tokens": 4096,
        "response_format": {"type": "json_object"}
    }
    
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        
        if 'choices' in data and len(data['choices']) > 0:
            return data['choices'][0]['message']['content']
        return None
    except Exception as e:
        print(f"Groq API error: {e}")
        return None


def call_openrouter(prompt: str, api_key: str) -> Optional[str]:
    """Call OpenRouter API for LLM completion."""
    url = "https://openrouter.ai/api/v1/chat/completions"
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/whop-clipper",
        "X-Title": "Whop Clipper"
    }
    
    payload = {
        "model": "google/gemini-2.5-flash",
        "messages": [{
            "role": "user",
            "content": prompt
        }],
        "temperature": 0.7,
        "max_tokens": 4096,
        "response_format": {"type": "json_object"}
    }
    
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=90)
        response.raise_for_status()
        data = response.json()
        
        if 'choices' in data and len(data['choices']) > 0:
            return data['choices'][0]['message']['content']
        return None
    except Exception as e:
        print(f"OpenRouter API error: {e}")
        return None


def get_llm_response(prompt: str) -> Optional[str]:
    """Get LLM response with fallback chain: Gemini -> Groq -> OpenRouter."""
    api_keys = get_api_keys()
    
    # Try Gemini first
    if api_keys.get('gemini_api_key'):
        result = call_gemini(prompt, api_keys['gemini_api_key'])
        if result:
            return result
    
    # Try Groq second
    if api_keys.get('groq_api_key'):
        result = call_groq(prompt, api_keys['groq_api_key'])
        if result:
            return result
    
    # Try OpenRouter last
    if api_keys.get('openrouter_api_key'):
        result = call_openrouter(prompt, api_keys['openrouter_api_key'])
        if result:
            return result
    
    return None


def analyze_transcript_for_clips(
    transcript: str,
    transcript_with_timestamps: List[Dict[str, Any]],
    campaign_rules: Dict[str, Any],
    max_duration: int = 45,
    min_duration: int = 20
) -> List[Dict[str, Any]]:
    """Analyze transcript and identify optimal clips using LLM.
    
    Enforces Climax Hook-First Rule: clips must start with the climactic moment
    (first 2 seconds) or prepend the 2-second climax hook before context.
    
    Args:
        transcript: Full transcript text
        transcript_with_timestamps: List of segments with timestamps
        campaign_rules: Campaign configuration dict
        max_duration: Maximum clip duration in seconds
        min_duration: Minimum clip duration in seconds
        
    Returns:
        List of clip proposals as dictionaries
    """
    if not transcript_with_timestamps:
        # Fallback to transcript without timestamps
        transcript_with_timestamps = [{'text': transcript, 'start': 0, 'duration': len(transcript) / 10} 
                                       for _ in range(1)]
    
    # Calculate video duration
    video_duration = sum(seg.get('duration', 0) for seg in transcript_with_timestamps)
    
    # Build the prompt for LLM analysis
    prompt = f"""You are a viral content analyst. Analyze this YouTube video transcript and identify the most engaging clips for TikTok/Whop Shorts.

VIDEO DURATION: {video_duration:.1f} seconds

TRANSCRIPT:
{transcript}

CAMPAIGN RULES:
- Minimum duration: {min_duration} seconds
- Maximum duration: {max_duration} seconds
- Vertical format required
- Climax Hook-First Rule: MUST start with the peak/shocking moment (first 2 seconds) or prepend the 2-second climax hook before context
- NO slow intros, greetings, or setup-only starts

OUTPUT FORMAT (strict JSON, no markdown):
[
  {{
    "title": "Catchy title for this clip",
    "start_sec": <start time in seconds, must account for climax hook positioning>,
    "end_sec": <end time in seconds>,
    "climax_hook_sec": <timestamp of the most shocking/peak moment>,
    "caption": "Engaging caption with call-to-action (<=1024 chars)",
    "hashtags": ["#tag1", "#tag2", "#tag3"],
    "why_viral": "Reason this clip will go viral"
  }}
]

RULES FOR CLIMAX HOOK-FIRST:
1. Identify the MOST shocking, peak, or emotionally intense moment first
2. If the climax is at 30 seconds, start the clip at 28 seconds to capture the buildup
3. The first 2 seconds MUST contain the climactic action
4. If context is needed, ADD it AFTER the climax (not before)
5. NEVER start with "Hey guys", "Welcome", or slow intros

Find at least 1, up to 3 clips that follow these rules."""

    # Get LLM response
    response = get_llm_response(prompt)
    
    if not response:
        return []
    
    # Parse and validate JSON response
    try:
        # Clean the response - remove any markdown formatting
        response = response.strip()
        if response.startswith('```'):
            response = re.sub(r'^```[\w]*\n', '', response)
            response = response.rstrip('`')
        
        clips_data = json.loads(response)
        
        # Validate each clip
        validated_clips = []
        for clip in clips_data:
            validated_clip = {
                'title': str(clip.get('title', 'Untitled')[:100]),
                'start_sec': max(0, float(clip.get('start_sec', 0))),
                'end_sec': min(video_duration, float(clip.get('end_sec', min_duration))),
                'climax_hook_sec': max(0, float(clip.get('climax_hook_sec', 0))),
                'caption': str(clip.get('caption', 'Check this out!'))[:1024],
                'hashtags': clip.get('hashtags', ['#viral', '#shorts', '#trending'])[:5],
                'why_viral': str(clip.get('why_viral', 'Engaging content'))[:500]
            }
            
            # Validate duration constraints
            duration = validated_clip['end_sec'] - validated_clip['start_sec']
            if min_duration <= duration <= max_duration:
                validated_clips.append(validated_clip)
        
        return validated_clips
        
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}")
        return []
    except Exception as e:
        print(f"Clip analysis error: {e}")
        return []


def generate_hook_agent_output(
    transcript: str,
    transcript_with_timestamps: Optional[List[Dict[str, Any]]],
    campaign: Dict[str, Any],
    max_clips: int = 1
) -> Dict[str, Any]:
    """Main entry point for hook agent.
    
    Args:
        transcript: Full transcript text
        transcript_with_timestamps: Optional list of timestamped segments
        campaign: Campaign configuration
        max_clips: Maximum number of clips to generate
        
    Returns:
        Dictionary with clip proposals
    """
    rules = campaign.get('rules', {})
    min_duration = rules.get('min_duration', 20)
    max_duration = rules.get('max_duration', 45)
    
    clips = analyze_transcript_for_clips(
        transcript,
        transcript_with_timestamps or [],
        rules,
        max_duration,
        min_duration
    )
    
    # Limit to max_clips
    clips = clips[:max_clips]
    
    return {
        'campaign_id': campaign.get('id'),
        'campaign_name': campaign.get('name'),
        'video_id': None,  # Will be set by caller
        'clips_generated': len(clips),
        'clips': clips
    }


if __name__ == "__main__":
    # Test the hook agent
    import sys
    
    test_transcript = """
    Hey guys, welcome back to my channel! Today I'm going to show you something amazing.
    [25:00] WAIT, YOU WON'T BELIEVE WHAT HAPPENED NEXT!
    This is the craziest thing I've ever seen in my life. The car just...
    """
    
    test_campaign = {
        'id': 'test',
        'name': 'Test Campaign',
        'rules': {'min_duration': 20, 'max_duration': 45},
        'active': True
    }
    
    result = generate_hook_agent_output(test_transcript, None, test_campaign)
    print(json.dumps(result, indent=2))