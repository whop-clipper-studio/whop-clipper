import os
import sys
import json
import html
import subprocess
import requests
from pathlib import Path

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys
else:
    from src.config import get_api_keys

GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest")

def fetch_channel_meta(handle: str) -> dict:
    url = f"https://www.youtube.com/{handle}/shorts"
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--ignore-errors", "--dump-single-json", "--playlist-end", "8", url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="ignore")
        for line in r.stdout.splitlines():
            if line.strip().startswith("{"):
                return json.loads(line)
    except Exception as e:
        print(f"Audit yt-dlp error: {e}")
    return {}

def main() -> int:
    handle = os.environ.get("CHANNEL_HANDLE", "@khaledusa-j2t").strip() or "@khaledusa-j2t"
    print(f"Auditing channel SEO & settings for {handle}...")
    data = fetch_channel_meta(handle)
    entries = data.get("entries") or []
    summary = {
        "channel_title": data.get("channel") or data.get("uploader") or handle,
        "description": (data.get("description") or "")[:400],
        "channel_tags": (data.get("tags") or [])[:20],
        "recent_videos": [
            {
                "title": e.get("title"),
                "views": e.get("view_count"),
                "tags": (e.get("tags") or [])[:10],
                "description": (e.get("description") or "")[:180],
            }
            for e in entries[:8] if isinstance(e, dict)
        ],
    }

    keys = get_api_keys()
    prompt = (
        f"You are a YouTube Shorts & Instagram Reels Growth/SEO Auditor.\n"
        f"Audit this channel metadata and recent uploads:\n{json.dumps(summary, ensure_ascii=False)}\n\n"
        "Also include specific optimization tips for:\n"
        "1) YouTube Studio settings (Country=United States, Language=English, Channel Keywords, Clean Titles without @mentions).\n"
        "2) Niche separation (keeping comedy/podcasts separate from gaming).\n"
        "3) Instagram @khaledusa504 settings (Category=Digital Creator, English Bio, Visible Likes, 3-4 niche hashtags).\n\n"
        "Return a concise, actionable Arabic audit report (max 1500 chars)."
    )

    report = ""
    gkey = keys.get("gemini_api_key")
    if gkey:
        for m in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={gkey}",
                    json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.3}},
                    timeout=60,
                )
                if r.status_code == 200:
                    report = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    break
            except Exception:
                pass
    if not report and keys.get("groq_api_key"):
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {keys['groq_api_key']}", "Content-Type": "application/json"},
                json={"model": "llama-3.3-70b-versatile", "messages": [{"role": "user", "content": prompt}], "temperature": 0.3},
                timeout=60,
            )
            if r.status_code == 200:
                report = r.json()["choices"][0]["message"]["content"]
        except Exception:
            pass

    if not report:
        report = "تعذر الاتصال بالذكاء الاصطناعي. تأكد في YouTube Studio من ضبط البلد United States واللغة English وتجنب @ داخل العناوين."

    tok = (keys.get("telegram_bot_token") or "").strip()
    cid = (keys.get("telegram_chat_id") or "").strip()
    if tok and cid:
        msg = f"<b>Channel & SEO Audit ({html.escape(handle)})</b>\n\n{html.escape(report)}"
        requests.post(
            f"https://api.telegram.org/bot{tok}/sendMessage",
            json={"chat_id": cid, "text": msg[:4000], "parse_mode": "HTML"},
            timeout=20,
        )
        print("SEO Audit sent to Telegram!")
    return 0

if __name__ == "__main__":
    sys.exit(main())
