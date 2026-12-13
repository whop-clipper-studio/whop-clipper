import re, html, requests
from typing import Optional, List, Dict, Any
from youtube_transcript_api import YouTubeTranscriptApi

def extract_video_id(url: str) -> Optional[str]:
    for pat in (
        r"(?:youtube\.com\/watch\?v=|youtube\.com\/embed\/|youtube\.com\/v\/|youtu\.be\/)([a-zA-Z0-9_-]{11})",
        r"(?:youtube\.com\/shorts\/)([a-zA-Z0-9_-]{11})",
    ):
        m = re.search(pat, url or "")
        if m:
            return m.group(1)
    return None

def resolve_channel_id(channel_input: str) -> Optional[str]:
    s = (channel_input or "").strip()
    if re.fullmatch(r"UC[a-zA-Z0-9_-]{22}", s):
        return s
    m = re.search(r"(UC[a-zA-Z0-9_-]{22})", s)
    if m:
        return m.group(1)
    handle = s if s.startswith("@") else None
    if not handle:
        hm = re.search(r"youtube\.com\/(@[a-zA-Z0-9_.-]+)", s)
        if hm:
            handle = hm.group(1)
    if handle:
        try:
            r = requests.get(f"https://www.youtube.com/{handle}", headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            for pat in (r'"externalId":"(UC[a-zA-Z0-9_-]{22})"', r'channel_id=(UC[a-zA-Z0-9_-]{22})'):
                cm = re.search(pat, r.text)
                if cm:
                    return cm.group(1)
        except Exception as e:
            print(f"Handle resolve error ({handle}): {e}")
    return None

def fetch_channel_rss_feed(channel_input: str, limit: int = 8) -> List[Dict[str, Any]]:
    cid = resolve_channel_id(channel_input)
    if not cid:
        print(f"Could not resolve UC channel ID for: {channel_input}")
        return []
    try:
        r = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}", timeout=25)
        r.raise_for_status()
    except Exception as e:
        print(f"RSS fetch error ({cid}): {e}")
        return []
    entries = []
    for em in re.finditer(r"<entry>(.*?)</entry>", r.text, re.DOTALL):
        block = em.group(1)
        vid_m = re.search(r"<yt:videoId>([a-zA-Z0-9_-]{11})</yt:videoId>", block)
        if not vid_m or "/shorts/" in block:
            continue
        t_m = re.search(r"<title>(.*?)</title>", block, re.DOTALL)
        p_m = re.search(r"<published>(.*?)</published>", block)
        vid = vid_m.group(1)
        entries.append({
            "video_id": vid,
            "title": html.unescape(t_m.group(1).strip()) if t_m else f"Video {vid}",
            "published": p_m.group(1).strip() if p_m else "",
            "url": f"https://www.youtube.com/watch?v={vid}",
        })
    return entries[:limit]

def fetch_video_title(video_id: str) -> str:
    try:
        r = requests.get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json", timeout=10)
        if r.status_code == 200:
            return r.json().get("title", f"Video {video_id}")
    except Exception:
        pass
    return f"Video {video_id}"

def fetch_transcript_with_timestamps(video_id: str) -> Optional[List[Dict[str, Any]]]:
    try:
        ytt = YouTubeTranscriptApi()
        t_list = ytt.list(video_id)
        tr = None
        for langs in (["en", "en-US"], ["fr"], ["es", "de"]):
            try:
                tr = t_list.find_transcript(langs)
                break
            except Exception:
                continue
        if tr is None:
            tr = next(iter(t_list))
        fetched = tr.fetch()
        out = []
        for seg in fetched:
            txt = seg.get("text", "") if isinstance(seg, dict) else getattr(seg, "text", "")
            st = seg.get("start", 0.0) if isinstance(seg, dict) else getattr(seg, "start", 0.0)
            dur = seg.get("duration", 0.0) if isinstance(seg, dict) else getattr(seg, "duration", 0.0)
            out.append({"text": str(txt).replace("\n", " ").strip(), "start": float(st), "duration": float(dur)})
        return out
    except Exception as e:
        print(f"Transcript fetch error ({video_id}): {e}")
        return None

def scout_video(url: str) -> Dict[str, Any]:
    vid = extract_video_id(url)
    if not vid:
        return {"error": f"Invalid YouTube URL: {url}", "url": url}
    segs = fetch_transcript_with_timestamps(vid)
    if not segs:
        return {"error": f"No transcript available for {vid}", "video_id": vid, "url": url}
    lines = [f"[{s['start']:.1f}s] {s['text']}" for s in segs]
    return {
        "video_id": vid,
        "url": url,
        "title": fetch_video_title(vid),
        "transcript": "\n".join(lines),
        "transcript_with_timestamps": segs,
    }

