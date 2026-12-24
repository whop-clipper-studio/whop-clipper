#!/usr/bin/env python3
"""
Campaign Scout Agent V2.3 - Hard-enforces:
- Remaining budget >= $2,000
- Spent < 70% (remaining >= 30% of total)
- NO #Ad
- NO required bio/description link
- NO >=500 follower minimum
- NO Music/Gambling/Crypto/NSFW/Geo traps/Modo/Sartain/Freecash/Tucker/Colossal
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

TITLE_CAT_BAN_PATTERNS = (
    r"\bmumford\b", r"\bstapleton\b", r"\blive performance\b", r"\bofficial sound\b",
    r"\bhit factory\b", r"\bpretty toes\b", r"\bdeki alem\b", r"\bconcert\b",
    r"\bsinger\b", r"\brapper\b", r"\bhip[\s-]?hop\b", r"\balbum\b", r"\bsong\b",
    r"\bmusic\b", r"\bcasino\b", r"\bgambl\w*\b", r"\bbetting\b", r"\bsportsbook\b",
    r"\bpoker\b", r"\bslots?\b", r"\bstake\.com\b", r"\bcrypto\b", r"\bmemecoin\b",
    r"\bnft\b", r"\bforex\b", r"\bonlyfans\b", r"\bnsfw\b", r"\bporn\b",
    r"\bmodo\b", r"\brips\b", r"\bsartain\b", r"\bfreecash\b", r"\btucker carlson\b",
    r"\brevere signal\b", r"\bcolossal\b",
    r"\bcall of duty mw4\b", r"\bcod mw4\b", r"\bstranger than heaven\b",
    r"\bsega\b", r"\bpickleball\b", r"\bcloud girl\b",
)


def _decode_json_str(s: str) -> str:
    s = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), s)
    return html.unescape(s).strip()


def _parse_money(text: Any) -> Optional[float]:
    if not text:
        return None
    s = str(text).strip().replace(",", "").replace(" ", "")
    if "/1k" in s.lower() or "per1k" in s.lower():
        return None
    m = re.search(r"\$(\d+(?:\.\d+)?)([kKmM]?)", s)
    if not m:
        return None
    val = float(m.group(1))
    suf = m.group(2).lower()
    if suf == "k":
        val *= 1000.0
    elif suf == "m":
        val *= 1000000.0
    return val


def _extract_budget_ratio_from_html(text: str) -> Dict[str, Optional[float]]:
    # Matches patterns like "$822 / $1949" or "$4 / $5 000" or "$126 / $20,000"
    m = re.search(r"\$\s*([\d,\s]+(?:\.\d+)?)\s*/\s*\$\s*([\d,\s]+(?:\.\d+)?)", text)
    if not m:
        return {"spent": None, "total": None, "left": None, "spent_pct": None}
    try:
        spent = float(m.group(1).replace(",", "").replace(" ", ""))
        total = float(m.group(2).replace(",", "").replace(" ", ""))
        if total <= 0:
            return {"spent": None, "total": None, "left": None, "spent_pct": None}
        left = max(0.0, total - spent)
        pct = (spent / total) * 100.0
        return {"spent": spent, "total": total, "left": left, "spent_pct": pct}
    except Exception:
        return {"spent": None, "total": None, "left": None, "spent_pct": None}


def _is_hard_banned(p: Dict[str, Any]) -> Optional[str]:
    title_cat = f"{p.get('name', '')} {p.get('category_age', '')}".lower()
    for pat in TITLE_CAT_BAN_PATTERNS:
        if re.search(pat, title_cat, re.IGNORECASE):
            return f"banned title/category ({pat})"

    if p.get("is_banned_category"):
        return "AI flagged music/gambling/crypto/NSFW"

    req_ad = str(p.get("requires_ad", "")).lower()
    if req_ad.startswith("yes"):
        return "requires #Ad"

    if p.get("requires_link"):
        return "requires external bio/description link"

    try:
        mf = int(p.get("min_followers") or 0)
        if mf >= 500:
            return f"requires {mf}+ followers"
    except Exception:
        pass

    geo = str(p.get("geo_restriction", "")).strip().lower()
    if geo and not geo.startswith(("none", "no ", "global", "open", "unknown")):
        if any(g in geo for g in ("us-only", "us only", "70%", "60%", "50%", "40%", "gulf", "gcc", "tier 1 only", "france only")):
            return f"geo trap ({geo})"

    rem = _parse_money(p.get("budget_left"))
    bud = _parse_money(p.get("budget_total")) or _parse_money(p.get("budget"))
    spent_pct = p.get("spent_pct")

    if spent_pct is not None and float(spent_pct) >= 70.0:
        return f"spent {float(spent_pct):.1f}% >= 70%"

    if rem is not None and bud is not None and bud > 0:
        calc_pct = (1.0 - (rem / bud)) * 100.0
        if calc_pct >= 70.0:
            return f"spent {calc_pct:.1f}% >= 70%"

    if rem is not None and rem < 2000.0:
        return f"remaining budget ${rem:.2f} < $2,000"

    if rem is None and bud is not None and bud < 2000.0:
        return f"total budget ${bud:.2f} < $2,000"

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

    return {"items": items, "cards_text": cards_text[:11000]}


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
                    timeout=95,
                )
                if r.status_code == 200:
                    print(f"Campaign Scout LLM: {model}")
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    print(f"{model} HTTP {r.status_code}: {r.text[:160]}")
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
            else:
                print(f"Groq HTTP {r.status_code}: {r.text[:160]}")
        except Exception as e:
            print(f"Groq error: {e}")
    return None


def rank_campaigns_with_ai(items: List[Dict[str, str]], cards_text: str, top_n: int = 20) -> List[Dict[str, Any]]:
    prompt = f"""You are a strict clipping campaign scout for a creator operating from ALGERIA with:
- YouTube Shorts #1 (@khaledusa-j2t): 94%+ Tier 1-2 audience (15.4% US, rest UK/CA/AU/EU), <500 subscribers, Feature 1 only.
- YouTube #2 (PIXELRUSH GAMING): Gaming channel in warmup until Dec 25.
- Instagram (@khaledusa504): English Creator Reels (<500 followers).
- TikTok (@khaledusa8): 160 followers, 94% Algeria traffic (French/MENA only).

ABSOLUTE HARD EXCLUSIONS (NEVER PICK ANY OF THESE):
1. Remaining budget < $2,000 OR >= 70% of budget already spent.
2. Requires #Ad / #Sponsored.
3. Requires any external link (https://...) in bio, description, or pinned comment.
4. Requires 500+ or 1,000+ followers/subscribers (e.g., Colossal).
5. Music, Singing, Concerts, Official Audio promos (Mumford, Hit Factory, Deki Alem).
6. Gambling, Casino, Rips/Mystery Box Casinos (Modo Rips), Crypto, Forex, NSFW, Freecash, Michael Sartain, Political Attack Ads (Tucker Carlson / Revere Signal).
7. 40%-70%+ US-only, Tier-1-only, or Gulf/GCC-only traps.

Return ONLY a JSON array of up to {top_n} best compliant candidates sorted by fit_score descending:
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
{json.dumps(items[:60], ensure_ascii=False)}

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

    lines = ["<b>Top Strict-Filtered Campaigns Today</b>", ""]
    if not picks:
        lines.append("لم تجتز أي حملة الفلاتر الصارمة اليوم (متبقي >=$2,000، مصروف <70%، بدون #Ad، بدون روابط، بدون حد متابعين، وبدون موسيقى/قمار).")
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
            ratio = _extract_budget_ratio_from_html(vis)
            if ratio["left"] is not None:
                p["budget_left"] = f"${ratio['left']:,.2f}"
                p["budget_total"] = f"${ratio['total']:,.2f}"
                p["spent_pct"] = ratio["spent_pct"]

            rsc_chunks = " ".join(re.findall(r'"(?:description|instructions|guidelines|requirements|rules|caption|hashtags|budget|remaining|endCard|requirementsText)[^"]*"\s*:\s*"([^"]{4,600})"', unesc, flags=re.I))
            combined = (vis[:4000] + " | RSC_DATA: " + rsc_chunks[:3500]).strip()

            prompt = (
                "Extract campaign details from this Content Rewards campaign page.\n"
                "Return ONLY valid JSON: "
                '{"budget_left":"exact remaining $ or Unknown","budget_total":"exact total $ or Unknown","requires_ad":"Yes (#Ad) or No (Organic) or Unknown (Login)","is_music_or_gambling_or_crypto":"Yes or No","geo_restriction":"None or exact geo trap e.g. 50% US-only","requires_bio_or_desc_link":"Yes or No","min_followers":0,"rules_ar":"concise 1-2 line Arabic summary"}.\n'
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
                if not p.get("budget_left") or p.get("budget_left") == "Unknown":
                    p["budget_left"] = info.get("budget_left", "Unknown")
                if not p.get("budget_total") or p.get("budget_total") == "Unknown":
                    p["budget_total"] = info.get("budget_total", p.get("budget", "Unknown"))
                p["requires_ad"] = info.get("requires_ad", "Unknown")
                p["rules_ar"] = info.get("rules_ar", "")
                p["is_banned_category"] = str(info.get("is_music_or_gambling_or_crypto", "No")).lower().startswith("yes")
                p["geo_restriction"] = str(info.get("geo_restriction", "None"))
                p["requires_link"] = str(info.get("requires_bio_or_desc_link", "No")).lower().startswith("yes")
                p["min_followers"] = info.get("min_followers", 0)

                pct_str = f" ({p['spent_pct']:.0f}% مصروف)" if p.get("spent_pct") is not None else ""
                extra.append(f"المتبقي: {p['budget_left']}{pct_str} | #Ad: {p['requires_ad']}")
                if p["rules_ar"]:
                    extra.append(f"الشروط: {p['rules_ar']}")
            if ext_links:
                extra.append("روابط التحميل: " + " | ".join(ext_links[:3]))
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

    pool_n = max(args.top * 4, 20)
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
        reason = _is_hard_banned(p)
        if reason:
            print(f"[SKIP post-filter] {p.get('name')} -> {reason}")
            continue
        final_picks.append(p)
        if len(final_picks) >= args.top:
            break

    print("\n--- FINAL STRICT-FILTERED TOP CAMPAIGNS ---")
    for i, p in enumerate(final_picks, 1):
        print(f"#{i} [{p.get('fit_score')}/100] {p.get('name')} | {p.get('cpm')} | {p.get('budget')} | {p.get('budget_left', '?')} | {p.get('url')}")

    if not args.no_notify:
        send_scout_report_telegram(final_picks)

    new_seen = list(dict.fromkeys(seen + [it["id"] for it in items]))
    save_seen(new_seen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
