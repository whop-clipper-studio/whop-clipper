"""
Mashup Agent - Creates Google-Drive mashup campaigns for Content Rewards.
Combines creator footage with screen recordings into vertical shorts.
"""

import os
import sys
import json
import subprocess
import tempfile
import random
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

# Handle imports
if "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))
    from config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR
else:
    from src.config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR

from pathlib import Path
import requests


def check_ffmpeg_available() -> bool:
    """Check if ffmpeg is available in the system PATH."""
    try:
        result = subprocess.run(
            ['ffmpeg', '-version'],
            capture_output=True,
            text=True,
            timeout=10
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def check_ffmpeg_libass() -> bool:
    """Check if ffmpeg supports libass filter for subtitles."""
    try:
        result = subprocess.run(
            ['ffmpeg', '-filters'],
            capture_output=True,
            text=True,
            timeout=30
        )
        return 'ass' in result.stdout.lower()
    except Exception:
        return False


def get_video_duration(video_path: Path) -> float:
    """Get video duration in seconds using ffprobe."""
    try:
        cmd = [
            'ffprobe', '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            str(video_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return float(result.stdout.strip())
    except Exception as e:
        print(f"Error getting duration for {video_path}: {e}")
        return 0.0


def get_video_info(video_path: Path) -> Dict[str, Any]:
    """Get video info (width, height, duration) using ffprobe."""
    try:
        cmd = [
            'ffprobe', '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=width,height,duration',
            '-of', 'json',
            str(video_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        data = json.loads(result.stdout)
        stream = data['streams'][0]
        return {
            'width': stream.get('width', 0),
            'height': stream.get('height', 0),
            'duration': float(stream.get('duration', 0))
        }
    except Exception as e:
        print(f"Error getting video info for {video_path}: {e}")
        return {'width': 0, 'height': 0, 'duration': 0.0}


def extract_wav_from_video(video_path: Path) -> Optional[Path]:
    """Extract 16kHz mono WAV from video file to bypass PyAV metadata_errors bug."""
    wav_path = video_path.with_suffix('.wav')
    try:
        cmd = [
            'ffmpeg', '-y',
            '-i', str(video_path),
            '-vn', '-ac', '1', '-ar', '16000',
            str(wav_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode == 0 and wav_path.exists():
            return wav_path
        return None
    except Exception as e:
        print(f"Error extracting WAV from {video_path}: {e}")
        return None


def transcribe_with_faster_whisper(video_path: Path) -> Optional[List[Dict[str, Any]]]:
    """Generate word-level timestamps using faster-whisper.
    
    Extracts audio to 16kHz mono WAV first to avoid PyAV metadata_errors bug,
    then transcribes the WAV file for cleaner operation.
    """
    wav_path = None
    try:
        from faster_whisper import WhisperModel
        
        # Step 1: Extract WAV to bypass PyAV metadata_errors bug on MP4
        wav_path = extract_wav_from_video(video_path)
        if not wav_path:
            audio_source = str(video_path)
        else:
            audio_source = str(wav_path)
        
        # Step 2: Initialize model and transcribe
        model = WhisperModel(
            'base',
            device='cpu',
            compute_type='int8'
        )
        
        segments, info = model.transcribe(
            audio_source,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={'min_silence_duration_ms': 500}
        )
        
        result = []
        for segment in segments:
            result.append({
                'start': segment.start,
                'end': segment.end,
                'text': segment.text,
                'words': getattr(segment, 'words', [])
            })
        
        return result
        
    except Exception as e:
        print(f"Whisper transcription error: {e}")
        return None
    finally:
        # Clean up temporary WAV file
        if wav_path and wav_path.exists():
            try:
                wav_path.unlink()
            except Exception:
                pass


def find_best_hook_segment(
    video_path: Path,
    min_hook_sec: float = 7.0,
    max_hook_sec: float = 10.0,
    segments: Optional[List[Dict[str, Any]]] = None
) -> Tuple[float, float]:
    """
    Find the best hook segment in a creator video.
    Returns (start_sec, end_sec) for the hook.
    
    Strategy:
    1. If transcript available, use hook_agent or energy-based detection
    2. Fallback: use first 10 seconds or high-energy segments
    """
    duration = get_video_duration(video_path)
    
    if duration <= max_hook_sec:
        return (0.0, min(duration, max_hook_sec))
    
    # If we have transcript segments, find high-energy speech start
    if segments:
        # Look for first significant speech segment
        for seg in segments:
            seg_duration = seg.get('end', 0) - seg.get('start', 0)
            if seg_duration >= min_hook_sec and seg.get('text', '').strip():
                start = seg.get('start', 0)
                end = min(start + max_hook_sec, duration)
                return (start, end)
    
    # Fallback: sample beginning for hook
    # Try to find a good start point in first 30 seconds
    sample_end = min(30.0, duration - min_hook_sec)
    if sample_end > 0:
        start = random.uniform(0, sample_end)
        end = min(start + max_hook_sec, duration)
        return (start, end)
    
    return (0.0, min(max_hook_sec, duration))


def find_best_screen_segment(
    video_path: Path,
    min_sec: float = 12.0,
    max_sec: float = 16.0
) -> Tuple[float, float]:
    """
    Find the best active segment in a screen recording.
    Returns (start_sec, end_sec) for the screen segment.
    """
    duration = get_video_duration(video_path)
    
    if duration <= max_sec:
        return (0.0, min(duration, max_sec))
    
    # For screen recordings, avoid very beginning/end, prefer middle action
    # Sample from middle 50% of video
    sample_start = duration * 0.25
    sample_end = duration * 0.75 - max_sec
    
    if sample_end > sample_start:
        start = random.uniform(sample_start, sample_end)
    else:
        start = max(0, duration * 0.3)
    
    end = min(start + max_sec, duration)
    return (start, end)


def build_hook_ass_subtitle(
    text: str,
    start_sec: float,
    end_sec: float,
    output_path: Path,
    font_size: int = 56,
    position: Tuple[int, int] = (540, 180)  # Top center
) -> Optional[Path]:
    """Build an ASS subtitle file for hook text overlay."""
    try:
        lines = []
        lines.append('[Script Info]')
        lines.append('ScriptType: v4.00+; Animation: off')
        lines.append('PlayResX: 1080')
        lines.append('PlayResY: 1920')
        lines.append('Timer: 100.0000')
        lines.append('')
        lines.append('[V4+ Styles]')
        lines.append(f'Version: 4')
        # Bold white text with thick black outline, centered top
        lines.append(f'Style: Hook,Arial,{font_size},&H00FFFFFF,&H00000000,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,3,2,10,10,10,1')
        lines.append('')
        lines.append('[Events]')
        lines.append('Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        lines.append('')
        
        start_ass = seconds_to_ass_time(start_sec)
        end_ass = seconds_to_ass_time(end_sec)
        
        # Escape text for ASS
        escaped_text = text.replace('{', '\\{').replace('}', '\\}').replace('\n', '\\N')
        pos_x, pos_y = position
        lines.append(f'Default,0:{start_ass},0:{end_ass},Hook,,0,0,0,,{{\\pos({pos_x},{pos_y})\\b1}}{escaped_text}')
        
        with open(output_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write('\n'.join(lines))
        
        return output_path
        
    except Exception as e:
        print(f"Hook ASS subtitle build error: {e}")
        return None


def build_cta_ass_subtitle(
    text: str,
    start_sec: float,
    end_sec: float,
    output_path: Path,
    font_size: int = 52,
    position: Tuple[int, int] = (540, 1700)  # Bottom center
) -> Optional[Path]:
    """Build an ASS subtitle file for CTA text overlay."""
    try:
        lines = []
        lines.append('[Script Info]')
        lines.append('ScriptType: v4.00+; Animation: off')
        lines.append('PlayResX: 1080')
        lines.append('PlayResY: 1920')
        lines.append('Timer: 100.0000')
        lines.append('')
        lines.append('[V4+ Styles]')
        lines.append(f'Version: 4')
        # Bold yellow text with thick black outline, centered bottom
        lines.append(f'Style: CTA,Arial,{font_size},&H0000FFFF,&H00000000,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,3,2,10,10,10,1')
        lines.append('')
        lines.append('[Events]')
        lines.append('Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        lines.append('')
        
        start_ass = seconds_to_ass_time(start_sec)
        end_ass = seconds_to_ass_time(end_sec)
        
        escaped_text = text.replace('{', '\\{').replace('}', '\\}').replace('\n', '\\N')
        pos_x, pos_y = position
        lines.append(f'Default,0:{start_ass},0:{end_ass},CTA,,0,0,0,,{{\\pos({pos_x},{pos_y})\\b1}}{escaped_text}')
        
        with open(output_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write('\n'.join(lines))
        
        return output_path
        
    except Exception as e:
        print(f"CTA ASS subtitle build error: {e}")
        return None


def build_speech_ass_subtitle(
    segments: List[Dict[str, Any]],
    output_path: Path,
    video_width: int = 1080,
    video_height: int = 1920,
    font_size: int = 48,
    margin_v: int = 520
) -> Optional[Path]:
    """Build an ASS subtitle file with word-level karaoke styling for speech."""
    try:
        lines = []
        
        lines.append('[Script Info]')
        lines.append('ScriptType: v4.00+; Animation: off')
        lines.append('PlayResX: 1080')
        lines.append('PlayResY: 1920')
        lines.append('Timer: 100.0000')
        lines.append('')
        lines.append('[V4+ Styles]')
        lines.append(f'Version: 4')
        lines.append(f'Script: {output_path.stem}')
        # White text, yellow highlight for active word, thick black outline
        lines.append(f'Style: Default,Arial,{font_size},&H00FFFFFF,&H00000000,&H0000FFFF,&H00000000,0,0,0,0,100,100,0,0,1,2,2,2,10,20,20,2')
        lines.append('')
        lines.append('[Events]')
        lines.append('Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        lines.append('')
        
        all_words = []
        for seg in segments:
            for word_data in seg.get('words', []):
                word = word_data.get('word', '').strip()
                if word:
                    all_words.append({
                        'word': word,
                        'start': word_data.get('start', 0),
                        'end': word_data.get('end', 0)
                    })
        
        for word_data in all_words:
            word = word_data['word']
            start = seconds_to_ass_time(word_data['start'])
            end = seconds_to_ass_time(word_data['end'])
            
            # Karaoke effect - word appears with highlight
            text = f'{{\\b1\\pos(540,{margin_v})\\kf{int((word_data["end"] - word_data["start"]) * 100)}}}{word}'
            
            lines.append(f'Default,0:{start},0:{end},Default,,0,0,{margin_v},,{text}')
        
        with open(output_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write('\n'.join(lines))
        
        return output_path
        
    except Exception as e:
        print(f"Speech ASS subtitle build error: {e}")
        return None


def seconds_to_ass_time(seconds: float) -> str:
    """Convert seconds to ASS time format (HH:MM:SS.cc)."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f'{hours:02d}:{minutes:02d}:{secs:05.2f}'


def render_mashup_video(
    creator_path: Path,
    creator_start: float,
    creator_end: float,
    screen_path: Path,
    screen_start: float,
    screen_end: float,
    output_path: Path,
    hook_text: str,
    cta_text: str,
    speech_segments: Optional[List[Dict[str, Any]]] = None,
    hook_text_end: float = 3.0,
    cta_start_offset: float = 3.0,
    punch_zoom_sec: float = 2.0,
    punch_zoom_factor: float = 1.08,
    creator_max_share: float = 0.45
) -> bool:
    """
    Render the final mashup video with ffmpeg.
    
    Layout strategy:
    - Creator clip: framed in 9:16 with 1.08x punch zoom on first 2s
    - Screen recording: blurred dark background + centered crisp screen (scale=1080:-2)
    - Hook text overlay: seconds 0-3 at top
    - CTA overlay: last 3 seconds at bottom
    - Speech subtitles: burned via libass
    """
    total_duration = (creator_end - creator_start) + (screen_end - screen_start)
    
    # Ensure creator share <= creator_max_share
    creator_duration = creator_end - creator_start
    if creator_duration > total_duration * creator_max_share:
        print(f"WARNING: Creator duration {creator_duration:.1f}s exceeds {creator_max_share*100}% of total {total_duration:.1f}s")
        # Trim creator clip
        creator_duration = total_duration * creator_max_share
        creator_end = creator_start + creator_duration
    
    # Handle Windows path escaping
    creator_path_str = str(creator_path).replace('\\', '/')
    screen_path_str = str(screen_path).replace('\\', '/')
    output_path_str = str(output_path).replace('\\', '/')
    
    # Build filter complex
    filters = []
    
    # Creator clip processing: scale to 9:16, punch zoom first 2 seconds
    # We'll use scale and crop to fit 1080x1920
    filters.append(
        f"[0:v]trim=start={creator_start}:end={creator_end},"
        f"setpts=PTS-STARTPTS,"
        f"scale=iw*{punch_zoom_factor}:ih*{punch_zoom_factor}:flags=lanczos,"
        f"crop=1080:1920:(iw-1080)/2:(ih-1920)/2[creator_zoomed];"
    )
    # For non-zoom part after first 2 seconds
    creator_dur = creator_end - creator_start
    if creator_dur > punch_zoom_sec:
        filters.append(
            f"[0:v]trim=start={creator_start + punch_zoom_sec}:end={creator_end},"
            f"setpts=PTS-STARTPTS,"
            f"scale=-2:1920:flags=lanczos,"
            f"crop=1080:1920:(iw-1080)/2:0[creator_normal];"
            f"[creator_zoomed][creator_normal]concat=n=2:v=1:a=0[creator_final];"
        )
    else:
        filters.append("[creator_zoomed]copy[creator_final];")
    
    # Screen recording: blurred background + centered crisp screen
    # Background: blur the screen recording
    # Foreground: scale screen to width 1080, keep aspect, center on blurred bg
    filters.append(
        f"[1:v]trim=start={screen_start}:end={screen_end},"
        f"setpts=PTS-STARTPTS,"
        f"split[screen_bg][screen_fg];"
    )
    # Background: scaled to cover, blurred, darkened
    filters.append(
        f"[screen_bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        f"crop=1080:1920,"
        f"gblur=sigma=30,"
        f"eq=brightness=-0.4[bg];"
    )
    # Foreground: scaled to width 1080, centered on background
    filters.append(
        f"[screen_fg]scale=1080:-2:flags=lanczos[fg_scaled];"
        f"[bg][fg_scaled]overlay=(W-w)/2:(H-h)/2[screen_final];"
    )
    
    # Concatenate creator + screen
    filters.append(f"[creator_final][screen_final]concat=n=2:v=1:a=0[video];")
    
    # Audio: concat creator audio + screen audio
    filters.append(f"[0:a]atrim=start={creator_start}:end={creator_end},asetpts=PTS-STARTPTS[aud1];")
    filters.append(f"[1:a]atrim=start={screen_start}:end={screen_end},asetpts=PTS-STARTPTS[aud2];")
    filters.append(f"[aud1][aud2]concat=n=2:v=0:a=1[audio];")
    
    filter_complex = ''.join(filters)
    
    # Build ffmpeg command
    cmd = [
        'ffmpeg', '-y',
        '-i', creator_path_str,
        '-i', screen_path_str,
        '-filter_complex', filter_complex,
        '-map', '[video]',
        '-map', '[audio]',
        '-c:v', 'libx264',
        '-crf', '20',
        '-c:a', 'aac',
        '-b:a', '128k',
        '-movflags', '+faststart',
        output_path_str
    ]
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300
        )
        
        if result.returncode == 0 and output_path.exists():
            print(f"Mashup video rendered: {output_path}")
            return True
        else:
            print(f"FFmpeg error: {result.stderr}")
            return False
            
    except subprocess.TimeoutExpired:
        print("Rendering timed out")
        return False
    except Exception as e:
        print(f"Rendering error: {e}")
        return False


def render_mashup_with_overlays(
    creator_path: Path,
    creator_start: float,
    creator_end: float,
    screen_path: Path,
    screen_start: float,
    screen_end: float,
    output_path: Path,
    hook_text: str,
    cta_text: str,
    speech_ass_path: Optional[Path] = None,
    hook_ass_path: Optional[Path] = None,
    cta_ass_path: Optional[Path] = None,
    hook_text_end: float = 3.0,
    cta_start_offset: float = 3.0,
    punch_zoom_sec: float = 2.0,
    punch_zoom_factor: float = 1.08,
    creator_max_share: float = 0.45
) -> bool:
    """
    Render mashup video with subtitle/overlay burning.
    Uses temporary relative paths for ASS files to avoid Windows FFmpeg issues with drive letters.
    """
    import shutil
    
    total_duration = (creator_end - creator_start) + (screen_end - screen_start)
    creator_duration = creator_end - creator_start
    
    if creator_duration > total_duration * creator_max_share:
        creator_duration = total_duration * creator_max_share
        creator_end = creator_start + creator_duration
    
    creator_path_str = str(creator_path)
    screen_path_str = str(screen_path)
    output_path_str = str(output_path)
    
    # Copy ASS files to current working directory to avoid Windows path issues
    # (FFmpeg on Windows can choke on colons and drive letters in ass= filter)
    temp_ass_files = []
    
    try:
        # Prepare filter complex
        filters = []
        
        # Helper to copy ASS and get relative name
        def get_temp_ass_name(ass_path: Optional[Path]) -> Tuple[Optional[str], Optional[str]]:
            if not ass_path or not ass_path.exists():
                return None, None
            temp_name = f"temp_sub_{os.getpid()}_{ass_path.stem}.ass"
            temp_path = Path.cwd() / temp_name
            shutil.copy2(ass_path, temp_path)
            return temp_name, str(temp_path)
        
        hook_temp, hook_abs = get_temp_ass_name(hook_ass_path)
        cta_temp, cta_abs = get_temp_ass_name(cta_ass_path)
        speech_temp, speech_abs = get_temp_ass_name(speech_ass_path)
        
        # Store for cleanup
        temp_ass_files = [p for p in [hook_abs, cta_abs, speech_abs] if p]
        
        # Creator clip
        filters.append(
            f"[0:v]trim=start={creator_start}:end={creator_end},"
            f"setpts=PTS-STARTPTS,"
            f"scale=iw*{punch_zoom_factor}:ih*{punch_zoom_factor}:flags=lanczos,"
            f"crop=1080:1920:(iw-1080)/2:(ih-1920)/2[creator_zoomed];"
        )
        if creator_duration > punch_zoom_sec:
            filters.append(
                f"[0:v]trim=start={creator_start + punch_zoom_sec}:end={creator_end},"
                f"setpts=PTS-STARTPTS,"
                f"scale=-2:1920:flags=lanczos,"
                f"crop=1080:1920:(iw-1080)/2:0[creator_normal];"
                f"[creator_zoomed][creator_normal]concat=n=2:v=1:a=0[creator_final];"
            )
        else:
            filters.append("[creator_zoomed]copy[creator_final];")
        
        # Screen recording
        filters.append(
            f"[1:v]trim=start={screen_start}:end={screen_end},"
            f"setpts=PTS-STARTPTS,"
            f"split[screen_bg][screen_fg];"
            f"[screen_bg]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,gblur=sigma=30,eq=brightness=-0.4[bg];"
            f"[screen_fg]scale=1080:-2:flags=lanczos[fg_scaled];"
            f"[bg][fg_scaled]overlay=(W-w)/2:(H-h)/2[screen_final];"
        )
        
        # Concat video
        filters.append(f"[creator_final][screen_final]concat=n=2:v=1:a=0[video_base];")
        
        # Audio
        filters.append(f"[0:a]atrim=start={creator_start}:end={creator_end},asetpts=PTS-STARTPTS[aud1];")
        filters.append(f"[1:a]atrim=start={screen_start}:end={screen_end},asetpts=PTS-STARTPTS[aud2];")
        filters.append(f"[aud1][aud2]concat=n=2:v=0:a=1[audio];")
        
        # Apply overlays using relative temp paths
        video_label = "[video_base]"
        overlay_idx = 0
        
        if hook_temp:
            filters.append(f"{video_label}ass={hook_temp}[v{overlay_idx+1}];")
            video_label = f"[v{overlay_idx+1}]"
            overlay_idx += 1
        
        if cta_temp:
            filters.append(f"{video_label}ass={cta_temp}[v{overlay_idx+1}];")
            video_label = f"[v{overlay_idx+1}]"
            overlay_idx += 1
        
        if speech_temp:
            filters.append(f"{video_label}ass={speech_temp}[v{overlay_idx+1}];")
            video_label = f"[v{overlay_idx+1}]"
        
        filter_complex = ''.join(filters)
        
        cmd = [
            'ffmpeg', '-y',
            '-i', creator_path_str,
            '-i', screen_path_str,
            '-filter_complex', filter_complex,
            '-map', f'{video_label}',
            '-map', '[audio]',
            '-c:v', 'libx264',
            '-crf', '20',
            '-c:a', 'aac',
            '-b:a', '128k',
            '-movflags', '+faststart',
            output_path_str
        ]
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300
        )
        
        if result.returncode == 0 and output_path.exists():
            print(f"Mashup with overlays rendered: {output_path}")
            return True
        else:
            print(f"FFmpeg error: {result.stderr}")
            return False
            
    except subprocess.TimeoutExpired:
        print("Rendering timed out")
        return False
    except Exception as e:
        print(f"Rendering error: {e}")
        return False
    finally:
        # Clean up temp ASS files
        for temp_path in temp_ass_files:
            try:
                if temp_path and Path(temp_path).exists():
                    Path(temp_path).unlink()
            except Exception:
                pass


def process_mashup_campaign(
    campaign: Dict[str, Any],
    max_cuts: int = 2,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Process a mashup campaign (e.g., Hintora.ai).
    
    Creates 2 distinct cuts (_ig.mp4 and _tt.mp4) using different segments.
    """
    campaign_id = campaign.get('id')
    creators_dir = Path(campaign.get('creators_dir', ''))
    screens_dir = Path(campaign.get('screens_dir', ''))
    
    rules = campaign.get('rules', {})
    min_duration = rules.get('min_duration', 20)
    max_duration = rules.get('max_duration', 26)
    creator_max_share = rules.get('creator_max_share', 0.45)
    hook_duration = rules.get('hook_duration_sec', 7)
    hook_max_duration = rules.get('hook_max_duration_sec', 10)
    screen_duration = rules.get('screen_duration_sec', 12)
    screen_max_duration = rules.get('screen_max_duration_sec', 16)
    punch_zoom_sec = rules.get('punch_zoom_first_sec', 2)
    punch_zoom_factor = rules.get('punch_zoom_factor', 1.08)
    cta_question = rules.get('cta_question', 'What do you think?')
    cta_last_sec = rules.get('cta_last_sec', 3)
    hook_text_start = rules.get('hook_text_start_sec', 0)
    hook_text_end = rules.get('hook_text_end_sec', 3)
    
    hook_text = "Stop reading AI. Start seeing it."
    cta_text = cta_question
    
    # Get video files
    creator_files = list(creators_dir.glob('*.mp4')) if creators_dir.exists() else []
    screen_files = list(screens_dir.glob('*.mp4')) if screens_dir.exists() else []
    
    if not creator_files:
        return {'error': f'No creator videos found in {creators_dir}'}
    if not screen_files:
        return {'error': f'No screen videos found in {screens_dir}'}
    
    print(f"Found {len(creator_files)} creator videos, {len(screen_files)} screen videos")
    
    results = {
        'campaign_id': campaign_id,
        'cuts_generated': 0,
        'cuts': []
    }
    
    for cut_idx in range(max_cuts):
        # Pick different creator and screen for each cut
        creator_file = creator_files[cut_idx % len(creator_files)]
        screen_file = screen_files[cut_idx % len(screen_files)]
        
        print(f"\nCut {cut_idx + 1}: {creator_file.name} + {screen_file.name}")
        
        # Find best hook in creator
        print("Transcribing creator video for hook detection...")
        creator_segments = transcribe_with_faster_whisper(creator_file)
        
        hook_start, hook_end = find_best_hook_segment(
            creator_file,
            min_hook_sec=hook_duration,
            max_hook_sec=hook_max_duration,
            segments=creator_segments
        )
        print(f"Creator hook: {hook_start:.1f}s - {hook_end:.1f}s")
        
        # Find best screen segment
        screen_start, screen_end = find_best_screen_segment(
            screen_file,
            min_sec=screen_duration,
            max_sec=screen_max_duration
        )
        print(f"Screen segment: {screen_start:.1f}s - {screen_end:.1f}s")
        
        # Calculate total duration
        creator_dur = hook_end - hook_start
        screen_dur = screen_end - screen_start
        total_dur = creator_dur + screen_dur
        
        print(f"Total duration: {total_dur:.1f}s (creator: {creator_dur:.1f}s, screen: {screen_dur:.1f}s)")
        
        if total_dur < min_duration or total_dur > max_duration:
            print(f"WARNING: Duration {total_dur:.1f}s outside range [{min_duration}, {max_duration}]")
        
        # Check creator share
        creator_share = creator_dur / total_dur if total_dur > 0 else 0
        print(f"Creator share: {creator_share*100:.1f}% (max allowed: {creator_max_share*100:.1f}%)")
        
        if dry_run:
            results['cuts'].append({
                'cut_index': cut_idx,
                'creator_file': str(creator_file),
                'screen_file': str(screen_file),
                'hook_start': hook_start,
                'hook_end': hook_end,
                'screen_start': screen_start,
                'screen_end': screen_end,
                'total_duration': total_dur,
                'creator_share': creator_share
            })
            continue
        
        # Generate subtitles for creator speech
        speech_ass = None
        if creator_segments:
            speech_ass_path = READY_TO_POST_DIR / f"{campaign_id}_cut{cut_idx}_speech.ass"
            build_speech_ass_subtitle(creator_segments, speech_ass_path)
            speech_ass = speech_ass_path
        
        # Generate hook text overlay
        hook_ass_path = READY_TO_POST_DIR / f"{campaign_id}_cut{cut_idx}_hook.ass"
        build_hook_ass_subtitle(
            hook_text,
            hook_text_start,
            hook_text_end,
            hook_ass_path
        )
        
        # Generate CTA overlay (last 3 seconds of total video)
        cta_start = total_dur - cta_last_sec
        cta_ass_path = READY_TO_POST_DIR / f"{campaign_id}_cut{cut_idx}_cta.ass"
        build_cta_ass_subtitle(
            cta_text,
            cta_start,
            total_dur,
            cta_ass_path
        )
        
        # Render final video
        suffix = '_ig' if cut_idx == 0 else '_tt'
        output_path = READY_TO_POST_DIR / f"{campaign_id}{suffix}.mp4"
        
        success = render_mashup_with_overlays(
            creator_file, hook_start, hook_end,
            screen_file, screen_start, screen_end,
            output_path,
            hook_text, cta_text,
            speech_ass, hook_ass_path, cta_ass_path,
            hook_text_end=hook_text_end,
            cta_start_offset=cta_last_sec,
            punch_zoom_sec=punch_zoom_sec,
            punch_zoom_factor=punch_zoom_factor,
            creator_max_share=creator_max_share
        )
        
        if success:
            results['cuts_generated'] += 1
            results['cuts'].append({
                'cut_index': cut_idx,
                'output_path': str(output_path),
                'suffix': suffix,
                'creator_file': str(creator_file),
                'screen_file': str(screen_file),
                'total_duration': total_dur,
                'creator_share': creator_share
            })
            print(f"Cut {cut_idx + 1} completed: {output_path}")
        else:
            print(f"Cut {cut_idx + 1} FAILED")
    
    return results


def send_mashup_to_telegram(
    results: Dict[str, Any],
    campaign: Dict[str, Any]
) -> bool:
    """Send generated mashup cuts to Telegram with captions."""
    api_keys = get_api_keys()
    bot_token = api_keys.get('telegram_bot_token')
    chat_id = api_keys.get('telegram_chat_id')
    
    if not bot_token or not chat_id:
        print("Telegram credentials not configured - skipping notification")
        return False
    
    if not results.get('cuts'):
        return False
    
    required_hashtags = campaign.get('required_hashtags', [])
    required_mention = campaign.get('required_mention', '')
    cta_question = campaign.get('rules', {}).get('cta_question', '')
    
    for cut in results['cuts']:
        output_path = Path(cut['output_path'])
        if not output_path.exists():
            continue
        
        # Build caption
        lines = []
        lines.append(f"<b>{campaign.get('name', 'Mashup Campaign')}</b>")
        lines.append("")
        lines.append(f"CPM: ${campaign.get('cpm_usd', 0)} | Max Payout: ${campaign.get('max_payout_usd', 0)}")
        lines.append(f"Min Views: {campaign.get('min_views', 0):,}")
        lines.append("")
        lines.append(f"<i>Cut {cut['cut_index'] + 1} ({cut['suffix'][1:].upper()})</i>")
        lines.append(f"Duration: {cut.get('total_duration', 0):.1f}s")
        lines.append("")
        
        if required_hashtags:
            lines.append("Hashtags: " + " ".join(required_hashtags))
        if required_mention:
            lines.append(f"Required mention: {required_mention}")
        lines.append("")
        lines.append(f"CTA: {cta_question}")
        lines.append("")
        lines.append("⚠️ Sponsored toggle ON required")
        
        caption = '\n'.join(lines)
        if len(caption) > 1024:
            caption = caption[:1020] + "..."
        
        print(f"Sending {output_path.name} to Telegram...")
        
        url = f"https://api.telegram.org/bot{bot_token}/sendVideo"
        try:
            with open(output_path, 'rb') as video_file:
                files = {'video': (output_path.name, video_file, 'video/mp4')}
                data = {'caption': caption, 'parse_mode': 'HTML'}
                response = requests.post(url, files=files, data=data, timeout=120)
                result = response.json()
                
                if result.get('ok'):
                    print(f"Sent successfully")
                else:
                    print(f"Telegram error: {result}")
        except Exception as e:
            print(f"Telegram send error: {e}")
    
    return True


def run_mashup_pipeline(
    campaign_id: str,
    max_cuts: int = 2,
    dry_run: bool = False,
    notify: bool = True
) -> Dict[str, Any]:
    """Main entry point for mashup pipeline."""
    # Load campaign
    from config import get_campaign_by_id
    campaign = get_campaign_by_id(campaign_id)
    
    if not campaign:
        return {'error': f'Campaign not found: {campaign_id}'}
    
    if not campaign.get('active'):
        return {'error': f'Campaign not active: {campaign_id}'}
    
    print("=" * 60)
    print(f"Mashup Pipeline: {campaign.get('name')}")
    print("=" * 60)
    
    results = process_mashup_campaign(campaign, max_cuts, dry_run)
    
    if 'error' in results:
        return results
    
    if dry_run:
        print("\n[DRY RUN] Would generate the following cuts:")
        for cut in results.get('cuts', []):
            print(f"  Cut {cut['cut_index'] + 1}: {cut['total_duration']:.1f}s, creator share {cut['creator_share']*100:.1f}%")
        return results
    
    if notify and results.get('cuts_generated', 0) > 0:
        print("\nSending to Telegram...")
        send_mashup_to_telegram(results, campaign)
    
    print("\n" + "=" * 60)
    print(f"Mashup Complete: {results['cuts_generated']} cuts generated")
    print("=" * 60)
    
    return results


if __name__ == "__main__":
    # Test the mashup agent
    print(f"FFmpeg available: {check_ffmpeg_available()}")
    print(f"FFmpeg libass: {check_ffmpeg_libass()}")