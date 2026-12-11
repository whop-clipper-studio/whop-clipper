import os, sys, json, wave, shutil, subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
import numpy as np
import requests

if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR, get_campaign_by_id
else:
    from src.config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR, get_campaign_by_id

def check_ffmpeg_available() -> bool:
    try:
        return subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10).returncode == 0
    except Exception:
        return False

def check_ffmpeg_libass() -> bool:
    try:
        return "ass" in subprocess.run(["ffmpeg", "-filters"], capture_output=True, text=True, timeout=30).stdout.lower()
    except Exception:
        return False

def has_audio_stream(video_path: Path) -> bool:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() == "audio"
    except Exception:
        return False

def get_video_info(video_path: Path) -> Dict[str, Any]:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,duration", "-of", "json", str(video_path)], capture_output=True, text=True, timeout=30)
        s = json.loads(r.stdout)["streams"][0]
        dur = float(s.get("duration") or 0)
        if dur <= 0:
            r2 = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)], capture_output=True, text=True, timeout=30)
            dur = float(r2.stdout.strip() or 0)
        return {"width": int(s.get("width", 1920)), "height": int(s.get("height", 1080)), "duration": dur}
    except Exception:
        return {"width": 1920, "height": 1080, "duration": 0.0}

def get_video_duration(video_path: Path) -> float:
    return get_video_info(video_path)["duration"]

def extract_wav_array(video_path: Path) -> Optional[np.ndarray]:
    wav_path = video_path.with_suffix(".tmp16k.wav")
    try:
        res = subprocess.run(["ffmpeg", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", "-acodec", "pcm_s16le", str(wav_path)], capture_output=True, text=True, timeout=120)
        if res.returncode != 0 or not wav_path.exists():
            return None
        with wave.open(str(wav_path), "rb") as wf:
            return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:
        return None
    finally:
        if wav_path.exists():
            try: wav_path.unlink()
            except Exception: pass

def transcribe_with_faster_whisper(video_path: Path) -> List[Dict[str, Any]]:
    if not has_audio_stream(video_path):
        return []
    try:
        from faster_whisper import WhisperModel
        audio_np = extract_wav_array(video_path)
        if audio_np is None or len(audio_np) == 0:
            return []
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio_np, word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
        return [
            {
                "start": float(seg.start), "end": float(seg.end), "text": (seg.text or "").strip(),
                "words": [{"word": getattr(w, "word", "").strip(), "start": float(getattr(w, "start", 0.0)), "end": float(getattr(w, "end", 0.0))} for w in (getattr(seg, "words", None) or [])],
            }
            for seg in segments
        ]
    except Exception as e:
        print(f"Whisper error ({video_path.name}): {e}")
        return []

def collect_clean_sentence_cuts(segments: List[Dict[str, Any]], total_dur: float, start_idx: int, target_sec: float, stop_phrases: Tuple[str, ...] = ()) -> Tuple[List[Tuple[float, float]], str]:
    chosen_segs = []
    acc = 0.0
    seen_texts = set()
    for seg in segments[start_idx:]:
        txt = seg["text"].strip()
        low = txt.lower()
        if not txt:
            continue
        if any(p in low for p in stop_phrases):
            break
        if low in ("okay, there we go.", "okay.", "there we go."):
            continue
        norm = " ".join(low.split()[:4])
        if norm in seen_texts:
            continue
        seen_texts.add(norm)
        dur = seg["end"] - seg["start"]
        if chosen_segs and acc + dur > target_sec + 1.5:
            break
        chosen_segs.append(seg)
        acc += dur
        if acc >= target_sec:
            break

    if not chosen_segs:
        return [], ""

    intervals = []
    cur_s = max(0.0, chosen_segs[0]["start"] - 0.08)
    cur_e = min(total_dur, chosen_segs[0]["end"] + 0.12)
    for seg in chosen_segs[1:]:
        s = max(0.0, seg["start"] - 0.08)
        e = min(total_dur, seg["end"] + 0.12)
        if s - cur_e <= 0.35:
            cur_e = max(cur_e, e)
        else:
            intervals.append((round(cur_s, 2), round(cur_e, 2)))
            cur_s, cur_e = s, e
    intervals.append((round(cur_s, 2), round(cur_e, 2)))
    return intervals, " ".join(s["text"] for s in chosen_segs).strip()

def propose_creator_candidates(video_path: Path, segments: List[Dict[str, Any]], target_sec: float = 6.5) -> List[Dict[str, Any]]:
    dur = get_video_duration(video_path)
    if dur <= 1.0:
        return []
    if not segments:
        return [{"cuts": [(0.0, round(min(dur, target_sec), 2))], "duration": round(min(dur, target_sec), 2), "text": video_path.stem}]

    cands = []
    for idx, seg in enumerate(segments):
        low = seg["text"].strip().lower()
        if any(bad in low for bad in ("there we go", "okay,", "right there while")):
            continue
        if idx > 0 and not segments[idx - 1]["text"].strip().endswith((".", "!", "?")):
            continue
        cuts, txt = collect_clean_sentence_cuts(segments, dur, idx, target_sec)
        tot = sum(e - s for s, e in cuts)
        if tot >= 4.0:
            cands.append({"cuts": cuts, "duration": round(tot, 2), "text": txt})
        if len(cands) >= 5:
            break
    return cands or [{"cuts": [(0.0, round(min(dur, target_sec), 2))], "duration": round(min(dur, target_sec), 2), "text": segments[0]["text"]}]

def propose_screen_candidates(video_path: Path, segments: List[Dict[str, Any]], target_sec: float = 13.5) -> List[Dict[str, Any]]:
    dur = get_video_duration(video_path)
    if dur <= 2.0:
        return []
    stop_bad = ("hey everyone watching", "hey, everyone watching", "my name is", "thanks for watching")
    bundles = []
    if segments:
        anchors = []
        for idx, seg in enumerate(segments):
            low = seg["text"].strip().lower()
            if seg["start"] < 2.0 or any(b in low for b in stop_bad):
                continue
            if idx > 0 and not segments[idx - 1]["text"].strip().endswith((".", "!", "?")):
                continue
            if not anchors or seg["start"] - segments[anchors[-1]]["start"] >= 22.0:
                if seg["start"] + 8.0 < dur:
                    anchors.append(idx)
            if len(anchors) >= 3:
                break
        for idx in (anchors or [0]):
            cuts, txt = collect_clean_sentence_cuts(segments, dur, idx, target_sec, stop_phrases=stop_bad)
            tot = sum(e - s for s, e in cuts)
            if tot >= 8.0:
                bundles.append({"cuts": cuts, "duration": round(tot, 2), "text": txt})
    if not bundles:
        cuts = [(round(dur * f, 2), round(min(dur, dur * f + 4.3), 2)) for f in (0.20, 0.45, 0.68)]
        bundles.append({"cuts": cuts, "duration": round(sum(e - s for s, e in cuts), 2), "text": video_path.stem})
    return bundles
def score_candidates_virality(candidates: List[Dict[str, Any]], campaign: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not candidates:
        return []
    api_keys = get_api_keys()
    gemini_key, groq_key = api_keys.get("gemini_api_key", ""), api_keys.get("groq_api_key", "")
    summary = [{"idx": i, "hook": c["hook_transcript"][:200], "screen": c["screen_file"].name, "demo": c["screen_transcript"][:160], "share_pct": round(c["creator_share"] * 100, 1)} for i, c in enumerate(candidates)]
    prompt = f"Score 0-100 for campaign '{campaign.get('name')}'. Penalize topic mismatch or weak start. Return ONLY JSON array [{{'idx':0,'virality_score':95,'reason':'...'}}]:\n{json.dumps(summary)}"
    llm = {}
    if gemini_key:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={gemini_key}", json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}, timeout=45)
            if r.status_code == 200:
                for it in json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"]): llm[int(it["idx"])] = it
        except Exception: pass
    if not llm and groq_key:
        try:
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {groq_key}"}, json={"model": "llama-3.3-70b-versatile", "messages": [{"role": "user", "content": prompt}], "temperature": 0.2}, timeout=45)
            if r.status_code == 200:
                raw = r.json()["choices"][0]["message"]["content"]
                s_i, e_i = raw.find("["), raw.rfind("]") + 1
                if s_i != -1 and e_i > s_i:
                    for it in json.loads(raw[s_i:e_i]): llm[int(it["idx"])] = it
        except Exception: pass
    for i, c in enumerate(candidates):
        if i in llm:
            c["virality_score"] = int(llm[i].get("virality_score", 85))
            c["virality_reason"] = str(llm[i].get("reason", "LLM"))
        else:
            sc = 72 + (15 if c["creator_has_audio"] else 0) + (8 if "stop pasting" in c["hook_transcript"].lower() else 0)
            c["virality_score"] = min(98, sc)
            c["virality_reason"] = "Heuristic"
    candidates.sort(key=lambda x: x["virality_score"], reverse=True)
    return candidates

def seconds_to_ass_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    return f"{int(seconds // 3600)}:{int((seconds % 3600) // 60):02d}:{seconds % 60:05.2f}"

def map_words_across_cuts(segments: List[Dict[str, Any]], cuts: List[Tuple[float, float]], offset: float) -> List[Dict[str, Any]]:
    words = [{"word": w["word"], "start": w["start"], "end": w["end"]} for seg in segments for w in seg.get("words", []) if w.get("word")]
    mapped, cur_t = [], offset
    for c_s, c_e in cuts:
        c_d = c_e - c_s
        for w in words:
            if w["end"] <= c_s or w["start"] >= c_e: continue
            rs, re = max(0.0, w["start"] - c_s), min(c_d, w["end"] - c_s)
            if re > rs + 0.02: mapped.append({"word": w["word"], "start": cur_t + rs, "end": cur_t + re})
        cur_t += c_d
    return mapped

def build_v2_ass_subtitle(mapped_words: List[Dict[str, Any]], demo_start: float, total_dur: float, cta_text: str, output_path: Path) -> Optional[Path]:
    try:
        lines = [
            "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "WrapStyle: 0", "",
            "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: Speech,Arial,62,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,410,1",
            "Style: Badge,Arial,46,&H0000FFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,3,2,8,60,60,150,1",
            "Style: CTA,Arial,50,&H0000FFFF,&H00FFFFFF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,4,2,2,70,70,220,1", "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        if demo_start < total_dur:
            lines.append(f"Dialogue: 1,{seconds_to_ass_time(demo_start)},{seconds_to_ass_time(min(total_dur, demo_start + 3.5))},Badge,,0,0,0,,Hintora - Visual AI")
        for i in range(0, len(mapped_words), 3):
            ch = mapped_words[i:i + 3]
            phrase = " ".join(x["word"].upper() for x in ch).replace("{", "").replace("}", "")
            lines.append(f"Dialogue: 0,{seconds_to_ass_time(ch[0]['start'])},{seconds_to_ass_time(ch[-1]['end'])},Speech,,0,0,0,,{phrase}")
        if cta_text and total_dur > 3.0:
            esc = cta_text.replace("{", "").replace("}", "").replace("\n", "\\N")
            lines.append(f"Dialogue: 1,{seconds_to_ass_time(max(0.0, total_dur - 2.8))},{seconds_to_ass_time(total_dur)},CTA,,0,0,0,,{esc}")
        output_path.write_text("\n".join(lines), encoding="utf-8", errors="replace")
        return output_path
    except Exception:
        return None

def render_v2_mashup(chosen: Dict[str, Any], output_path: Path, cta_text: str, zoom_factor: float = 1.08) -> bool:
    cp, sp = chosen["creator_file"], chosen["screen_file"]
    c_cuts, s_cuts = chosen["creator_cuts"], chosen["screen_cuts"]
    c_dur = sum(e - s for s, e in c_cuts)
    s_dur = sum(e - s for s, e in s_cuts)
    tot_dur = c_dur + s_dur
    c_aud, s_aud = has_audio_stream(cp), has_audio_stream(sp)
    info = get_video_info(sp)
    is_land = info["width"] > info["height"] * 1.15
    words = map_words_across_cuts(chosen["creator_segments"], c_cuts, 0.0) + map_words_across_cuts(chosen["screen_segments"], s_cuts, c_dur)
    ass_path = output_path.with_suffix(".ass")
    if not build_v2_ass_subtitle(words, c_dur, tot_dur, cta_text, ass_path):
        return False
    tmp_ass = Path.cwd() / f"temp_v21_{os.getpid()}_{output_path.stem}.ass"
    try:
        shutil.copy2(ass_path, tmp_ass)
        filters, vl, al, idx = [], [], [], 0
        for ci, (st, en) in enumerate(c_cuts):
            z = f"scale=iw*{zoom_factor}:ih*{zoom_factor}:flags=bilinear," if ci == 0 else ""
            filters.append(f"[0:v]trim=start={st}:end={en},setpts=PTS-STARTPTS,fps=30,scale=1080:1920:force_original_aspect_ratio=increase,{z}crop=1080:1920,format=yuv420p,setsar=1[vc{idx}];")
            filters.append(f"[0:a]atrim=start={st}:end={en},asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[ac{idx}];" if c_aud else f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=end={en-st},asetpts=PTS-STARTPTS,aformat=sample_fmts=fltp:channel_layouts=stereo[ac{idx}];")
            vl.append(f"[vc{idx}]"); al.append(f"[ac{idx}]"); idx += 1
        for st, en in s_cuts:
            fg = "scale=1760:-2:flags=lanczos,crop=1080:ih:(iw-1080)/2:0,format=yuv420p,setsar=1" if is_land else "scale=1080:1920:force_original_aspect_ratio=decrease,format=yuv420p,setsar=1"
            filters.append(f"[1:v]trim=start={st}:end={en},setpts=PTS-STARTPTS,fps=30,split[sbg{idx}][sfg{idx}];[sbg{idx}]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=8,eq=brightness=-0.42,scale=1080:1920:flags=bilinear,format=yuv420p,setsar=1[bg{idx}];[sfg{idx}]{fg}[fg{idx}];[bg{idx}][fg{idx}]overlay=(W-w)/2:(H-h)/2,format=yuv420p,setsar=1[vs{idx}];")
            filters.append(f"[1:a]atrim=start={st}:end={en},asetpts=PTS-STARTPTS,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[as{idx}];" if s_aud else f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=end={en-st},asetpts=PTS-STARTPTS,aformat=sample_fmts=fltp:channel_layouts=stereo[as{idx}];")
            vl.append(f"[vs{idx}]"); al.append(f"[as{idx}]"); idx += 1
        n = len(vl)
        filters.append("".join(vl) + f"concat=n={n}:v=1:a=0[v_raw];" + "".join(al) + f"concat=n={n}:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[a_out];[v_raw]ass={tmp_ass.name}[v_out]")
        res = subprocess.run(["ffmpeg", "-y", "-i", str(cp), "-i", str(sp), "-filter_complex", "".join(filters), "-map", "[v_out]", "-map", "[a_out]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(output_path)], capture_output=True, text=True, timeout=600)
        return res.returncode == 0 and output_path.exists()
    finally:
        if tmp_ass.exists():
            try: tmp_ass.unlink()
            except Exception: pass

def process_mashup_campaign(campaign: Dict[str, Any], max_cuts: int = 2, dry_run: bool = False) -> Dict[str, Any]:
    cid = campaign.get("id")
    c_dir, s_dir = Path(campaign.get("creators_dir", "")), Path(campaign.get("screens_dir", ""))
    rules = campaign.get("rules", {})
    max_share = float(rules.get("creator_max_share", 0.45))
    cta_q = rules.get("cta_question", "Which app would you ask it about first?")
    c_files = sorted(c_dir.glob("*.mp4")) if c_dir.exists() else []
    s_files = sorted(s_dir.glob("*.mp4")) if s_dir.exists() else []
    if not c_files or not s_files:
        return {"error": "Missing creator or screen videos"}
    audio_c = [p for p in c_files if has_audio_stream(p)]
    c_pool, s_pool = [], []
    for cf in (audio_c + [p for p in c_files if p not in audio_c])[:3]:
        segs = transcribe_with_faster_whisper(cf)
        for cand in propose_creator_candidates(cf, segs, 6.0):
            c_pool.append({"file": cf, "has_audio": cf in audio_c, "segments": segs, **cand})
        if len(c_pool) >= 5: break
    for sf in s_files:
        segs = transcribe_with_faster_whisper(sf)
        for sb in propose_screen_candidates(sf, segs, 14.0):
            s_pool.append({"file": sf, "segments": segs, **sb})
    candidates = []
    for cw in c_pool:
        for sw in s_pool:
            # Topic-match rule: never pair 'davinci' speech with a non-davinci screen (e.g. Gmail)!
            if "davinci" in cw["text"].lower() and "davinci" not in sw["file"].name.lower():
                continue
            tot = cw["duration"] + sw["duration"]
            share = cw["duration"] / tot if tot > 0 else 1.0
            if share <= max_share:
                candidates.append({"creator_file": cw["file"], "creator_has_audio": cw["has_audio"], "creator_segments": cw["segments"], "creator_cuts": cw["cuts"], "hook_transcript": cw["text"], "screen_file": sw["file"], "screen_segments": sw["segments"], "screen_cuts": sw["cuts"], "screen_transcript": sw["text"], "total_duration": round(tot, 2), "creator_share": round(share, 3)})
    ranked = score_candidates_virality(candidates, campaign)
    selected, used_sf = [], set()
    for rc in ranked:
        if len(selected) >= max_cuts: break
        if len(s_files) >= max_cuts and rc["screen_file"].name in used_sf: continue
        used_sf.add(rc["screen_file"].name)
        selected.append(rc)
    res = {"campaign_id": cid, "cuts_generated": 0, "cuts": []}
    for i, ch in enumerate(selected):
        suf = "_ig" if i == 0 else "_tt"
        out = READY_TO_POST_DIR / f"{cid}{suf}.mp4"
        if dry_run:
            res["cuts"].append({"cut_index": i, "suffix": suf, "virality_score": ch["virality_score"], "screen_file": ch["screen_file"].name, "total_duration": ch["total_duration"], "creator_share": ch["creator_share"]})
            continue
        if render_v2_mashup(ch, out, cta_q, float(rules.get("punch_zoom_factor", 1.08))):
            res["cuts_generated"] += 1
            res["cuts"].append({"cut_index": i, "output_path": str(out), "suffix": suf, "virality_score": ch["virality_score"], "screen_file": ch["screen_file"].name, "total_duration": ch["total_duration"], "creator_share": ch["creator_share"]})
    return res

def send_mashup_to_telegram(results: Dict[str, Any], campaign: Dict[str, Any]) -> bool:
    keys = get_api_keys()
    tok, cid = (keys.get("telegram_bot_token") or "").strip(), (keys.get("telegram_chat_id") or "").strip()
    if not tok or not cid or not results.get("cuts"): return False
    tags = " ".join(campaign.get("required_hashtags", []))
    cta_q = campaign.get("rules", {}).get("cta_question", "")
    for cut in results["cuts"]:
        op = Path(cut.get("output_path", ""))
        if not op.exists(): continue
        cap = f"<b>{campaign.get('name')} [{cut['suffix'][1:].upper()} V2.1]</b>\nScore: <b>{cut['virality_score']}/100</b> | Demo: {cut['screen_file']}\nDuration: {cut['total_duration']}s | Creator: {cut['creator_share']*100:.1f}%\n\nCaption:\n{cta_q} {tags}\n\n[!] Sponsored toggle ON + quiet app music."[:1024]
        with open(op, "rb") as vf:
            requests.post(f"https://api.telegram.org/bot{tok}/sendVideo", files={"video": (op.name, vf, "video/mp4")}, data={"chat_id": cid, "caption": cap, "parse_mode": "HTML"}, timeout=180)
    return True

def run_mashup_pipeline(campaign_id: str, max_cuts: int = 2, dry_run: bool = False, notify: bool = True) -> Dict[str, Any]:
    camp = get_campaign_by_id(campaign_id)
    if not camp or not camp.get("active"): return {"error": f"Campaign invalid: {campaign_id}"}
    print(f"=== Mashup Pipeline V2.1: {camp.get('name')} ===")
    res = process_mashup_campaign(camp, max_cuts, dry_run)
    if not dry_run and notify and res.get("cuts_generated", 0) > 0:
        send_mashup_to_telegram(res, camp)
    print(f"=== Done: {res.get('cuts_generated', 0)} cuts ===")
    return res

