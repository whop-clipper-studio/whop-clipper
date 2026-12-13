#!/usr/bin/env python3
import argparse, json, re, sys, subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List

_root = Path(__file__).parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from config import get_campaign_by_id, get_active_campaigns, PROCESSED_FILE, RAW_CLIPS_DIR, READY_TO_POST_DIR
from scout_agent import extract_video_id, scout_video, fetch_channel_rss_feed
from hook_agent import generate_hook_agent_output
# lazy import clipper_agent
from notifier_agent import send_clipped_video

def load_processed() -> list:
    if PROCESSED_FILE.exists():
        try: return json.loads(PROCESSED_FILE.read_text(encoding="utf-8"))
        except Exception: return []
    return []

def save_processed(items: list) -> None:
    PROCESSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_FILE.write_text(json.dumps(items[-200:], indent=2), encoding="utf-8")

def find_next_campaign_video(campaign_id: Optional[str]) -> Optional[Dict[str, str]]:
    camps = [get_campaign_by_id(campaign_id)] if campaign_id else get_active_campaigns()
    seen = load_processed()
    for camp in camps:
        if not camp or not camp.get("source_channels"):
            continue
        for ch in camp["source_channels"]:
            if "UC_foundingsmenashow" in ch:
                ch = camp.get("rules", {}).get("source_channel", ch)
            for item in fetch_channel_rss_feed(ch, limit=6):
                if item["video_id"] not in seen:
                    return {"url": item["url"], "campaign_id": camp["id"], "title": item["title"], "video_id": item["video_id"]}
    return None

def build_youtube_plan(url: str, campaign_id: Optional[str], max_clips: int) -> Dict[str, Any]:
    vid = extract_video_id(url)
    if not vid:
        return {"error": f"Invalid YouTube URL: {url}"}
    camp = get_campaign_by_id(campaign_id) if campaign_id else (get_active_campaigns() or [None])[0]
    if not camp:
        return {"error": "Campaign not found"}
    print(f"=== YouTube Scout Plan | {camp.get('name')} | {vid} ===")
    scout = scout_video(url)
    transcript, ts_segs = scout.get("transcript"), scout.get("transcript_with_timestamps")
    if not transcript:
        print(f"Notice: {scout.get('error', 'Transcript unavailable')} -> Gemini Direct YouTube URL fallback")
    hooks = generate_hook_agent_output(transcript, ts_segs, camp, max_clips, video_url=url)
    if not hooks.get("clips"):
        return {"error": "No qualified clips generated"}
    return {"video_id": vid, "url": url, "campaign_id": camp["id"], "clips": hooks["clips"]}

def render_from_plan(plan_file: str, notify: bool = True) -> int:
    from clipper_agent import run_clipper_pipeline
    p = Path(plan_file)
    if not p.exists():
        print(f"Error: plan file not found: {plan_file}")
        return 1
    plan = json.loads(p.read_text(encoding="utf-8"))
    vid, cid = plan["video_id"], plan["campaign_id"]
    camp = get_campaign_by_id(cid)
    if not camp:
        print(f"Error: campaign not found: {cid}")
        return 1
    processed = []
    for clip in plan.get("clips", []):
        print(f"Rendering [{clip.get('start_sec')}-{clip.get('end_sec')}s] Score {clip.get('virality_score', 0)}/100...")
        res = run_clipper_pipeline(vid, clip, 1)
        processed.extend(res.get("clips", []))
    if notify and processed:
        for c in processed:
            send_clipped_video(Path(c["output_path"]), c, camp, vid)
    if processed:
        seen = load_processed()
        if vid not in seen:
            seen.append(vid)
            save_processed(seen)
    print(f"Rendered {len(processed)} clip(s).")
    return 0 if processed else 1

def run_cloud_source(url: str, campaign_id: str, max_clips: int, dry_run: bool, notify: bool) -> int:
    from clipper_agent import transcribe_numpy_whisper, build_ass_subtitle, render_vertical_clip
    camp = get_campaign_by_id(campaign_id)
    if not camp:
        print(f"Error: Campaign {campaign_id} not found")
        return 1
    out_dir = RAW_CLIPS_DIR / campaign_id
    out_dir.mkdir(parents=True, exist_ok=True)
    if "twitch.tv" in url.lower():
        if dry_run:
            print(f"[DRY RUN] Would download & analyze Twitch source: {url}")
            return 0
        out_tpl = str(out_dir / "twitch_%(id)s.%(ext)s")
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio/best[ext=mp4]/best", "--merge-output-format", "mp4", "-o", out_tpl, url], capture_output=True, text=True, timeout=600)
        mp4s = sorted(out_dir.glob("twitch_*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)
        if r.returncode != 0 or not mp4s:
            print(f"Twitch download error: {r.stderr[-600:]}")
            return 1
        src_mp4 = mp4s[0]
        segs = transcribe_numpy_whisper(src_mp4)
        transcript = "\n".join(f"[{s['start']:.1f}s] {s['text']}" for s in segs)
        hooks = generate_hook_agent_output(transcript, [{"text": s["text"], "start": s["start"], "duration": s["end"] - s["start"]} for s in segs], camp, max_clips)
        rendered = []
        for idx, clip in enumerate(hooks.get("clips", [])):
            st, en = float(clip["start_sec"]), float(clip["end_sec"])
            sub_raw = out_dir / f"tw_seg_{idx}.mp4"
            subprocess.run(["ffmpeg", "-y", "-ss", str(st), "-i", str(src_mp4), "-t", str(en - st), "-c", "copy", str(sub_raw)], capture_output=True, timeout=120)
            c_segs = transcribe_numpy_whisper(sub_raw)
            ass = build_ass_subtitle(c_segs, sub_raw.with_suffix(".ass"))
            out_final = READY_TO_POST_DIR / f"{campaign_id}_twitch_{idx+1}.mp4"
            if render_vertical_clip(sub_raw, ass, out_final, prepend_climax_offset=max(0.0, float(clip.get("climax_hook_sec", st)) - st)):
                rendered.append({**clip, "output_path": str(out_final), "duration": en - st})
        if notify:
            for c in rendered:
                send_clipped_video(Path(c["output_path"]), c, camp)
        return 0 if rendered else 1
    if "drive.google.com" in url.lower():
        if dry_run:
            print(f"[DRY RUN] Would fetch Google Drive assets via gdown: {url}")
            return 0
        if "/folders/" in url:
            subprocess.run([sys.executable, "-m", "gdown", "--folder", url, "-O", str(out_dir)], check=False, timeout=300)
        else:
            subprocess.run([sys.executable, "-m", "gdown", "--fuzzy", url, "-O", str(out_dir) + "/"], check=False, timeout=300)
        from mashup_agent import run_mashup_pipeline
        res = run_mashup_pipeline(campaign_id, max_clips, False, notify)
        return 0 if "error" not in res else 1
    print("Error: URL must be twitch.tv or drive.google.com")
    return 1

def main() -> int:
    p = argparse.ArgumentParser(description="Whop Clipping Pipeline")
    p.add_argument("--mode", choices=["clip", "mashup", "auto-scout", "render-plan", "cloud-source"], default="auto-scout")
    p.add_argument("--url", type=str, default="")
    p.add_argument("--campaign-id", type=str, default=None)
    p.add_argument("--max-clips", type=int, default=0)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-notify", action="store_true")
    p.add_argument("--export-plan", type=str, default="")
    p.add_argument("--plan-file", type=str, default="")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()

    if args.mode == "mashup":
        from mashup_agent import run_mashup_pipeline
        if not args.campaign_id: return 1
        res = run_mashup_pipeline(args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)
        return 0 if "error" not in res else 1
    if args.mode == "render-plan":
        return render_from_plan(args.plan_file, not args.no_notify)
    if args.mode == "cloud-source":
        if not args.url or not args.campaign_id: return 1
        return run_cloud_source(args.url, args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)

    target_url, target_camp = args.url.strip(), args.campaign_id
    if args.mode == "auto-scout" and not target_url:
        picked = find_next_campaign_video(target_camp)
        if not picked:
            print("No new YouTube videos found in active campaign channels.")
            return 0
        print(f"Auto-scout picked: {picked['title']} ({picked['url']})")
        target_url, target_camp = picked["url"], picked["campaign_id"]

    if not target_url:
        print("Error: --url required for clip mode")
        return 1

    plan = build_youtube_plan(target_url, target_camp, args.max_clips or 1)
    if "error" in plan:
        print(f"Error: {plan['error']}")
        return 1

    if args.export_plan:
        Path(args.export_plan).write_text(json.dumps(plan, indent=2), encoding="utf-8")
        print(f"Exported plan to {args.export_plan}")
        return 0
    if args.dry_run:
        print(json.dumps(plan, indent=2))
        return 0

    tmp_plan = Path("temp_local_plan.json")
    tmp_plan.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return render_from_plan(str(tmp_plan), not args.no_notify)

if __name__ == "__main__":
    sys.exit(main())


