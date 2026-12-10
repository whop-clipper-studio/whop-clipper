"""
Virality Agent - Predicts and scores clip virality.
Generates candidates dynamically and ranks them 0-100.
"""

import os
import sys
import json
import random
from pathlib import Path
from typing import Optional, Dict, Any, List

# Handle imports
if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

import requests


def get_candidate_count(total_duration_sec: float) -> int:
    """Determine number of candidates based on source video length."""
    if total_duration_sec <= 180:  # <= 3 min
        return random.randint(3, 4)
    elif total_duration_sec <= 900:  # 3-15 min
        return random.randint(5, 6)
    else:  # > 15 min
        return random.randint(7, 9)


def get_llm_response(prompt: str, fallback: str = None) -> Optional[str]:
    """Get LLM response with fallback chain: Gemini -> Groq -> OpenRouter -> heuristic."""
    api_keys = get_api_keys()
    
    # Try Gemini first
    if api_keys.get('gemini_api_key'):
        try:
            url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
            headers = {"Content-Type": "application/json"}
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "maxOutputTokens": 2048, "responseMimeType": "application/json"}
            }
            response = requests.post(f"{url}?key={api_keys['gemini_api_key']}", headers=headers, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            if 'candidates' in data and len(data['candidates']) > 0:
                return data['candidates'][0]['content']['parts'][0]['text']
        except Exception as e:
            print(f"Gemini API error: {e}")
    
    # Try Groq second
    if api_keys.get('groq_api_key'):
        try:
            url = "https://api.groq.com/v1/chat/completions"
            headers = {"Authorization": f"Bearer {api_keys['groq_api_key']}", "Content-Type": "application/json"}
            payload = {
                "model": "llama-3.3-70b-versatile",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
                "max_tokens": 2048,
                "response_format": {"type": "json_object"}
            }
            response = requests.post(url, headers=headers, json=payload, timeout=30)
            response.raise_for_status()
            data = response.json()
            if 'choices' in data and len(data['choices']) > 0:
                return data['choices'][0]['message']['content']
        except Exception as e:
            print(f"Groq API error: {e}")
    
    # Try OpenRouter last
    if api_keys.get('openrouter_api_key'):
        try:
            url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {"Authorization": f"Bearer {api_keys['openrouter_api_key']}", "Content-Type": "application/json",
                      "HTTP-Referer": "https://github.com/whop-clipper", "X-Title": "Whop Clipper"}
            payload = {
                "model": "google/gemini-2.5-flash",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.7,
                "max_tokens": 2048,
                "response_format": {"type": "json_object"}
            }
            response = requests.post(url, headers=headers, json=payload, timeout=60)
            response.raise_for_status()
            data = response.json()
            if 'choices' in data and len(data['choices']) > 0:
                return data['choices'][0]['message']['content']
        except Exception as e:
            print(f"OpenRouter API error: {e}")
    
    return fallback  # Return heuristic fallback if provided


def heuristic_virality_score(
    hook_text: str,
    content_type: str,
    duration: float,
    creator_share: float,
    has_cta: bool
) -> int:
    """Deterministic virality score heuristic when offline."""
    score = 50  # Base score
    
    # Hook strength
    hook_lower = hook_text.lower() if hook_text else ""
    hook_indicators = ['stop', 'shocking', ' unbelievable', 'secret', 'why', 'how', 'what happens', 'insane', 'crazy']
    for ind in hook_indicators:
        if ind in hook_lower:
            score += 10
            break
    
    # Content type bonus
    if content_type == 'tutorial':
        score += 5
    elif content_type == 'tech_review':
        score += 8
    elif content_type == 'ai_insight':
        score += 12
    elif content_type == 'hook':
        score += 15
    
    # Duration sweet spot (15-30s)
    if 15 <= duration <= 30:
        score += 10
    elif 10 <= duration <= 35:
        score += 5
    
    # Creator share compliance (<50%)
    if creator_share <= 0.45:
        score += 8
    elif creator_share <= 0.5:
        score += 4
    
    # CTA presence
    if has_cta:
        score += 5
    
    return min(100, max(0, score))


def score_clip_candidate(
    clip: Dict[str, Any],
    hook_text: str,
    cta_text: str,
    content_type: str,
    campaign_rules: Dict[str, Any]
) -> Dict[str, Any]:
    """Score a single clip candidate 0-100."""
    duration = clip.get('end_sec', 0) - clip.get('start_sec', 0)
    creator_share = clip.get('creator_share', 0.5)
    min_virality = campaign_rules.get('min_virality_score', 70)
    
    # Build scoring prompt
    prompt = f"""You are a viral content scoring expert. Score this video clip candidate on a 0-100 scale.

CLIP DETAILS:
- Hook text (0-3s): "{hook_text}"
- CTA text (last 3s): "{cta_text}"
- Content type: {content_type}
- Total duration: {duration:.1f} seconds
- Creator footage share: {creator_share*100:.1f}%
- Min duration rule: >= 20s, Max: <= 26s
- Creator max share rule: <= 45%

SCORE BREAKDOWN (0-100 each, sum = final 0-100):
1. hook_strength (0-100): How strong is the first 2-second hook? Does it shock or intrigue immediately?
2. retention_pacing (0-100): Will viewers watch to the end? Good pacing vs. boring sections?
3. engagement_bait (0-100): Likely to generate comments, shares, duets? Call-to-action effective?
4. standalone_clarity (0-100): Can viewers understand the value without prior context?
5. campaign_compliance (0-100): Meets duration (20-26s) and creator share (<45%) rules?

Return STRICT JSON:
{{"hook_strength": int, "retention_pacing": int, "engagement_bait": int, "standalone_clarity": int, "campaign_compliance": int, "virality_score": int, "why_viral": "string"}}

DO NOT output markdown or extra text. Only the JSON object."""
    
    # Try LLM scoring first
    response = get_llm_response(prompt, None)
    
    if response:
        try:
            # Clean response
            response = response.strip()
            if response.startswith('```'):
                response = response.replace('```json', '').replace('```', '').strip()
            
            score_data = json.loads(response)
            score_data['clip_key'] = clip.get('clip_key', '')
            score_data['virality_score'] = int(score_data.get('virality_score', 50))
            score_data['duration'] = duration
            score_data['creator_share'] = creator_share
            return score_data
        except (json.JSONDecodeError, TypeError):
            pass
    
    # Fallback to heuristic scoring
    virality_score = heuristic_virality_score(hook_text, content_type, duration, creator_share, bool(cta_text))
    
    return {
        'hook_strength': virality_score if virality_score > 60 else virality_score - 10,
        'retention_pacing': virality_score - 5 if virality_score > 50 else virality_score,
        'engagement_bait': virality_score + 5 if has_cta_indicators(cta_text) else virality_score - 5,
        'standalone_clarity': virality_score,
        'campaign_compliance': 100 if (duration >= 20 and duration <= 26 and creator_share <= 0.45) else 50,
        'virality_score': virality_score,
        'why_viral': f"Hook: '{hook_text[:50]}...' | Duration optimal: {duration:.1f}s | Creator share compliant: {creator_share*100:.1f}%"
    }


def has_cta_indicators(text: str) -> bool:
    """Check if text contains engagement indicators."""
    if not text:
        return False
    indicators = ['question', 'comment', 'share', 'tell', 'what', 'which', '?']
    return any(ind in text.lower() for ind in indicators)


def generate_candidates_from_mashup(
    campaign: Dict[str, Any],
    creator_file,
    screen_file,
    hook_start: float,
    hook_end: float,
    screen_start: float,
    screen_end: float,
    hook_text: str,
    cta_text: str
) -> List[Dict[str, Any]]:
    """Generate multiple mashup candidates using different timing variations."""
    candidates = []
    
    # Candidate 1: Standard timing
    candidates.append({
        'clip_key': 'standard',
        'creator_start': hook_start,
        'creator_end': hook_end,
        'screen_start': screen_start,
        'screen_end': screen_end,
        'hook_text': hook_text,
        'cta_text': cta_text
    })
    
    # Candidate 2: Shifted creator (earlier)
    if hook_start > 2:
        candidates.append({
            'clip_key': 'shifted_early',
            'creator_start': hook_start - 2,
            'creator_end': hook_end - 2,
            'screen_start': screen_start,
            'screen_end': screen_end,
            'hook_text': hook_text,
            'cta_text': cta_text
        })
    
    # Candidate 3: Different screen segment (later)
    screen_dur = screen_end - screen_start
    total_dur = (hook_end - hook_start) + screen_dur
    new_screen_start = screen_start + 15
    new_screen_end = min(new_screen_start + 10, screen_end)
    if new_screen_end - new_screen_start >= 10:
        candidates.append({
            'clip_key': 'screen_shifted',
            'creator_start': hook_start,
            'creator_end': hook_end,
            'screen_start': new_screen_start,
            'screen_end': new_screen_end,
            'hook_text': hook_text,
            'cta_text': cta_text
        })
    
    # Candidate 4: Extended hook
    extended_end = min(hook_end + 2, hook_start + 10)
    if extended_end - hook_start >= 8:
        candidates.append({
            'clip_key': 'extended_hook',
            'creator_start': hook_start,
            'creator_end': extended_end,
            'screen_start': screen_start,
            'screen_end': screen_end,
            'hook_text': hook_text,
            'cta_text': cta_text
        })
    
    return candidates


def score_all_candidates(
    candidates: List[Dict[str, Any]],
    hook_text: str,
    cta_text: str,
    content_type: str,
    campaign_rules: Dict[str, Any],
    min_virality_score: int = 70
) -> List[Dict[str, Any]]:
    """Score all candidates and return sorted by virality."""
    scored = []
    
    for cand in candidates:
        # Create a temp clip dict for scoring
        clip = {
            'start_sec': cand['creator_start'],
            'end_sec': cand['creator_end'],
            'creator_share': (cand['creator_end'] - cand['creator_start']) / 
                            ((cand['creator_end'] - cand['creator_start']) + (cand['screen_end'] - cand['screen_start'])),
            'clip_key': cand['clip_key']
        }
        
        score_data = score_clip_candidate(clip, hook_text, cta_text, content_type, campaign_rules)
        
        # Merge with candidate
        scored_cand = {
            **cand,
            'virality_score': score_data.get('virality_score', 50),
            'score_breakdown': {
                'hook_strength': score_data.get('hook_strength', 0),
                'retention_pacing': score_data.get('retention_pacing', 0),
                'engagement_bait': score_data.get('engagement_bait', 0),
                'standalone_clarity': score_data.get('standalone_clarity', 0),
                'campaign_compliance': score_data.get('campaign_compliance', 0)
            },
            'why_viral': score_data.get('why_viral', ''),
            'duration': (cand['creator_end'] - cand['creator_start']) + (cand['screen_end'] - cand['screen_start']),
            'creator_share': clip['creator_share']
        }
        scored.append(scored_cand)
    
    # Sort by virality score descending
    scored.sort(key=lambda x: x['virality_score'], reverse=True)
    
    # Filter by min_virality_score
    filtered = [c for c in scored if c['virality_score'] >= min_virality_score]
    
    return filtered


def print_virality_ranking_table(scored_candidates: List[Dict[str, Any]], top_n: int = 2):
    """Print a formatted virality ranking table."""
    print("\n" + "=" * 70)
    print("VIRALITY RANKING TABLE")
    print("=" * 70)
    print(f"{'Rank':<5} {'Score':<8} {'Duration':<10} {'Creator%':<10} {'Hook Key':<15} {'Why Viral'}")
    print("-" * 70)
    
    for i, cand in enumerate(scored_candidates[:top_n]):
        score = cand.get('virality_score', 0)
        dur = cand.get('duration', 0)
        share = cand.get('creator_share', 0) * 100
        key = cand.get('clip_key', '')
        why = cand.get('why_viral', '')[:45]
        print(f"{i+1:<5} {score:<8} {dur:<10.1f}s {share:<10.1f}% {key:<15} {why}")
    
    print("=" * 70)


def run_virality_predictor(
    candidates: List[Dict[str, Any]],
    hook_text: str,
    cta_text: str,
    content_type: str,
    campaign_rules: Dict[str, Any],
    min_virality_score: int = 70,
    max_clips: int = 2
) -> List[Dict[str, Any]]:
    """
    Main entry point for virality prediction.
    Scores candidates and returns top max_clips.
    """
    # Score all candidates
    scored = score_all_candidates(
        candidates, hook_text, cta_text, content_type,
        campaign_rules, min_virality_score
    )
    
    if not scored:
        print("No candidates passed minimum virality threshold")
        return candidates[:max_clips]  # Return top original candidates as fallback
    
    # Print ranking table
    print_virality_ranking_table(scored, max_clips)
    
    # Return top max_clips
    return scored[:max_clips]


if __name__ == "__main__":
    # Test virality agent
    test_candidates = [
        {'clip_key': 'standard', 'creator_start': 0, 'creator_end': 10, 'screen_start': 10, 'screen_end': 22},
        {'clip_key': 'screen_shifted', 'creator_start': 0, 'creator_end': 10, 'screen_start': 15, 'screen_end': 25},
        {'clip_key': 'extended', 'creator_start': 0, 'creator_end': 12, 'screen_start': 10, 'screen_end': 22}
    ]
    
    test_rules = {'min_duration': 20, 'max_duration': 26, 'creator_max_share': 0.45}
    top = run_virality_predictor(test_candidates, "Stop reading AI. Start seeing it.", 
                                  "Which app would you ask it about first?", 
                                  "ai_insight", test_rules, 70, 2)
    print(f"\nTop {len(top)} candidates selected")