import os, sys, wave, shutil, subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List
import numpy as np

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR
else:
    from src.config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR

def download_video_segment(video_id: str, start_sec: float, end_sec: float, output_path: Path, cookies_path: Optional[str] = None) -> Optional[Path]:
    url = f"https://www.youtube.com/watch?v={video_id}"
    s_pad, e_pad = max(0.0, start_sec - 0.5), end_sec + 0.5
    dur = max(2.0, e_pad - s_pad)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Attempt 1: yt-dlp --download-sections (without --force-keyframes-at-cuts which triggers Invalid argument on long streams)
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/bv*[height<=720]+ba/b",
        "--merge-output-format", "mp4",
        "--download-sections", f"*{s_pad:.1f}-{e_pad:.1f}",
        "-o", str(output_path),
        "--no-part", "--no-warnings",
    ]
    if cookies_path and Path(cookies_path).exists():
        cmd.extend(["--cookies", cookies_path])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=420)
    if res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 10000:
        return output_path
    print(f"yt-dlp sections fallback triggered: {res.stderr[-300:]}")
    try:
        output_path.unlink(missing_ok=True)
    except Exception:
        pass

    # Attempt 2: Direct stream URLs via yt-dlp -g + ffmpeg HTTP range seek
    g_cmd = [
        sys.executable, "-m", "yt_dlp",
        "-g", "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b",
        "--no-warnings",
    ]
    if cookies_path and Path(cookies_path).exists():
        g_cmd.extend(["--cookies", cookies_path])
    g_cmd.append(url)
    g_res = subprocess.run(g_cmd, capture_output=True, text=True, timeout=120)
    stream_urls = [u.strip() for u in g_res.stdout.splitlines() if u.strip().startswith("http")]
    if stream_urls:
        ff_cmd = ["ffmpeg", "-y"]
        for su in stream_urls[:2]:
            ff_cmd.extend(["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5", "-ss", f"{s_pad:.2f}", "-t", f"{dur:.2f}", "-i", su])
        if len(stream_urls) >= 2:
            ff_cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
        ff_cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-c:a", "aac", "-b:a", "128k", str(output_path)])
        f_res = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=300)
        if f_res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 10000:
            return output_path
        print(f"ffmpeg direct seek error: {f_res.stderr[-500:]}")

    # Attempt 3: Standard cached yt-dlp download (<=720p) + ffprobe duration clamp + local ffmpeg trim
    cache_full = output_path.parent / f"_full_{video_id}.mp4"
    if not cache_full.exists() or cache_full.stat().st_size < 50000:
        dl_cmd = [
            sys.executable, "-m", "yt_dlp",
            "-f", "b[height<=720][ext=mp4]/bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=480]/b",
            "--merge-output-format", "mp4",
            "-o", str(cache_full),
            "--no-part", "--no-warnings",
        ]
        if cookies_path and Path(cookies_path).exists():
            dl_cmd.extend(["--cookies", cookies_path])
        dl_cmd.append(url)
        dl_res = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=600)
        if dl_res.returncode != 0 or not cache_full.exists():
            print(f"Full yt-dlp fallback error: {dl_res.stderr[-400:]}")
            return None
    pr = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(cache_full)],
        capture_output=True, text=True
    )
    real_dur = float(pr.stdout.strip() or 0)
    if real_dur > 5.0 and s_pad >= real_dur - 3.0:
        print(f"Adjusting out-of-range timestamp {s_pad:.1f}s for video duration {real_dur:.1f}s")
        s_pad = max(0.0, real_dur * 0.35)
        dur = min(dur, max(5.0, real_dur - s_pad - 1.0))
    trim_res = subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{s_pad:.2f}", "-i", str(cache_full), "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-c:a", "aac", "-b:a", "128k", str(output_path)],
        capture_output=True, text=True, timeout=300
    )
    if trim_res.returncode == 0 and output_path.exists() and output_path.stat().st_size > 10000:
        return output_path
    print(f"Local trim error: {trim_res.stderr[-400:]}")
    return None

def transcribe_numpy_whisper(video_path: Path) -> List[Dict[str, Any]]:
    wav_path = video_path.with_suffix(".tmp16k.wav")
    try:
        r = subprocess.run(["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", "-acodec", "pcm_s16le", str(wav_path)], capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not wav_path.exists():
            return []
        with wave.open(str(wav_path), "rb") as wf:
            audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        from faster_whisper import WhisperModel
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segs, _ = model.transcribe(audio, word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
        return [
            {
                "start": float(s.start), "end": float(s.end), "text": (s.text or "").strip(),
                "words": [{"word": getattr(w, "word", "").strip(), "start": float(getattr(w, "start", 0.0)), "end": float(getattr(w, "end", 0.0))} for w in (getattr(s, "words", None) or [])],
            }
            for s in segs
        ]
    except Exception as e:
        print(f"Whisper error: {e}")
        return []
    finally:
        if wav_path.exists():
            try: wav_path.unlink()
            except Exception: pass

def _ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    return f"{int(sec // 3600)}:{int((sec % 3600) // 60):02d}:{sec % 60:05.2f}"

def build_ass_subtitle(segments: List[Dict[str, Any]], output_path: Path, shift_sec: float = 0.0) -> Path:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
        "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Speech,Arial,62,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,600,1", "",
        "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    words = [w for seg in segments for w in seg.get("words", []) if w.get("word")]
    for i in range(0, len(words), 3):
        ch = words[i:i + 3]
        phrase = " ".join(x["word"].upper() for x in ch).replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{_ass_time(ch[0]['start'] + shift_sec)},{_ass_time(ch[-1]['end'] + shift_sec)},Speech,,0,0,0,,{phrase}")
    output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")
    return output_path

def render_vertical_clip(raw_path: Path, ass_path: Path, output_path: Path, prepend_climax_offset: float = 0.0, logo_path: Optional[str] = None, logo_pos: str = "top-left") -> bool:
    tmp_ass = Path.cwd() / f"temp_yt_{os.getpid()}_{output_path.stem}.ass"
    try:
        shutil.copy2(ass_path, tmp_ass)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(raw_path)],
            capture_output=True, text=True
        )
        has_audio = bool(probe.stdout.strip())
        use_logo = bool(logo_path and Path(logo_path).exists())
        v_end_label = "[v_sub]" if use_logo else "[v_out]"

        if prepend_climax_offset > 3.0 and has_audio:
            fc = (
                f"[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,format=yuv420p,setsar=1,split[vbase1][vbase2];"
                f"[vbase1]trim=start={prepend_climax_offset}:end={prepend_climax_offset+2.2},setpts=PTS-STARTPTS,scale=iw*1.08:ih*1.08:flags=bilinear,crop=1080:1920[vh];"
                f"[vbase2]trim=start=0,setpts=PTS-STARTPTS[vb];"
                f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit[abase1][abase2];"
                f"[abase1]atrim=start={prepend_climax_offset}:end={prepend_climax_offset+2.2},asetpts=PTS-STARTPTS[ah];"
                f"[abase2]atrim=start=0,asetpts=PTS-STARTPTS[ab];"
                f"[vh][vb]concat=n=2:v=1:a=0[v_raw];[ah][ab]concat=n=2:v=0:a=1,volume=1.25[a_out];[v_raw]ass={tmp_ass.name}{v_end_label}"
            )
        else:
            audio_part = "[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.25[a_out];" if has_audio else ""
            fc = (
                f"[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,scale=iw*1.06:ih*1.06:flags=bilinear,crop=1080:1920,format=yuv420p,setsar=1[v_raw];"
                f"{audio_part}"
                f"[v_raw]ass={tmp_ass.name}{v_end_label}"
            )

        cmd = ["ffmpeg", "-y", "-i", str(raw_path)]
        if use_logo:
            xy = {
                "top-left": "48:72",
                "top-right": "W-w-48:72",
                "bottom-left": "48:H-h-180",
                "bottom-right": "W-w-48:H-h-180",
            }.get((logo_pos or "top-left").lower(), "48:72")
            fc += f";[1:v]format=rgba,scale=260:130:force_original_aspect_ratio=decrease[logo];[v_sub][logo]overlay={xy}:eof_action=repeat[v_out]"
            cmd.extend(["-i", str(logo_path)])

        cmd.extend(["-filter_complex", fc, "-map", "[v_out]"])
        if has_audio:
            cmd.extend(["-map", "[a_out]", "-c:a", "aac", "-b:a", "128k"])
        cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-movflags", "+faststart", str(output_path)])

        res = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if res.returncode == 0 and output_path.exists():
            return True
        print(f"FFmpeg render error: {res.stderr[-800:]}")
        return False
    finally:
        if tmp_ass.exists():
            try: tmp_ass.unlink()
            except Exception: pass

def run_clipper_pipeline(video_id: str, clip_proposal: Dict[str, Any], max_clips: int = 1, logo_path: Optional[str] = None, logo_pos: str = "top-left", no_climax_prepend: bool = False) -> Dict[str, Any]:
    cookies_path = get_api_keys().get("yt_cookies_path")
    st, en = float(clip_proposal["start_sec"]), float(clip_proposal["end_sec"])
    climax_rel = 0.0 if no_climax_prepend else max(0.0, float(clip_proposal.get("climax_hook_sec", st)) - st)
    raw = RAW_CLIPS_DIR / f"{video_id}_{int(st)}_{int(en)}.mp4"
    out = READY_TO_POST_DIR / f"{video_id}_{int(st)}_{int(en)}.mp4"
    if not download_video_segment(video_id, st, en, raw, cookies_path):
        return {"video_id": video_id, "clips_processed": 0, "clips": []}
    segs = transcribe_numpy_whisper(raw)
    shift = 2.2 if climax_rel > 3.0 else 0.0
    ass = build_ass_subtitle(segs, raw.with_suffix(".ass"), shift_sec=shift)
    ok = render_vertical_clip(raw, ass, out, prepend_climax_offset=climax_rel, logo_path=logo_path, logo_pos=logo_pos)
    try: raw.unlink()
    except Exception: pass
    if not ok:
        return {"video_id": video_id, "clips_processed": 0, "clips": []}
    return {"video_id": video_id, "clips_processed": 1, "clips": [{**clip_proposal, "output_path": str(out), "duration": en - st}]}

