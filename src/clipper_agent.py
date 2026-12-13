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
    s_pad = max(0.0, start_sec - 1.0)
    e_pad = end_sec + 1.0
    cmd = [
        sys.executable, "-m", "yt_dlp",
        "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "--download-sections", f"*{s_pad:.1f}-{e_pad:.1f}",
        "--force-keyframes-at-cuts",
        "-o", str(output_path),
        "--no-part", "--no-warnings",
    ]
    if cookies_path and Path(cookies_path).exists():
        cmd.extend(["--cookies", cookies_path])
    else:
        cmd.extend(["--extractor-args", "youtube:player_client=android,web"])
    cmd.append(url)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if res.returncode == 0 and output_path.exists():
        return output_path
    print(f"yt-dlp error: {res.stderr[-600:]}")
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

def build_ass_subtitle(segments: List[Dict[str, Any]], output_path: Path) -> Path:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
        "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Speech,Arial,62,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,420,1", "",
        "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    words = [w for seg in segments for w in seg.get("words", []) if w.get("word")]
    for i in range(0, len(words), 3):
        ch = words[i:i + 3]
        phrase = " ".join(x["word"].upper() for x in ch).replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{_ass_time(ch[0]['start'])},{_ass_time(ch[-1]['end'])},Speech,,0,0,0,,{phrase}")
    output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")
    return output_path

def render_vertical_clip(raw_path: Path, ass_path: Path, output_path: Path, prepend_climax_offset: float = 0.0) -> bool:
    tmp_ass = Path.cwd() / f"temp_yt_{os.getpid()}_{output_path.stem}.ass"
    try:
        shutil.copy2(ass_path, tmp_ass)
        if prepend_climax_offset > 3.0:
            # Prepend 2.2s climax punch before full context
            fc = (
                f"[0:v]trim=start={prepend_climax_offset}:end={prepend_climax_offset+2.2},setpts=PTS-STARTPTS,"
                f"fps=30,scale=1080:1920:force_original_aspect_ratio=increase,scale=iw*1.08:ih*1.08:flags=bilinear,crop=1080:1920,format=yuv420p,setsar=1[vh];"
                f"[0:v]trim=start=0,setpts=PTS-STARTPTS,fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,format=yuv420p,setsar=1[vb];"
                f"[0:a]atrim=start={prepend_climax_offset}:end={prepend_climax_offset+2.2},asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[ah];"
                f"[0:a]atrim=start=0,asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[ab];"
                f"[vh][vb]concat=n=2:v=1:a=0[v_raw];[ah][ab]concat=n=2:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[a_out];[v_raw]ass={tmp_ass.name}[v_out]"
            )
        else:
            fc = (
                f"[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,scale=iw*1.08:ih*1.08:flags=bilinear,crop=1080:1920,format=yuv420p,setsar=1[v_raw];"
                f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=11[a_out];"
                f"[v_raw]ass={tmp_ass.name}[v_out]"
            )
        cmd = ["ffmpeg", "-y", "-i", str(raw_path), "-filter_complex", fc, "-map", "[v_out]", "-map", "[a_out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(output_path)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if res.returncode == 0 and output_path.exists():
            return True
        print(f"FFmpeg render error: {res.stderr[-800:]}")
        return False
    finally:
        if tmp_ass.exists():
            try: tmp_ass.unlink()
            except Exception: pass

def run_clipper_pipeline(video_id: str, clip_proposal: Dict[str, Any], max_clips: int = 1) -> Dict[str, Any]:
    cookies_path = get_api_keys().get("yt_cookies_path")
    st, en = float(clip_proposal["start_sec"]), float(clip_proposal["end_sec"])
    climax_rel = max(0.0, float(clip_proposal.get("climax_hook_sec", st)) - st)
    raw = RAW_CLIPS_DIR / f"{video_id}_{int(st)}_{int(en)}.mp4"
    out = READY_TO_POST_DIR / f"{video_id}_{int(st)}_{int(en)}.mp4"
    if not download_video_segment(video_id, st, en, raw, cookies_path):
        return {"video_id": video_id, "clips_processed": 0, "clips": []}
    segs = transcribe_numpy_whisper(raw)
    ass = build_ass_subtitle(segs, raw.with_suffix(".ass"))
    ok = render_vertical_clip(raw, ass, out, prepend_climax_offset=climax_rel)
    try: raw.unlink()
    except Exception: pass
    if not ok:
        return {"video_id": video_id, "clips_processed": 0, "clips": []}
    return {
        "video_id": video_id,
        "clips_processed": 1,
        "clips": [{**clip_proposal, "output_path": str(out), "duration": en - st}],
    }

