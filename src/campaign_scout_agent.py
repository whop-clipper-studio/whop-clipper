#!/usr/bin/env python3
"""
Campaign Scout Agent - Scrapes contentrewards.com/c/discover (zero login needed),
scores campaigns (0-100) for Algeria-friendly $1-$3 low-competition fit via Gemini/Groq,
and sends Top picks daily to Telegram.
"""

import os
import re
import sys
import json
import html
import argparse
from pathlib import Path
from typing import List, Dict, Any, Optional
import requests

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys, BASE_DIR
else:
    from src.config import get_api_keys, BASE_DIR

SEEN_CAMPAIGNS_FILE = BASE_DIR / "campaigns" / "seen_campaigns.json"
GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest")


def fetch_contentrewards_discover() -> Dict[str, Any]:
    url = "https://contentrewards.com/c/discover"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    resp.raise_for_status()
    raw = resp.text

    # Extract ItemList JSON-LD / Next.js pushed ListItem objects
    unescaped = raw.replace('\\"', '"').replace("\\\\", "\\")
    items = []
    seen_urls = set()
    for m in re.finditer(r'"@type"\s*:\s*"ListItem"\s*,\s*"name"\s*:\s*"([^"]+)"\s*,\s*"url"\s*:\s*"(https://contentrewards\.com/c/campaigns/[^"]+)"', unescaped):
        name = html.unescape(m.group(1)).encode("utf-8").decode("unicode_escape", errors="ignore")
        c_url = m.group(2)
        if c_url not in seen_urls:
            seen_urls.add(c_url)
            items.append({"name": name, "url": c_url, "id": c_url.rsplit("/", 1)[-1]})

    # Extract clean visible card text containing CPM, budgets, categories, age
    no_js = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.DOTALL | re.I)
    visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", no_js)).strip()
    marker = visible.find("Discover creator campaigns")
    cards_text = visible[marker:] if marker != -1 else visible

    return {"items": items, "cards_text": cards_text[:14000]}


def load_seen() -> List[str]:
    if SEEN_CAMPAIGNS_FILE.exists():
        try:
            return json.loads(SEEN_CAMPAIGNS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_seen(ids: List[str]) -> None:
    SEEN_CAMPAIGNS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SEEN_CAMPAIGNS_FILE.write_text(json.dumps(ids[-400:], indent=2), encoding="utf-8")


def _call_llm(prompt: str) -> Optional[str]:
    keys = get_api_keys()
    gkey = keys.get("gemini_api_key")
    if gkey:
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gkey}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
                    },
                    timeout=90,
                )
                if r.status_code == 200:
                    print(f"Campaign Scout LLM: {model}")
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as e:
                print(f"{model} error: {e}")

    groq_key = keys.get("groq_api_key")
    if groq_key:
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                },
                timeout=60,
            )
            if r.status_code == 200:
                print("Campaign Scout LLM: groq llama-3.3-70b-versatile")
                return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"Groq error: {e}")
    return None


def rank_campaigns_with_ai(items: List[Dict[str, str]], cards_text: str, top_n: int = 5) -> List[Dict[str, Any]]:
    prompt = f"""You are a strict clipping campaign scout for a creator operating from ALGERIA with:
- YouTube Shorts #1 (@khaledusa-j2t): PROVEN 94% Tier 1-2 audience (US/UK/CA/AU). STRICTLY for Comedy, Podcasts, and organic Entertainment WITHOUT #Ad! Do NOT route Gaming trailers or #Ad-heavy campaigns here.
- Instagram (@khaledusa504): English/Global Creator Reels (Tech/Entertainment). Avoid heavy #Ad if low-reach.
- TikTok (@khaledusa8): 160 followers, 94% Algeria traffic. ONLY for French-language or MENA-friendly campaigns. NEVER US-only or strict <30% Tier-3 campaigns.

STRICT BLACKLIST (NEVER PICK THESE):
- Call of Duty MW4 (complex GCC/Gulf traps), SEGA / STRANGER THAN HEAVEN (US/CA only trap), Clip Pro Pickleball (30d+50% US/CA trap), Cloud Girl (70%+ US-only & no YT Shorts).
- Gambling, Crypto, or campaigns requiring 100+ / 1000+ followers.
- Nearly empty budgets (<$500 remaining or >85% spent).

TARGET PROFILE (score Fit 0-100):
1. CPM between $1.00 and $3.50 per 1K views.
2. HIGHEST PRIORITY: Campaigns with NO #Ad / #Sponsored requirement (Podcasts, Comedy, Entertainment, Creator Clips) â€” because #Ad kills organic reach on new channels!
3. STRICTLY cap any #Ad / #Sponsored / Spyro / Samsung campaign at fit_score <= 75. ALWAYS rank NO-#Ad organic campaigns (like Movies, Entertainment, Podcasts) 88-98 at the top!
4. BOOST fresh campaigns (1d-14d old) with large remaining budgets ($3K - $50K).
5. Spot good French campaigns ONLY for TikTok midnight CET if no Gulf/strict EU trap.

Match each chosen campaign to its exact URL from the list below.
Return ONLY a JSON array of the top {top_n} campaigns sorted by fit_score descending:
[
  {{
    "name": "Exact campaign name",
    "url": "Exact URL from list",
    "cpm": "$1.50/1K",
    "budget": "$10K",
    "category_age": "4d Entertainment",
    "fit_score": 93,
    "best_platform": "YT Shorts + IG Reels",
    "why": "Short 1-sentence reason in Arabic mentioning best channel"
  }}
]

CAMPAIGN URL LIST ({len(items)} total):
{json.dumps(items[:65], ensure_ascii=False)}

VISIBLE DISCOVER CARDS TEXT:
{cards_text}"""

    raw = _call_llm(prompt)
    if not raw:
        return []
    txt = re.sub(r"^```[\w]*\n?", "", raw.strip()).rstrip("`").strip()
    try:
        data = json.loads(txt)
        return data if isinstance(data, list) else data.get("campaigns", [])
    except Exception:
        s, e = txt.find("["), txt.rfind("]") + 1
        if s != -1 and e > s:
            try:
                return json.loads(txt[s:e])
            except Exception:
                pass
    return []


def send_scout_report_telegram(picks: List[Dict[str, Any]]) -> bool:
    keys = get_api_keys()
    tok = (keys.get("telegram_bot_token") or "").strip()
    cid = (keys.get("telegram_chat_id") or "").strip()
    if not tok or not cid:
        print("Telegram keys missing; printing report only.")
        return False

    lines = ["<b>Top Content Rewards Campaigns Today</b>", ""]
    for i, p in enumerate(picks, 1):
        name = html.escape(str(p.get("name", "Campaign")))
        url = html.escape(str(p.get("url", "")))
        cpm = html.escape(str(p.get("cpm", "?")))
        bud = html.escape(str(p.get("budget", "?")))
        cat = html.escape(str(p.get("category_age", "")))
        plat = html.escape(str(p.get("best_platform", "IG/YT")))
        why = html.escape(str(p.get("why", "")))
        score = p.get("fit_score", 0)
        lines.append(
            f"{i}. <b>{name}</b> (Fit: <b>{score}/100</b>)\n"
            f"   CPM: {cpm} | Budget: {bud} | {cat}\n"
            f"   Platform: {plat}\n"
            f"   {why}\n"
            f"   <a href=\"{url}\">Open Campaign</a>"
        )
        lines.append("")

    msg = "\n".join(lines)[:4096]
    r = requests.post(
        f"https://api.telegram.org/bot{tok}/sendMessage",
        json={"chat_id": cid, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=30,
    )
    res = r.json()
    if res.get("ok"):
        print("Sent campaign scout report to Telegram!")
        return True
    print(f"Telegram error: {res}")
    return False



def enrich_picks_with_details(picks: List[Dict[str, Any]], items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    import os
    url_map = {it.get("name", "").lower(): it.get("url", "") for it in items if it.get("url")}
    id_map = {it.get("id", ""): it.get("url", "") for it in items if it.get("url")}
    keys = {}
    try:
        from config import get_api_keys
        keys = get_api_keys()
    except Exception:
        try:
            from src.config import get_api_keys
            keys = get_api_keys()
        except Exception:
            pass
    gkey = keys.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY", "")
    groq_key = keys.get("groq_api_key") or os.environ.get("GROQ_API_KEY", "")

    for p in picks:
        c_url = p.get("url") or id_map.get(p.get("id", "")) or url_map.get(p.get("name", "").lower(), "")
        if not c_url:
            continue
        p["url"] = c_url
        try:
            resp = requests.get(c_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            if resp.status_code != 200:
                continue
            raw_html = resp.text
            unesc = raw_html.replace('\\"', '"').replace("\\/", "/").replace("\\n", " ")
            ext_links = []
            for m in re.finditer(r'https?://(?:drive\.google\.com|docs\.google\.com|f\.io|next\.frame\.io|frame\.io|dropbox\.com|youtu\.be|www\.youtube\.com)[^\s"\'<>\\]+', unesc):
                lnk = m.group(0).rstrip(".,;)")
                if lnk not in ext_links and "contentrewards" not in lnk:
                    ext_links.append(lnk)

            no_js = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.I)
            vis = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", no_js)).strip()
            rsc_chunks = " ".join(re.findall(r'"(?:description|instructions|guidelines|requirements|rules|caption|hashtags|budget|remaining|endCard|requirementsText)[^"]*"\s*:\s*"([^"]{4,600})"', unesc, flags=re.I))
            combined = (vis[:4000] + " | RSC_DATA: " + rsc_chunks[:3500]).strip()

            prompt = (
                "Extract campaign details from this Content Rewards campaign page.\n"
                "Return ONLY valid JSON: "
                '{"budget_left":"exact remaining $ or Unknown","requires_ad":"Yes (#Ad) or No (Organic) or Unknown (Login)","rules_ar":"concise 1-2 line Arabic summary of geo rules, hashtags, end-card, min views, or Login required"}.\n'
                f"Text: {combined}"
            )
            info = None
            if gkey:
                for mod in GEMINI_MODELS:
                    try:
                        r = requests.post(
                            f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={gkey}",
                            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}},
                            timeout=25,
                        )
                        if r.status_code == 200:
                            info = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                            break
                    except Exception:
                        pass
            if not info and groq_key:
                try:
                    r = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                        json={"model": "llama-3.3-70b-versatile", "messages": [{"role": "user", "content": prompt}], "response_format": {"type": "json_object"}, "temperature": 0.2},
                        timeout=25,
                    )
                    if r.status_code == 200:
                        info = json.loads(r.json()["choices"][0]["message"]["content"])
                except Exception:
                    pass

            extra = []
            if info:
                bl = info.get("budget_left", "?")
                ad = info.get("requires_ad", "?")
                rl = info.get("rules_ar", "")
                extra.append(f"Ø§Ù„Ù…ØªØ¨Ù‚ÙŠ: {bl} | #Ad: {ad}")
                if rl:
                    extra.append(f"Ø§Ù„Ø´Ø±ÙˆØ·: {rl}")
            if ext_links:
                extra.append("Ø±ÙˆØ§Ø¨Ø· Ø§Ù„ØªØ­Ù…ÙŠÙ„: " + " | ".join(ext_links[:3]))
            if extra:
                base_why = p.get("why") or p.get("reason_ar") or ""
                p["why"] = (base_why + "\n" + "\n".join(extra)).strip()
        except Exception as e:
            print(f"Detail enrich skip for {c_url}: {e}")
    return picks

def main() -> int:
    parser = argparse.ArgumentParser(description="Scout best clipping campaigns")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--only-new", action="store_true", help="Filter out previously reported campaign IDs")
    parser.add_argument("--no-notify", action="store_true")
    args = parser.parse_args()

    print("Fetching contentrewards.com/c/discover ...")
    data = fetch_contentrewards_discover()
    items = data["items"]
    print(f"Found {len(items)} live campaigns.")
    if not items:
        return 1

    seen = load_seen()
    candidates = [it for it in items if it["id"] not in seen] if args.only_new else items
    if args.only_new and not candidates:
        print("No brand-new unseen campaigns today.")
        return 0

    picks = rank_campaigns_with_ai(candidates, data["cards_text"], top_n=args.top)
    if not picks:
        print("AI returned no ranked campaigns.")
        return 1

    print("\n--- TOP CAMPAIGNS ---")
    for i, p in enumerate(picks, 1):
        print(f"#{i} [{p.get('fit_score')}/100] {p.get('name')} | {p.get('cpm')} | {p.get('budget')} | {p.get('url')}")

    picks = enrich_picks_with_details(picks, items)
    if not args.no_notify:
        send_scout_report_telegram(picks)

    new_seen = list(dict.fromkeys(seen + [it["id"] for it in items]))
    save_seen(new_seen)
    return 0


if __name__ == "__main__":
    sys.exit(main())

