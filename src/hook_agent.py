import re, sys, json, requests
from pathlib import Path
from typing import Optional, Dict, Any, List

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

def _call_llm(prompt: str) -> Optional[str]:
    keys = get_api_keys()
    if keys.get("gemini_api_key"):
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={keys['gemini_api_key']}",
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}},
                timeout=60,
            )
            if r.status_code == 200:
                return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except Exception as e:
            print(f"Gemini error: {e}")
    if keys.get("groq_api_key"):
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {keys['groq_api_key']}", "Content-Type": "application/json"},
                json={"model": "llama-3.3-70b-versatile", "messages": [{"role": "user", "content": prompt}], "temperature": 0.4},
                timeout=60,
            )
            if r.status_code == 200:
                return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"Groq error: {e}")
    if keys.get("openrouter_api_key"):
        try:
            r = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {keys['openrouter_api_key']}", "Content-Type": "application/json"},
                json={"model": "google/gemini-2.5-flash", "messages": [{"role": "user", "content": prompt}], "temperature": 0.4},
                timeout=90,
            )
            if r.status_code == 200:
                return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"OpenRouter error: {e}")
    return None

def _parse_json_array(raw: Optional[str]) -> List[Dict[str, Any]]:
    if not raw:
        return []
    txt = re.sub(r"^```[\w]*\n?", "", raw.strip()).rstrip("`").strip()
    try:
        data = json.loads(txt)
        return data if isinstance(data, list) else data.get("clips", [])
    except Exception:
        s, e = txt.find("["), txt.rfind("]") + 1
        if s != -1 and e > s:
            try:
                return json.loads(txt[s:e])
            except Exception:
                pass
    return []

def generate_hook_agent_output(
    transcript: str,
    transcript_with_timestamps: Optional[List[Dict[str, Any]]],
    campaign: Dict[str, Any],
    max_clips: int = 2,
) -> Dict[str, Any]:
    rules = campaign.get("rules", {})
    min_d = int(rules.get("min_duration", 20))
    max_d = int(rules.get("max_duration", 45))
    segs = transcript_with_timestamps or []
    vid_dur = max((s["start"] + s.get("duration", 0) for s in segs), default=300.0)

    # Dynamic 3-9 candidate target based on source video length
    target_cands = 4 if vid_dur < 360 else (6 if vid_dur < 1200 else 9)

    prompt = f"""Analyze this timestamped YouTube transcript (duration {vid_dur:.0f}s) for campaign '{campaign.get('name')}'.
Extract {target_cands} standalone viral candidate clips (each {min_d}-{max_d}s) and score EACH 0-100 on virality.

STRICT HOOK-FIRST RULE:
- NEVER start on slow greetings or setup ("Hey guys", "Welcome").
- Either start directly on the climax statement (climax_hook_sec == start_sec) OR identify climax_hook_sec later inside the clip so we prepend its 2-second peak hook at 0:00.
- Score each candidate 0-100 across: hook_strength, retention_pacing, comment_bait, standalone_clarity, campaign_compliance.
- Drop any weak segment; return ONLY a JSON array sorted highest virality_score first:
[
  {{
    "title": "...",
    "start_sec": 120.5,
    "end_sec": 152.0,
    "climax_hook_sec": 120.5,
    "virality_score": 91,
    "caption": "Short engaging caption",
    "hashtags": ["#shorts"],
    "why_viral": "..."
  }}
]

Transcript (truncated to fit):
{transcript[:24000]}"""

    raw = _call_llm(prompt)
    parsed = _parse_json_array(raw)
    valid = []
    for c in parsed:
        st = max(0.0, float(c.get("start_sec", 0)))
        en = min(vid_dur, float(c.get("end_sec", st + min_d)))
        if en - st < min_d - 2 or en - st > max_d + 5:
            continue
        valid.append({
            "title": str(c.get("title", "Clip"))[:100],
            "start_sec": round(st, 2),
            "end_sec": round(en, 2),
            "climax_hook_sec": round(max(st, min(en - 2.0, float(c.get("climax_hook_sec", st)))), 2),
            "virality_score": int(c.get("virality_score", 78)),
            "caption": str(c.get("caption", ""))[:500],
            "hashtags": list(c.get("hashtags", ["#shorts"]))[:5],
            "why_viral": str(c.get("why_viral", ""))[:300],
        })

    valid.sort(key=lambda x: x["virality_score"], reverse=True)
    # Filter weak candidates below 70 unless none exceed 70
    filtered = [v for v in valid if v["virality_score"] >= 70] or valid
    print(f"\n--- YouTube Virality Ranking ({len(filtered)} qualified / {len(valid)} proposed) ---")
    for i, v in enumerate(filtered):
        print(f"  #{i+1} Score {v['virality_score']}/100 | [{v['start_sec']}-{v['end_sec']}s] (Hook@{v['climax_hook_sec']}s) | {v['title']}")

    chosen = filtered[:max_clips]
    return {
        "campaign_id": campaign.get("id"),
        "campaign_name": campaign.get("name"),
        "candidates_total": len(valid),
        "clips_generated": len(chosen),
        "clips": chosen,
    }
