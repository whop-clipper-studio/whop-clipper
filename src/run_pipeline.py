#!/usr/bin/env python3
import argparse, json, sys
from pathlib import Path
from typing import Optional

_root = Path(__file__).parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from config import get_campaign_by_id, get_active_campaigns, PROCESSED_FILE
from scout_agent import extract_video_id, scout_video, fetch_channel_rss_feed
from hook_agent import generate_hook_agent_output
from clipper_agent import run_clipper_pipeline
from notifier_agent import send_clipped_video

def load_processed() -> list:
    if PROCESSED_FILE.exists():
        try: return json.loads(PROCESSED_FILE.read_text(encoding="utf-8"))
        except Exception: return []
    return []

def save_processed(items: list) -> None:
    PROCESSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_FILE.write_text(json.dumps(items[-200:], indent=2), encoding="utf-8")

def run_clip_pipeline(url: str, campaign_id: Optional[str], max_clips: int, dry_run: bool, notify: bool) -> int:
    vid = extract_video_id(url)
    if not vid:
        print(f"Error: invalid YouTube URL: {url}")
        return 1
    camp = get_campaign_by_id(campaign_id) if campaign_id else (get_active_campaigns() or [None])[0]
    if not camp:
        print("Error: campaign not found")
        return 1
    print(f"=== YouTube Clip Pipeline | {camp.get('name')} | {vid} ===")
    scout = scout_video(url)
    transcript = scout.get("transcript")
    ts_segs = scout.get("transcript_with_timestamps")
    if not transcript:
        print(f"Notice: {scout.get('error', 'Transcript unavailable')} -> using Gemini Direct YouTube URL fallback")

    hooks = generate_hook_agent_output(transcript, ts_segs, camp, max_clips, video_url=url)
    if not hooks.get("clips"):
        print("No qualified clips generated")
        return 1
    if dry_run:
        print(json.dumps(hooks, indent=2))
        return 0
    processed = []
    for clip in hooks["clips"]:
        res = run_clipper_pipeline(vid, clip, 1)
        processed.extend(res.get("clips", []))
    if notify and processed:
        for c in processed:
            send_clipped_video(Path(c["output_path"]), c, camp, vid)
    print(f"Done: {len(processed)} clip(s) rendered.")
    return 0 if processed else 1

def run_auto_scout(campaign_id: Optional[str], max_clips: int, dry_run: bool, notify: bool) -> int:
    camps = [get_campaign_by_id(campaign_id)] if campaign_id else get_active_campaigns()
    seen = load_processed()
    for camp in camps:
        if not camp or not camp.get("source_channels"):
            continue
        for ch in camp["source_channels"]:
            if "UC_foundingsmenashow" in ch:
                ch = camp.get("rules", {}).get("source_channel", ch)
            for item in fetch_channel_rss_feed(ch, limit=5):
                if item["video_id"] in seen:
                    continue
                print(f"Auto-scout picked: {item['title']} ({item['url']})")
                rc = run_clip_pipeline(item["url"], camp["id"], max_clips, dry_run, notify)
                if rc == 0 and not dry_run:
                    seen.append(item["video_id"])
                    save_processed(seen)
                return rc
    print("No new YouTube videos found in active campaign channels.")
    return 0

def main() -> int:
    p = argparse.ArgumentParser(description="Whop Clipping Pipeline")
    p.add_argument("--mode", choices=["clip", "mashup", "auto-scout"], default="clip")
    p.add_argument("--url", type=str, default="")
    p.add_argument("--campaign-id", type=str, default=None)
    p.add_argument("--max-clips", type=int, default=0)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-notify", action="store_true")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()

    if args.mode == "mashup":
        from mashup_agent import run_mashup_pipeline
        if not args.campaign_id:
            print("Error: --campaign-id required for mashup")
            return 1
        res = run_mashup_pipeline(args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)
        return 0 if "error" not in res else 1
    if args.mode == "auto-scout":
        return run_auto_scout(args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)
    if not args.url:
        print("Error: --url required for clip mode")
        return 1
    return run_clip_pipeline(args.url, args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)

if __name__ == "__main__":
    sys.exit(main())
