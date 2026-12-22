import os
import sys
import json
import html
import subprocess
import requests
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

ROOT_DIR = Path(__file__).resolve().parent.parent
CAMPAIGNS_DIR = ROOT_DIR / 'campaigns'
CAMPAIGNS_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR = ROOT_DIR / 'data'
DATA_DIR.mkdir(parents=True, exist_ok=True)
TRACKED_URLS_FILE = DATA_DIR / "tracked_urls.json"
PATTERNS_FILE = CAMPAIGNS_DIR / "winning_patterns.json"
ANALYTICS_LOG = DATA_DIR / "analytics_latest.json"

GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest")

def run_yt_dlp_json(url: str, flat: bool = True, limit: int = 15, timeout: int = 35) -> List[Dict[str, Any]]:
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--ignore-errors", "--dump-json"]
    if flat:
        cmd.append("--flat-playlist")
    if limit > 0:
        cmd.extend(["--playlist-end", str(limit)])
    keys = get_api_keys()
    cookies = keys.get("yt_cookies_path")
    if cookies and Path(cookies).exists() and "youtube.com" in url:
        cmd.extend(["--cookies", str(cookies)])
    cmd.append(url)
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="ignore")
        items = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    items.append(json.loads(line))
                except Exception:
                    pass
        return items
    except Exception as e:
        print(f"yt-dlp error for {url}: {e}")
        return []

def fetch_youtube_shorts(handle: str = "@khaledusa-j2t") -> List[Dict[str, Any]]:
    url = f"https://www.youtube.com/{handle}/shorts"
    print(f"Fetching YouTube Shorts stats for {handle}...")
    raw = run_yt_dlp_json(url, flat=True, limit=15, timeout=45)
    videos = []
    for idx_it, item in enumerate(raw):
        vid = item.get("id") or ""
        v_url = item.get("url") or (f"https://www.youtube.com/shorts/{vid}" if vid else "")
        views = item.get("view_count")
        dur = item.get("duration")
        if views is None and v_url and idx_it < 6:
            detail = run_yt_dlp_json(v_url, flat=False, limit=1, timeout=35)
            if detail:
                item = detail[0]
                views = item.get("view_count", 0)
                dur = item.get("duration", 0)
        videos.append({
            "platform": "YouTube Shorts",
            "id": vid,
            "title": item.get("title") or "Untitled",
            "views": int(views or 0),
            "likes": int(item.get("like_count") or 0),
            "duration_sec": float(dur or 0),
            "upload_date": item.get("upload_date") or "",
            "url": v_url,
        })
    return videos

def fetch_instagram_stats(handle: str = "khaledusa504") -> List[Dict[str, Any]]:
    print(f"Checking Instagram stats for @{handle} and tracked URLs...")
    videos = []
    urls_to_check = []
    if TRACKED_URLS_FILE.exists():
        try:
            saved = json.loads(TRACKED_URLS_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, list):
                urls_to_check.extend([u for u in saved if isinstance(u, str) and "instagram.com" in u])
        except Exception:
            pass
    for u in urls_to_check[:10]:
        raw = run_yt_dlp_json(u, flat=False, limit=1, timeout=20)
        if raw:
            it = raw[0]
            videos.append({
                "platform": "Instagram Reels",
                "id": it.get("id") or u,
                "title": (it.get("title") or it.get("description") or "IG Reel")[:80],
                "views": int(it.get("view_count") or it.get("play_count") or 0),
                "likes": int(it.get("like_count") or 0),
                "duration_sec": float(it.get("duration") or 0),
                "upload_date": it.get("upload_date") or "",
                "url": u,
            })
    if not videos:
        raw = run_yt_dlp_json(f"https://www.instagram.com/{handle}/reels/", flat=True, limit=8, timeout=25)
        for it in raw:
            videos.append({
                "platform": "Instagram Reels",
                "id": it.get("id") or "",
                "title": (it.get("title") or "IG Reel")[:80],
                "views": int(it.get("view_count") or it.get("play_count") or 0),
                "likes": int(it.get("like_count") or 0),
                "duration_sec": float(it.get("duration") or 0),
                "upload_date": it.get("upload_date") or "",
                "url": it.get("url") or "",
            })
    return videos

def analyze_with_llm(videos: List[Dict[str, Any]]) -> Dict[str, Any]:
    keys = get_api_keys()
    summary_input = json.dumps(videos, ensure_ascii=False)
    prompt = f"""You are an expert short-form content analyst for a clipping agency.
Analyze these video performance metrics from YouTube Shorts (@khaledusa-j2t) and Instagram (@khaledusa504):
{summary_input}

Classify into:
- Winners: >= 1000 views
- Average: 200-999 views
- Losers/Throttled: < 200 views

Return ONLY valid JSON with these exact keys:
{{
  "winners_count": 0,
  "losers_count": 0,
  "total_views": 0,
  "optimal_duration_range": [20, 35],
  "winning_patterns": ["pattern 1", "pattern 2"],
  "avoid_patterns": ["avoid 1", "avoid 2"],
  "telegram_report_ar": "Concise, actionable report in Arabic comparing winners vs losers, identifying spam/velocity issues if any, and giving 3 concrete steps for the next upload."
}}"""

    gkey = keys.get("gemini_api_key")
    if gkey:
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gkey}",
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"}},
                    timeout=35,
                )
                if r.status_code == 200:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(txt)
            except Exception as e:
                print(f"Gemini {model} error: {e}")

    groq_key = keys.get("groq_api_key")
    if groq_key:
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.3,
                },
                timeout=35,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"]["content"]
                return json.loads(txt)
        except Exception as e:
            print(f"Groq error: {e}")

    total_v = sum(v["views"] for v in videos)
    winners = [v for v in videos if v["views"] >= 1000]
    losers = [v for v in videos if v["views"] < 200]
    return {
        "winners_count": len(winners),
        "losers_count": len(losers),
        "total_views": total_v,
        "optimal_duration_range": [20, 30],
        "winning_patterns": ["Strong first-2s hook", "Max 2 uploads/day"],
        "avoid_patterns": ["Uploading 3+ videos/day (spam throttle)", "Ad reads"],
        "telegram_report_ar": f"إجمالي المقاطع المفحوصة: {len(videos)} | إجمالي المشاهدات: {total_v} | الناجحة (+1K): {len(winners)} | المتوقفة (<200): {len(losers)}. التزم بـ 2 فيديو يومياً فقط بفارق 6-8 ساعات.",
    }

def send_telegram_report(videos: List[Dict[str, Any]], analysis: Dict[str, Any]) -> None:
    keys = get_api_keys()
    tok = (keys.get("telegram_bot_token") or "").strip()
    cid = (keys.get("telegram_chat_id") or "").strip()
    if not tok or not cid:
        print("Telegram credentials missing.")
        return

    top_videos = sorted(videos, key=lambda x: x["views"], reverse=True)[:5]
    lines = ["<b>Analytics & Optimization Report</b>", ""]
    lines.append(f"Videos Analyzed: <b>{len(videos)}</b> | Total Views: <b>{sum(v['views'] for v in videos):,}</b>")
    lines.append("")
    lines.append("<b>Top Performing Clips:</b>")
    for i, v in enumerate(top_videos, 1):
        t = html.escape(v["title"][:45])
        lines.append(f"{i}. [{v['platform']}] {t} -> <b>{v['views']:,} views</b>")

    lines.append("")
    lines.append("<b>AI Diagnosis & Next Steps:</b>")
    lines.append(html.escape(analysis.get("telegram_report_ar", "")))

    msg = "\n".join(lines)[:4000]
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{tok}/sendMessage",
            json={"chat_id": cid, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=20,
        )
        print("Telegram report sent!" if r.ok else f"Telegram error: {r.text}")
    except Exception as e:
        print(f"Telegram send error: {e}")

def main() -> int:
    yt_videos = fetch_youtube_shorts("@khaledusa-j2t")
    ig_videos = fetch_instagram_stats("khaledusa504")
    all_videos = yt_videos + ig_videos

    if not all_videos:
        print("No videos found to analyze.")
        return 1

    print(f"Fetched {len(yt_videos)} YouTube Shorts and {len(ig_videos)} Instagram Reels.")
    analysis = analyze_with_llm(all_videos)

    report_payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "videos": all_videos,
        "analysis": analysis,
    }
    ANALYTICS_LOG.write_text(json.dumps(report_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    patterns_payload = {
        "updated_at": report_payload["updated_at"],
        "optimal_duration_range": analysis.get("optimal_duration_range", [20, 35]),
        "winning_patterns": analysis.get("winning_patterns", []),
        "avoid_patterns": analysis.get("avoid_patterns", []),
    }
    PATTERNS_FILE.write_text(json.dumps(patterns_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    send_telegram_report(all_videos, analysis)
    return 0

if __name__ == "__main__":
    sys.exit(main())


