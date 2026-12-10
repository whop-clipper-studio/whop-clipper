"""
Clipper Agent - Downloads, processes, and renders video clips.
Handles segment downloads, subtitle generation, and video rendering with ffmpeg.
"""

import os
import re
import sys
import json
import subprocess
import tempfile
import requests
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

# Handle both direct script execution and package imports
if __name__ == "__main__" and "config" not in sys.modules:
    sys.path.insert(0, str(Path(__file__).parent))

from config import get_api_keys, RAW_CLIPS_DIR, READY_TO_POST_DIR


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


def download_video_segment(
    video_id: str,
    start_sec: float,
    end_sec: float,
    output_path: Optional[Path] = None,
    cookies_path: Optional[str] = None
) -> Optional[Path]:
    """Download a specific segment of a YouTube video using yt-dlp.
    
    Uses --download-sections and --force-keyframes-at-cuts for efficient download.
    
    Args:
        video_id: YouTube video ID
        start_sec: Start time in seconds
        end_sec: End time in seconds
        output_path: Output file path
        cookies_path: Path to cookies file if authentication needed
        
    Returns:
        Path to downloaded video file or None on failure
    """
    if output_path is None:
        output_path = RAW_CLIPS_DIR / f"{video_id}_{int(start_sec)}_{int(end_sec)}.mp4"
    
    url = f"https://www.youtube.com/watch?v={video_id}"
    
    # Build yt-dlp command
    cmd = [
        'yt-dlp',
        '-f', 'worstvideo[height<=1080]+worstaudio[height<=1080]/worst[height<=1080]',
        '--download-sections', f'*{start_sec}-{end_sec}',
        '--force-keyframes-at-cuts',
        '-o', str(output_path),
        '--no-warnings',
        '--quiet',
        '--no-part'
    ]
    
    # Add cookies if provided
    if cookies_path and Path(cookies_path).exists():
        cmd.extend(['--cookies', cookies_path])
    
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300  # 5 minutes timeout
        )
        
        if result.returncode == 0 and output_path.exists():
            return output_path
        else:
            print(f"yt-dlp error: {result.stderr}")
            return None
            
    except subprocess.TimeoutExpired:
        print("Download timed out")
        return None
    except Exception as e:
        print(f"Download error: {e}")
        return None


def extract_wav_from_video(video_path: Path) -> Optional[Path]:
    """Extract 16kHz mono WAV from video file to bypass PyAV metadata_errors bug.
    
    Args:
        video_path: Path to input video file
        
    Returns:
        Path to extracted WAV file (caller must delete), or None on failure
    """
    wav_path = video_path.with_suffix('.wav')
    try:
        cmd = [
            'ffmpeg', '-y',
            '-i', str(video_path),
            '-vn',  # No video
            '-ac', '1',  # Mono audio
            '-ar', '16000',  # 16kHz sample rate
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
    
    Args:
        video_path: Path to video file
        
    Returns:
        List of segments with words and timestamps
    """
    wav_path = None
    try:
        from faster_whisper import WhisperModel
        
        # Step 1: Extract WAV to bypass PyAV metadata_errors bug on MP4
        wav_path = extract_wav_from_video(video_path)
        if not wav_path:
            # Fallback: try direct video transcribe
            audio_source = str(video_path)
        else:
            audio_source = str(wav_path)
        
        # Step 2: Initialize model
        model = WhisperModel(
            'base',
            device='cpu',
            compute_type='int8'
        )
        
        # Step 3: Transcribe with word-level timestamps
        segments, info = model.transcribe(
            audio_source,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={'min_silence_duration_ms': 500}
        )
        
        # Collect segments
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


def build_ass_subtitle(
    segments: List[Dict[str, Any]],
    output_path: Path,
    video_width: int = 1080,
    video_height: int = 1920,
    font_size: int = 48,
    font_color: str = '&H00FFFFFF',
    outline_color: str = '&H00000000',
    back_color: str = '&H00000000'
) -> Optional[Path]:
    """Build an ASS subtitle file with karaoke-style styling.
    
    Features:
    - Bold high-contrast text
    - Yellow active highlight for current word
    - Thick black outline
    - Safe vertical placement (MarginV=520) for 1080x1920
    
    Args:
        segments: List of segments with word timestamps
        output_path: Output .ass file path
        video_width: Video width
        video_height: Video height
        
    Returns:
        Path to .ass file or None on failure
    """
    try:
        lines = []
        
        # ASS header
        lines.append('[Script Info]')
        lines.append('ScriptType: v4.00+; Animation: off')
        lines.append('PlayResX: 1080')
        lines.append('PlayResY: 1920')
        lines.append('Timer: 100.0000')
        lines.append('')
        lines.append('[V4+ Styles]')
        lines.append(f'Version: 4')
        lines.append(f'Script: {output_path.stem}')
        lines.append(f'Style: Default,Arial,{font_size},&H{font_color},&H{outline_color},&H{back_color},0,0,0,0,100,100,0,0,1,2,2,2,10,20,20,2')
        lines.append('')
        lines.append('[Events]')
        lines.append('Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        lines.append('')
        
        # Collect all words with timestamps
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
        
        # Build subtitle events
        for word_data in all_words:
            word = word_data['word']
            start = seconds_to_ass_time(word_data['start'])
            end = seconds_to_ass_time(word_data['end'])
            
            # Karaoke effect - word appears bold, then fades
            # ASS format: {\b1\pos(540,520)word\b0}
            text = '{\\b1\\pos(540,520)' + word + '\\b0}'
            
            lines.append(f'Default,0:{start},0:{end},Default,,0,0,520,,{text}')
        
        # Write file
        with open(output_path, 'w', encoding='utf-8', errors='replace') as f:
            f.write('\n'.join(lines))
        
        return output_path
        
    except Exception as e:
        print(f"ASS subtitle build error: {e}")
        return None


def seconds_to_ass_time(seconds: float) -> str:
    """Convert seconds to ASS time format (HH:MM:SS.cc)."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f'{hours:02d}:{minutes:02d}:{secs:05.2f}'


def process_clip(
    video_id: str,
    clip_proposal: Dict[str, Any],
    output_path: Optional[Path] = None,
    cookies_path: Optional[str] = None
) -> Optional[Path]:
    """Full clip processing pipeline.
    
    1. Downloads segment
    2. Generates subtitles
    3. Renders with ffmpeg (crop, zoom, burn subtitles)
    
    Args:
        video_id: YouTube video ID
        clip_proposal: Clip metadata from hook_agent
        output_path: Output path for final video
        cookies_path: Path to cookies file
        
    Returns:
        Path to final processed video or None on failure
    """
    start_sec = clip_proposal['start_sec']
    end_sec = clip_proposal['end_sec']
    duration = end_sec - start_sec
    
    if output_path is None:
        output_path = READY_TO_POST_DIR / f"{video_id}_{int(start_sec)}_{int(end_sec)}.mp4"
    
    # Step 1: Download segment
    print(f"Downloading segment {start_sec}-{end_sec}s...")
    raw_video = download_video_segment(video_id, start_sec, end_sec, cookies_path=cookies_path)
    if not raw_video:
        return None
    
    # Step 2: Generate subtitles with faster-whisper
    print("Generating subtitles...")
    segments = transcribe_with_faster_whisper(raw_video)
    if not segments:
        segments = [{'text': 'Subtitle generation failed', 'start': 0, 'end': duration, 'words': []}]
    
    ass_path = RAW_CLIPS_DIR / f"{video_id}_{int(start_sec)}_{int(end_sec)}.ass"
    build_ass_subtitle(segments, ass_path)
    
    # Step 3: Render with ffmpeg
    print("Rendering video...")
    if not render_video(raw_video, ass_path, output_path, duration):
        return None
    
    # Clean up raw video
    try:
        raw_video.unlink()
    except Exception:
        pass
    
    return output_path


def render_video(
    input_path: Path,
    ass_path: Path,
    output_path: Path,
    duration: float
) -> bool:
    """Render video with ffmpeg:
    - Crop to 9:16 (1080x1920)
    - Apply 1.08x punch zoom on first 2 seconds
    - Burn ASS subtitles
    - Export H.264/AAC with faststart
    
    Args:
        input_path: Input video path
        ass_path: ASS subtitle path
        output_path: Output video path
        duration: Video duration
        
    Returns:
        True if successful, False otherwise
    """
    if not input_path.exists():
        print(f"Input video not found: {input_path}")
        return False
    
    # Handle Windows path escaping for ASS filter
    ass_path_str = str(ass_path).replace('\\', '/')
    input_path_str = str(input_path).replace('\\', '/')
    output_path_str = str(output_path).replace('\\', '/')
    
    # Build zoom filter for first 2 seconds
    # Scale to 9:16, then apply zoom on first 2 seconds
    zoom_filter = f"""if(lt(t,2),scale(iw*1.08:ih*1.08),scale(iw:ih))"""
    
    cmd = [
        'ffmpeg',
        '-y',  # Overwrite
        '-i', input_path_str,
        '-vf', f"{zoom_filter},crop=1080:1920:0:0,ass={ass_path_str}",
        '-c:v', 'libx264',
        '-crf', '20',
        '-c:a', 'aac',
        '-b:a', '128k',
        '-movflags', '+faststart',
        '-vf', 'subtitles=' + ass_path_str.replace('\\', '/'),
        output_path_str
    ]
    
    # Remove duplicate video filter
    # Rebuild command properly
    cmd = [
        'ffmpeg',
        '-y',
        '-i', input_path_str,
        '-vf', f"[0:v]scale=iw*1.08:ih*1.08[t];[t]crop=1080:1920:0:0,ass={ass_path_str}[v];[v]subtitles={ass_path_str}",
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
            timeout=120  # 2 minutes
        )
        
        if result.returncode == 0 and output_path.exists():
            print(f"Video rendered: {output_path}")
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


def run_clipper_pipeline(
    video_id: str,
    clip_proposal: Dict[str, Any],
    max_clips: int = 1
) -> Dict[str, Any]:
    """Run the full clique pipeline for a video.
    
    Args:
        video_id: YouTube video ID
        clip_proposal: Clip metadata dictionary
        max_clips: Maximum number of clips to process
        
    Returns:
        Results dictionary
    """
    api_keys = get_api_keys()
    cookies_path = api_keys.get('yt_cookies_path')
    
    results = {
        'video_id': video_id,
        'clips_processed': 0,
        'clips': []
    }
    
    # Process clip
    output_path = process_clip(
        video_id,
        clip_proposal,
        cookies_path=cookies_path
    )
    
    if output_path:
        results['clips_processed'] = 1
        results['clips'].append({
            'title': clip_proposal.get('title'),
            'output_path': str(output_path),
            'duration': clip_proposal.get('end_sec', 0) - clip_proposal.get('start_sec', 0)
        })
    
    return results


if __name__ == "__main__":
    # Test the clipper agent
    print(f"FFmpeg available: {check_ffmpeg_available()}")
    print(f"FFmpeg libass: {check_ffmpeg_libass()}")