#!/usr/bin/env python3
import argparse, json, sys, os, subprocess, tempfile, shutil
from pathlib import Path
from typing import Optional, Dict, Any, List

_root = Path(__file__).parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from config import get_campaign_by_id, get_active_campaigns, PROCESSED_FILE, RAW_CLIPS_DIR
from scout_agent import extract_video_id, scout_video, fetch_channel_rss_feed
from hook_agent import generate_hook_agent_output
from clipper_agent import run_clipper_pipeline
from notifier_agent import send_clipped_video
from mashup_agent import transcribe_with_faster_whisper, propose_creator_candidates, propose_screen_candidates, score_candidates_virality, render_v2_mashup, has_audio_stream, send_mashup_to_telegram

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
    
    # Append to processed_videos.json
    seen = load_processed()
    if vid not in seen:
        seen.append(vid)
        save_processed(seen)
        
    print(f"Done: {len(processed)} clip(s) rendered.")
    return 0 if processed else 1

def run_export_plan(url: str, campaign_id: str, max_clips: int, plan_file: str) -> int:
    vid = extract_video_id(url)
    if not vid:
        print(f"Error: invalid YouTube URL: {url}")
        return 1
    camp = get_campaign_by_id(campaign_id)
    if not camp:
        print(f"Error: Campaign {campaign_id} not found")
        return 1
    scout = scout_video(url)
    transcript = scout.get("transcript")
    ts_segs = scout.get("transcript_with_timestamps")
    hooks = generate_hook_agent_output(transcript, ts_segs, camp, max_clips, video_url=url)
    
    plan = {
        "video_id": vid,
        "url": url,
        "campaign_id": campaign_id,
        "clips": hooks.get("clips", [])
    }
    with open(plan_file, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2)
    print(f"Plan exported to {plan_file}")
    return 0

def run_render_plan(plan_file: str, notify: bool) -> int:
    if not os.path.exists(plan_file):
        print(f"Error: plan file {plan_file} not found")
        return 1
    with open(plan_file, "r", encoding="utf-8") as f:
        plan = json.load(f)
    
    vid = plan["video_id"]
    camp = get_campaign_by_id(plan["campaign_id"])
    processed_clips = []
    for clip in plan["clips"]:
        res = run_clipper_pipeline(vid, clip, 1)
        processed_clips.extend(res.get("clips", []))
    
    if notify and processed_clips:
        for c in processed_clips:
            send_clipped_video(Path(c["output_path"]), c, camp, vid)
            
    seen = load_processed()
    if vid not in seen:
        seen.append(vid)
        save_processed(seen)
    return 0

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

def download_twitch_video(url: str, out_dir: Path) -> Optional[Path]:
    """Download Twitch VOD or clip using yt-dlp."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(out_dir / "%(id)s.%(ext)s")
    cmd = [
        "yt-dlp", "--no-warnings", "-v",
        "--format", "bv+b",
        "--merge-output-format", "mp4",
        "-o", out_template,
        url
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode == 0:
            # Find the downloaded file
            files = list(out_dir.glob("*.mp4"))
            if files:
                return files[0]
        print(f"yt-dlp error: {result.stderr[-1000:]}")
        return None
    except Exception as e:
        print(f"Error downloading Twitch video: {e}")
        return None

def download_gdrive_folder(url: str, out_dir: Path) -> List[Path]:
    """Download Google Drive folder/files using gdown."""
    import gdown
    out_dir.mkdir(parents=True, exist_ok=True)
    downloaded = []
    try:
        # Get folder ID from URL
        import re
        match = re.search(r"/folders/([a-zA-Z0-9-_]+)", url)
        if match:
            folder_id = match.group(1)
            # Download folder
            cmd = ["gdown", "--folder", f"https://drive.google.com/uc?id={folder_id}", "-O", str(out_dir)]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        else:
            # Try as file
            cmd = ["gdown", url, "-O", str(out_dir)]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        
        downloaded = list(out_dir.rglob("*.mp4"))
        return downloaded
    except Exception as e:
        print(f"Error downloading Google Drive: {e}")
        return downloaded

def run_cloud_source(url: str, campaign_id: str, max_clips: int, dry_run: bool, notify: bool) -> int:
    """Process Twitch or Google Drive source."""
    camp = get_campaign_by_id(campaign_id)
    if not camp:
        print(f"Error: Campaign {campaign_id} not found")
        return 1
    
    print(f"=== Cloud Source Pipeline | {camp.get('name')} ===")
    
    out_dir = RAW_CLIPS_DIR / campaign_id
    downloaded_files = []
    
    if "twitch.tv" in url.lower():
        print("Downloading Twitch video...")
        downloaded_files = [download_twitch_video(url, out_dir)] if not dry_run else []
        if not downloaded_files or not downloaded_files[0]:
            print("Failed to download Twitch video")
            return 1
    elif "drive.google.com" in url or "gdrive" in url.lower():
        print("Downloading Google Drive files...")
        downloaded_files = download_gdrive_folder(url, out_dir) if not dry_run else []
        if not downloaded_files:
            print("No files downloaded from Google Drive")
            return 1
    else:
        print("Error: Unsupported URL type (only Twitch and Google Drive supported)")
        return 1
    
    if dry_run:
        print("Dry run complete - no rendering")
        return 0
    
    # Process as mashup or single clip
    c_dir = out_dir
    s_dir = out_dir / "screens"
    s_dir.mkdir(exist_ok=True)
    
    # Move/rename files for mashup structure
    for f in downloaded_files:
        if f.suffix == ".mp4":
            shutil.move(str(f), str(c_dir / f.name))
    
    # Check if single video or needs mashup
    if len(downloaded_files) == 1:
        # Single video - use clipper_agent for hook-based clipping
        print("Single video detected - using clip mode...")
        video_path = list(c_dir.glob("*.mp4"))[0]
        segments = transcribe_with_faster_whisper(video_path)
        candidates = propose_creator_candidates(video_path, segments or [], 6.0)
        
        if not candidates:
            print("No clip candidates found")
            return 1
        
        # Score and select top clips
        scored = []
        for can in candidates:
            dur = sum(e - s for s, e in can["cuts"])
            if dur >= 4.0:
                scored.append({"creator_file": video_path, "cuts": can["cuts"], "duration": dur, "virality_score": 75, "text": can["text"]})
        if not scored:
            print("No valid clips")
            return 1
        
        scored.sort(key=lambda x: x["duration"], reverse=True)[:max_clips]
        
        # Render clips
        processed = []
        for i, clip in enumerate(scored[:max_clips]):
            cut_start, cut_end = clip["cuts"][0]
            suffix = "_t" if i == 0 else f"_t{i+1}"
            out_path = RAW_CLIPS_DIR.parent / "ready_to_post" / f"{campaign_id}{suffix}.mp4"
            
            # Simple render
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(cut_start), "-i", str(clip["creator_file"]),
                "-t", str(cut_end - cut_start),
                "-vf", "fps=30,format=yuv420p,setsar=1,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                "-c:a", "aac", "-b:a", "128k",
                str(out_path)
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if result.returncode == 0 and out_path.exists():
                processed.append(str(out_path))
                print(f"Rendered: {out_path}")
        
        if processed and notify:
            for p in processed:
                send_clipped_video(Path(p), {"output_path": p, "suffix": Path(p).suffix}, camp, "")
        
        # Mark as processed
        seen = load_processed()
        vid = url.split("/")[-1] if "/" in url else "cloud_source"
        if vid not in seen:
            seen.append(vid)
            save_processed(seen)
        
        return 0 if processed else 1
    else:
        # Multiple files - use mashup
        print("Multiple files detected - using mashup mode...")
        from mashup_agent import process_mashup_campaign
        res = process_mashup_campaign(camp, max_clips, dry_run=False)
        if notify and res.get("cuts_generated", 0) > 0:
            send_mashup_to_telegram(res, camp)
        return 0

def main() -> int:
    p = argparse.ArgumentParser(description="Whop Clipping Pipeline")
    p.add_argument("--mode", choices=["clip", "mashup", "auto-scout", "render-plan", "cloud-source"], default="auto-scout")
    p.add_argument("--url", type=str, default="")
    p.add_argument("--campaign-id", type=str, default=None)
    p.add_argument("--max-clips", type=int, default=0)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-notify", action="store_true")
    p.add_argument("--export-plan", type=str, default=None)
    p.add_argument("--plan-file", type=str, default=None)
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()

    if args.export_plan:
        if not args.url or not args.campaign_id:
            print("Error: --url and --campaign-id required for export-plan")
            return 1
        return run_export_plan(args.url, args.campaign_id, args.max_clips or 2, args.export_plan)
        
    if args.mode == "render-plan":
        if not args.plan_file:
            print("Error: --plan-file required for render-plan")
            return 1
        return run_render_plan(args.plan_file, not args.no_notify)

    if args.mode == "mashup":
        from mashup_agent import run_mashup_pipeline
        if not args.campaign_id:
            print("Error: --campaign-id required for mashup")
            return 1
        res = run_mashup_pipeline(args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)
        return 0 if "error" not in res else 1
    if args.mode == "cloud-source":
        if not args.url or not args.campaign_id:
            print("Error: --url and --campaign-id required for cloud-source mode")
            return 1
        return run_cloud_source(args.url, args.campaign_id, args.max_clips or 1, args.dry_run, not args.no_notify)
    if args.mode == "auto-scout":
        return run_auto_scout(args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)
    if not args.url:
        print("Error: --url required for clip mode")
        return 1
    return run_clip_pipeline(args.url, args.campaign_id, args.max_clips or 2, args.dry_run, not args.no_notify)

if __name__ == "__main__":
    sys.exit(main())