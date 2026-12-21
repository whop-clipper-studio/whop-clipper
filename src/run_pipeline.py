#!/usr/bin/env python3
import argparse, json, os, re, sys, subprocess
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
from logo_utils import extract_logo_config, resolve_logo_asset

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
    camp = get_campaign_by_id(campaign_id) if campaign_id else None
    if not camp and campaign_id == "custom":
        cp = os.environ.get("CUSTOM_PROMPT", "").strip()
        tags = [t for t in re.findall(r"#[A-Za-z0-9_]+", cp) if t.lower() != "#ad"][:5] or ["#Shorts"]
        clean_cap = "Watch till the end!"
        camp = {
            "id": "custom",
            "name": "Custom YouTube Campaign",
            "platform": "contentrewards",
            "cpm_usd": 1.5,
            "min_views": 1000,
            "required_hashtags": tags,
            "rules": {"min_duration": 15, "max_duration": 48, "vertical_only": True, "default_caption": clean_cap},
            "no_ads": True
        }
    if not camp:
        camp = (get_active_campaigns() or [None])[0]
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
    vid, cid = plan["video_id"], plan.get("campaign_id", "custom")
    camp = get_campaign_by_id(cid)
    if not camp and cid == "custom":
        cp = os.environ.get("CUSTOM_PROMPT", "").strip()
        tags = [t for t in re.findall(r"#[A-Za-z0-9_]+", cp) if t.lower() != "#ad"][:5] or ["#Shorts"]
        clean_cap = "Watch till the end!"
        camp = {
            "id": "custom",
            "name": "Custom YouTube Campaign",
            "platform": "contentrewards",
            "cpm_usd": 1.5,
            "min_views": 1000,
            "required_hashtags": tags,
            "rules": {"min_duration": 15, "max_duration": 48, "vertical_only": True, "default_caption": clean_cap},
            "no_ads": True
        }
    if not camp:
        print(f"Error: campaign not found: {cid}")
        return 1
    cp_env = os.environ.get("CUSTOM_PROMPT", "")
    logo_cfg = plan.get("logo_config") or extract_logo_config(cp_env)
    logo_path = None
    if logo_cfg.get("logo_url"):
        logo_path = resolve_logo_asset(logo_cfg["logo_url"], str(RAW_CLIPS_DIR / cid), logo_cfg.get("preferred_match", ""))
        print(f"Using campaign logo: {logo_path} ({logo_cfg.get('logo_pos', 'top-left')})")
    cp_low = cp_env.lower()
    no_climax = any(k in cp_low for k in ("never cut", "never jump-cut", "no_climax_prepend", "uninterrupted"))
    processed = []
    for clip in plan.get("clips", []):
        print(f"Rendering [{clip.get('start_sec')}-{clip.get('end_sec')}s] Score {clip.get('virality_score', 0)}/100...")
        res = run_clipper_pipeline(vid, clip, 1, logo_path=logo_path, logo_pos=logo_cfg.get("logo_pos", "top-left"), no_climax_prepend=no_climax)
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
    from logo_utils import extract_logo_config
    camp = get_campaign_by_id(campaign_id)
    if not camp and campaign_id == "custom":
        cp = os.environ.get("CUSTOM_PROMPT", "").strip()
        tags = [t for t in re.findall(r"#[A-Za-z0-9_]+", cp) if t.lower() != "#ad"][:5] or ["#Shorts"]
        clean_cap = "Extreme wild mad honey harvest in Nepal!" if "mad honey" in cp.lower() else "Watch till the end!"
        camp = {
            "id": "custom",
            "name": "Mad Honey Hunters" if "mad honey" in cp.lower() else "Custom Cloud Campaign",
            "platform": "contentrewards",
            "cpm_usd": 1.5,
            "min_views": 1000,
            "required_hashtags": tags,
            "rules": {"min_duration": 15, "max_duration": 48, "vertical_only": True, "default_caption": clean_cap},
        }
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
        logo_config = extract_logo_config(os.environ.get("CUSTOM_PROMPT", ""))
        hooks = generate_hook_agent_output(transcript, [{"text": s["text"], "start": s["start"], "duration": s["end"] - s["start"]} for s in segs], camp, max_clips)
        if logo_config['logo_url']:
            hooks["logo_config"] = logo_config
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
        if campaign_id == "hintora_ai":
            from mashup_agent import run_mashup_pipeline
            res = run_mashup_pipeline(campaign_id, max_clips, False, notify)
            return 0 if "error" not in res else 1
        media_files = sorted([f for f in out_dir.rglob("*") if f.is_file() and f.stat().st_size > 1000000 and f.suffix.lower() in ('.mp4', '.mov', '.mkv', '.webm', '.m4v', '')], key=lambda x: x.stat().st_size, reverse=True)
        print(f"Found {len(media_files)} Drive video files in {out_dir}", flush=True)
        if not media_files:
            print("No video files found in downloaded Drive folder.", flush=True)
            return 1
        cprompt = os.environ.get("CUSTOM_PROMPT", "").lower()
        forbid = ["high", "drug", "trip", "potent", "psychedelic", "buzz", "toxic", "intoxicated", "hallucinate"] if ("mad honey" in cprompt or "mad_honey" in campaign_id or "hallucinate" in cprompt) else []
        rendered = []
        n_target = max(1, int(max_clips or 2))
        for m_idx, src_mp4 in enumerate(media_files[:n_target]):
            print(f"Processing Drive file {m_idx+1}: {src_mp4.name}", flush=True)
            pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(src_mp4)], capture_output=True, text=True, timeout=30)
            total_dur = float((pr.stdout or "").strip() or 40.0)
            st = 2.0 if total_dur <= 35.0 else round(min(15.0, total_dur * 0.25), 1)
            dur = min(22.0, max(12.0, total_dur - st - 0.5))
            sub_raw = out_dir / f"gd_seg_{m_idx}.mp4"
            subprocess.run(["ffmpeg", "-y", "-ss", str(st), "-i", str(src_mp4), "-t", str(dur), "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", str(sub_raw)], capture_output=True, timeout=180)
            if not sub_raw.exists():
                continue
            c_segs = transcribe_numpy_whisper(sub_raw)
            if forbid and c_segs:
                c_segs = [s for s in c_segs if not any(bw in s.get("text", "").lower() for bw in forbid)]
            ass = sub_raw.with_suffix(".ass")
            if c_segs:
                ass = build_ass_subtitle(c_segs, ass)
            else:
                ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,60,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,0,2,20,20,600,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n", encoding="utf-8")
            out_final = READY_TO_POST_DIR / f"{campaign_id}_gd_{m_idx+1}.mp4"
            if render_vertical_clip(sub_raw, ass, out_final, prepend_climax_offset=0.0):
                rendered.append({"title": f"{src_mp4.stem[:38]}", "output_path": str(out_final), "duration": dur, "virality_score": 88, "caption": camp.get("rules", {}).get("default_caption", ""), "hashtags": camp.get("required_hashtags", ["#Shorts"])})
        if notify:
            for c in rendered:
                send_clipped_video(Path(c["output_path"]), c, camp)
        return 0 if rendered else 1
    if url.lower().startswith("http"):
        import requests
        if dry_run:
            print(f"[DRY RUN] Would download and clip direct media: {url[:80]}...")
            return 0
        src_mp4 = out_dir / "direct_source.mp4"
        print(f"Downloading direct cloud video for {campaign_id}...")
        try:
            with requests.get(url, stream=True, timeout=180) as r:
                r.raise_for_status()
                with open(src_mp4, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
        except Exception as e:
            print(f"Direct download error: {e}")
            return 1
        if not src_mp4.exists() or src_mp4.stat().st_size < 10000:
            print("Downloaded file invalid or empty.")
            return 1
        segs = transcribe_numpy_whisper(src_mp4)
        transcript = "\n".join(f"[{s['start']:.1f}s] {s['text']}" for s in segs) if segs else ""
        logo_config = extract_logo_config(os.environ.get("CUSTOM_PROMPT", ""))
        hooks = generate_hook_agent_output(transcript, [{"text": s["text"], "start": s["start"], "duration": s["end"] - s["start"]} for s in segs], camp, max_clips)
        if logo_config['logo_url']:
            hooks["logo_config"] = logo_config if transcript.strip() else {"clips": []}
        clips = hooks.get("clips", [])
        if not clips:
            pr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(src_mp4)], capture_output=True, text=True, timeout=30)
            total_dur = float(pr.stdout.strip() or 60.0)
            n = max(1, min(int(max_clips or 2), 4))
            win = 22.0
            step = max(win + 2.0, (total_dur - win - 6.0) / max(1, n))
            clips = []
            for i in range(n):
                st = round(min(max(4.0, 4.0 + i * step), max(4.0, total_dur - win - 1.0)), 1)
                en = round(min(st + win, total_dur - 0.5), 1)
                if en - st >= 12.0:
                    clips.append({
                        "title": f"{camp.get('name', campaign_id)} Highlight #{i+1}",
                        "start_sec": st,
                        "end_sec": en,
                        "climax_hook_sec": st,
                        "virality_score": 88 - i * 2,
                        "caption": camp.get("rules", {}).get("default_caption", f"{camp.get('name')} looks incredible!"),
                        "hashtags": camp.get("required_hashtags", ["#Ad", "#Shorts"]),
                    })
        rendered = []
        for idx, clip in enumerate(clips[:int(max_clips or 2)]):
            st, en = float(clip["start_sec"]), float(clip["end_sec"])
            sub_raw = out_dir / f"direct_seg_{idx}.mp4"
            subprocess.run(["ffmpeg", "-y", "-ss", str(st), "-i", str(src_mp4), "-t", str(en - st), "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-c:a", "aac", str(sub_raw)], capture_output=True, timeout=180)
            if not sub_raw.exists():
                continue
            c_segs = transcribe_numpy_whisper(sub_raw)
            ass = sub_raw.with_suffix(".ass")
            if c_segs:
                ass = build_ass_subtitle(c_segs, ass)
            else:
                ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,60,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,3,0,2,20,20,600,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n", encoding="utf-8")
            out_final = READY_TO_POST_DIR / f"{campaign_id}_cloud_{idx+1}.mp4"
            if render_vertical_clip(sub_raw, ass, out_final, prepend_climax_offset=0.0):
                rendered.append({**clip, "output_path": str(out_final), "duration": en - st})
        if notify:
            for c in rendered:
                send_clipped_video(Path(c["output_path"]), c, camp)
        return 0 if rendered else 1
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

    plan = build_youtube_plan(target_url, target_camp, args.max_clips)
    if "error" in plan:
        print(f"Error: {plan['error']}")
        return 1

    if args.export_plan:
        logo_config = extract_logo_config(os.environ.get("CUSTOM_PROMPT", ""))
        if logo_config['logo_url']:
            plan['logo_config'] = logo_config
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





