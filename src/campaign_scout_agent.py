#!/usr/bin/env python3
"""
Campaign Scout Agent V2.1 - Scrapes contentrewards.com/c/discover,
scores campaigns via Gemini/Groq, enriches details, enforces HARD ethical/budget/geo filters,
and sends Top clean picks to Telegram.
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

HARD_BAN_KEYWORDS = (
    # Music / singing / live concerts / official sound promos
    "mumford", "stapleton", "live performance", "official sound", "hit factory",
    "pretty toes", "daki alem", "music/", "/music", "music &", "concert", "singer",
    "rapper", "hip hop", "hip-hop", "album", "song promo", "use the official audio",
    "mute original audio", "??? ????? ??????", "??? ???????", "??????", "????", "???", "?????",
    # Gambling / Crypto / NSFW
    "casino", "gambl", "betting", "sportsbook", "poker", "slot", "stake.com",
    "crypto", "memecoin", "nft", "forex", "onlyfans", "nsfw", "porn", "adult",
    "????", "?????", "??????",
    # Known geo / trap campaigns
    "call of duty mw4", "cod mw4", "stranger than heaven", "sega", "pickleball",
    "cloud girl", "70%+ us", "70% us", "60%+ tier 1", "60% tier 1", "50%+ us",
    "us/ca only", "us only", "us-only", "gcc only", "gulf only", "??? ??????",
    "60% ????? ?? ????? ??????", "50% ??????", "70% ??????",
)


def _decode_json_str(s: str) -> str:
    s = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return html.unescape(s).strip()


def _parse_money(text: Any) -> Optional[float]:
    if not text:
        return None
    s = str(text).strip().replace(",", "")
    if "/1k" in s.lower() or "per 1k" in s.lower():
        return None
    m = re.search(r"\$\s*(\d+(?:\.\d+)?)\s*([kKmM]?)", s)
    if not m:
        return None
    val = float(m.group(1))
    suf = m.group(2).lower()
    if suf == "k":
        val *= 1000.0
    elif suf == "m":
        val *= 1000000.0
    return val


def _is_hard_banned(p: Dict[str, Any]) -> Optional[str]:
    blob = " ".join([
        str(p.get("name", "")),
        str(p.get("category_age", "")),
        str(p.get("why", "")),
        str(p.get("rules_ar", "")),
        str(p.get("best_platform", "")),
    ]).lower()

    for kw in HARD_BAN_KEYWORDS:
        if kw in blob:
            return f"banned keyword '{kw}'"

    req_ad = str(p.get("requires_ad", "")).lower()
    if req_ad.startswith("yes"):
        return "requires #Ad"

    rem = _parse_money(p.get("budget_left"))
    if rem is not None and rem < 1000.0:
        return f"remaining budget ${rem:.2f} < $1,000"

    bud = _parse_money(p.get("budget"))
    if rem is None and bud is not None and bud < 1000.0:
        return f"total budget ${bud:.2f} < $1,000"

    return None


def fetch_contentrewards_discover() -> Dict[str, Any]:
    url = "https://contentrewards.com/c/discover"
    resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    raw = resp.text

    unescaped = raw.replace('\\"', '"').replace("\\\\", "\\")
    items = []
    seen_urls = set()
    for m in re.finditer(r'"@type"\s*:\s*"ListItem"\s*,\s*"name"\s*:\s*"([^"]+)"\s*,\s*"url"\s*:\s*"(https://contentrewards\.com/c/campaigns/[^"]+)"', unescaped):
        name = _decode_json_str(m.group(1))
        c_url = m.group(2)
        if c_url not in seen_urls:
            seen_urls.add(c_url)
            items.append({"name": name, "url": c_url, "id": c_url.rsplit("/", 1)[-1]})

    no_js = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.DOTALL | re.I)
    visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", no_js)).strip()
    marker = visible.find("Discover creator campaigns")
    cards_text = visible[marker:] if marker != -1 else visible

    return {"items": items, "cards_text": cards_text[:18000]}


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
                    timeout=50,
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
                timeout=45,
            )
            if r.status_code == 200:
                print("Campaign Scout LLM: groq llama-3.3-70b-versatile")
                return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"Groq error: {e}")
    return None


def rank_campaigns_with_ai(items: List[Dict[str, str]], cards_text: str, top_n: int = 12) -> List[Dict[str, Any]]:
    prompt = f"""You are a strict clipping campaign scout for a creator operating from ALGERIA with:
- YouTube Shorts #1 (@khaledusa-j2t): 94%+ Tier 1-2 audience (US/UK/CA/AU). STRICTLY for English Podcasts, Comedy, and clean Entertainment WITHOUT #Ad and WITHOUT requiring external https:// links in YouTube descriptions (channel is Feature 1 only).
- YouTube #2 (PIXELRUSH GAMING): New Gaming channel created Dec 20 (in warmup until Dec 24-25; note Gaming candidates separately).
- Instagram (@khaledusa504): English/Global Creator Reels WITHOUT #Ad.
- TikTok (@khaledusa8): 160 followers, 94% Algeria traffic. ONLY for French-language or MENA-friendly campaigns with NO France-only/US-only geo trap.

ABSOLUTE HARD EXCLUSIONS (NEVER PICK ANY OF THESE):
1. ANY Music, Singing, Live Concerts, Rap, Song Promo, or "use official audio/sound" campaigns (e.g., Mumford & Sons, Hit Factory, Deki Alem).
2. ANY Gambling, Betting, Casino, Crypto, Memecoin, Forex, or Explicit/NSFW/Adult content.
3. ANY campaign with remaining budget < $1,000 or total budget < $1,000.
4. ANY campaign requiring #Ad / #Sponsored.
5. ANY 50%-70%+ US-only, Tier-1-only, or Gulf/GCC-only geo-locked campaign (Call of Duty MW4, SEGA, Cloud Girl, Pickleball, etc.).

TARGET PROFILE (score Fit 0-100):
1. CPM >= $1.00/1K and remaining budget >= $1,000.
2. HIGHEST PRIORITY: Organic NO-#Ad Podcasts, Comedy, Documentary, Creator Clips, or clean French TikTok sports/entertainment (if open to MENA/DZ).
3. Warn clearly if a campaign requires putting an external URL in the YouTube description (bad for Feature-1 YT, okay for IG/TikTok).

Match each chosen campaign to its exact URL from the list below.
Return ONLY a JSON array of up to {top_n} compliant candidates sorted by fit_score descending:
[
  {{
    "name": "Exact campaign name",
    "url": "Exact URL from list",
    "cpm": "$1.50/1K",
    "budget": "$10K",
    "category_age": "4d Podcast",
    "fit_score": 93,
    "best_platform": "YT Shorts + IG Reels",
    "why": "Short 1-sentence reason in Arabic mentioning best channel"
  }}
]

CAMPAIGN URL LIST ({len(items)} total):
{json.dumps(items[:75], ensure_ascii=False)}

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

    lines = ["<b>Top Filtered Content Rewards Campaigns Today</b>", ""]
    if not picks:
        lines.append("?? ???? ?? ???? ????? ?????? ?????????? (>=$1,000 ????? ??????/????/#Ad) ?????.")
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

    msg = "\n".join(lines)[:4000]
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
    url_map = {it.get("name", "").lower(): it.get("url", "") for it in items if it.get("url")}
    id_map = {it.get("id", ""): it.get("url", "") for it in items if it.get("url")}
    keys = get_api_keys()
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
            resp.encoding = "utf-8"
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
                '{"budget_left":"exact remaining $ or Unknown","requires_ad":"Yes (#Ad) or No (Organic) or Unknown (Login)","is_music_or_gambling_or_crypto":"Yes or No","geo_restriction":"None or exact geo trap e.g. 60% Tier 1 / US-only","requires_bio_or_desc_link":"Yes or No","rules_ar":"concise 1-2 line Arabic summary of rules, hashtags, end-card, min views, or Login required"}.\n'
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
                p["budget_left"] = info.get("budget_left", "Unknown")
                p["requires_ad"] = info.get("requires_ad", "Unknown")
                p["rules_ar"] = info.get("rules_ar", "")
                p["is_banned_category"] = str(info.get("is_music_or_gambling_or_crypto", "No")).lower().startswith("yes")
                p["geo_restriction"] = str(info.get("geo_restriction", "None"))
                p["requires_link"] = str(info.get("requires_bio_or_desc_link", "No")).lower().startswith("yes")

                bl = p["budget_left"]
                ad = p["requires_ad"]
                rl = p["rules_ar"]
                extra.append(f"???????: {bl} | #Ad: {ad}")
                if p["geo_restriction"].lower() not in ("none", "unknown", ""):
                    extra.append(f"?????? ?????????: {p['geo_restriction']}")
                if p["requires_link"]:
                    extra.append("?? ????? ?????? ?? ??????/????? (?????? ?? IG/TikTok ?? ??? ????? YT)")
                if rl:
                    extra.append(f"??????: {rl}")
            if ext_links:
                extra.append("????? ???????: " + " | ".join(ext_links[:3]))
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

    pool_n = max(args.top * 3, 12)
    raw_picks = rank_campaigns_with_ai(candidates, data["cards_text"], top_n=pool_n)
    if not raw_picks:
        print("AI returned no ranked campaigns.")
        return 1

    pre_filtered = []
    for p in raw_picks:
        reason = _is_hard_banned(p)
        if reason:
            print(f"[SKIP pre-filter] {p.get('name')} -> {reason}")
            continue
        pre_filtered.append(p)

    enriched = enrich_picks_with_details(pre_filtered, items)

    final_picks = []
    for p in enriched:
        if p.get("is_banned_category"):
            print(f"[SKIP post-filter] {p.get('name')} -> music/gambling/crypto")
            continue
        geo = str(p.get("geo_restriction", "")).lower()
        if any(g in geo for g in ("us-only", "us only", "70%", "60%", "50%", "gulf", "gcc", "tier 1 only")):
            print(f"[SKIP post-filter] {p.get('name')} -> geo trap ({geo})")
            continue
        reason = _is_hard_banned(p)
        if reason:
            print(f"[SKIP post-filter] {p.get('name')} -> {reason}")
            continue
        final_picks.append(p)
        if len(final_picks) >= args.top:
            break

    print("\n--- FINAL FILTERED TOP CAMPAIGNS ---")
    for i, p in enumerate(final_picks, 1):
        print(f"#{i} [{p.get('fit_score')}/100] {p.get('name')} | {p.get('cpm')} | {p.get('budget')} | {p.get('budget_left', '?')} | {p.get('url')}")

    if not args.no_notify:
        send_scout_report_telegram(final_picks)

    new_seen = list(dict.fromkeys(seen + [it["id"] for it in items]))
    save_seen(new_seen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
