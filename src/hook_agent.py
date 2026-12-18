import os, re, sys, json, requests
from pathlib import Path
from typing import Optional, Dict, Any, List

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest")

def _call_llm(prompt: str) -> Optional[str]:
    keys = get_api_keys()
    gkey = keys.get("gemini_api_key")
    if gkey:
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gkey}",
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}},
                    timeout=90,
                )
                if r.status_code == 200:
                    print(f"LLM active: {model}")
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as e:
                print(f"{model} error: {e}")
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
            try: return json.loads(txt[s:e])
            except Exception: pass
    return []

def analyze_youtube_url_with_gemini(video_url: str, campaign: Dict[str, Any], target_cands: int = 10) -> List[Dict[str, Any]]:
    gemini_key = get_api_keys().get("gemini_api_key")
    if not gemini_key:
        return []
    rules = campaign.get("rules", {})
    min_d, max_d = int(rules.get("min_duration", 20)), int(rules.get("max_duration", 45))
    patterns_hint = ""
    p_file = Path(__file__).resolve().parent.parent / "campaigns" / "winning_patterns.json"
    if p_file.exists():
        try:
            pdata = json.loads(p_file.read_text(encoding="utf-8"))
            wins = ", ".join(pdata.get("winning_patterns", [])[:4])
            avoids = ", ".join(pdata.get("avoid_patterns", [])[:4])
            if wins or avoids:
                patterns_hint = f"\nCHANNEL ANALYTICS FEEDBACK:\n- BOOST themes/hooks like: {wins}\n- AVOID: {avoids}\n"
        except Exception:
            pass
    cprompt = os.environ.get("CUSTOM_PROMPT", "").strip()
    cp_block = f"\nCUSTOM CAMPAIGN PROMPT (HIGHEST PRIORITY):\n{cprompt}\n" if cprompt else ""
    prompt = f"""Watch and listen to this full YouTube episode for campaign '{campaign.get('name')}'.
Extract up to {target_cands} distinct standalone viral short-form moments (each {min_d}-{max_d}s) spread across the entire video, and score EACH strictly 0-100 on virality.

{patterns_hint}{cp_block}STRICT HOOK-FIRST RULE:
- NEVER start on slow intros/greetings.
- Start directly at the peak statement (climax_hook_sec == start_sec) OR identify climax_hook_sec inside the clip.
- Only give >= 80 to genuinely strong scroll-stopping clips.
- Return ONLY a JSON array sorted highest virality_score first:
[{{"title":"...","start_sec":120.0,"end_sec":150.0,"climax_hook_sec":120.0,"virality_score":90,"caption":"...","hashtags":["#shorts"],"why_viral":"..."}}]"""

    for model in GEMINI_MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"fileData": {"fileUri": video_url}}, {"text": prompt}]}],
                    "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"},
                },
                timeout=240,
            )
            if r.status_code == 200:
                print(f"Direct YouTube analysis succeeded with: {model}")
                return _parse_json_array(r.json()["candidates"][0]["content"]["parts"][0]["text"])
            print(f"Direct YT {model} -> {r.status_code}: {r.text[:200]}")
        except Exception as e:
            print(f"Direct YT {model} exception: {e}")
    return []

def generate_hook_agent_output(
    transcript: Optional[str],
    transcript_with_timestamps: Optional[List[Dict[str, Any]]],
    campaign: Dict[str, Any],
    max_clips: int = 0,
    video_url: Optional[str] = None,
) -> Dict[str, Any]:
    rules = campaign.get("rules", {})
    min_d, max_d = int(rules.get("min_duration", 20)), int(rules.get("max_duration", 45))
    segs = transcript_with_timestamps or []
    vid_dur = max((s["start"] + s.get("duration", 0) for s in segs), default=7200.0)
    target_cands = 4 if vid_dur < 360 else (7 if vid_dur < 1200 else 10)

    if transcript and segs:
        prompt = f"""Analyze this timestamped YouTube transcript (duration {vid_dur:.0f}s) for campaign '{campaign.get('name')}'.
Extract up to {target_cands} distinct standalone viral clips (each {min_d}-{max_d}s) and score EACH strictly 0-100 on virality.
STRICT HOOK-FIRST RULE: NEVER start on slow intros. Only score >= 80 for genuinely strong hooks.
Return ONLY a JSON array sorted highest virality_score first:
[{{"title":"...","start_sec":120.5,"end_sec":152.0,"climax_hook_sec":120.5,"virality_score":91,"caption":"...","hashtags":["#shorts"],"why_viral":"..."}}]

Transcript:
{transcript[:28000]}"""
        parsed = _parse_json_array(_call_llm(prompt))
    elif video_url:
        print("Transcript unavailable -> switching to Gemini Direct YouTube URL analysis...")
        parsed = analyze_youtube_url_with_gemini(video_url, campaign, target_cands=target_cands)
    else:
        parsed = []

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
    # Auto mode (max_clips == 0): keep ALL viral clips >= 80/100 (fallback top 3 >= 70)
    min_score = 85 if max_clips <= 0 else 70
    filtered = [v for v in valid if v["virality_score"] >= min_score] or [v for v in valid if v["virality_score"] >= 70] or valid
    print(f"\n--- YouTube Virality Ranking ({len(filtered)} qualified >= {min_score} / {len(valid)} proposed) ---")
    for i, v in enumerate(filtered):
        print(f"  #{i+1} Score {v['virality_score']}/100 | [{v['start_sec']}-{v['end_sec']}s] (Hook@{v['climax_hook_sec']}s) | {v['title']}")

    chosen = filtered if max_clips <= 0 else filtered[:max_clips]
    return {
        "campaign_id": campaign.get("id"),
        "campaign_name": campaign.get("name"),
        "candidates_total": len(valid),
        "clips_generated": len(chosen),
        "clips": chosen,
    }

