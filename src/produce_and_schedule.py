import os
import sys
import shutil
import subprocess
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

load_dotenv(dotenv_path=BASE_DIR / ".env")

VENV_SCRIPTS = BASE_DIR / ".venv" / "Scripts"
ytdlp_path = str(VENV_SCRIPTS / "yt-dlp.exe") if (VENV_SCRIPTS / "yt-dlp.exe").exists() else (shutil.which("yt-dlp") or "yt-dlp")
ffmpeg_path = shutil.which("ffmpeg") or "ffmpeg"

YOUTUBE_URL = "https://www.youtube.com/watch?v=un1HFMVu4_k"

CLIPS = [
    {
        "id": "clip1_pec_surgery",
        "title": "The Surgeon FORGOT to Attach His Chest! 💀 | 2 Bears 1 Cave Ep. 351 #shorts",
        "start": "00:21:40",
        "end": "00:22:30",
        "desc": "Tom Segura found out 6 years later that the doctor never attached his pec muscle!\nFull episode link in bio!\n\n#2BearsWeekly #TomSegura #BertKreischer #shorts #comedy"
    },
    {
        "id": "clip2_leprechaun_phobia",
        "title": "NFL Player Terrified of Leprechauns?! 😂 | 2 Bears 1 Cave Ep. 351 #shorts",
        "start": "00:49:00",
        "end": "00:49:45",
        "desc": "Leonard Fournette biggest fear at Walmart will make you cry laughing! 2 Bears 1 Cave Ep. 351.\nFull episode link in bio!\n\n#2BearsWeekly #TomSegura #BertKreischer #shorts #comedy"
    }
]

def render_vertical(clip):
    raw = OUTPUT_DIR / f"{clip['id']}_raw.mp4"
    final = OUTPUT_DIR / f"{clip['id']}_shorts.mp4"

    print(f"\n[1/3] Fast-downloading 1080p slice: {clip['start']} -> {clip['end']}...")
    # حصر الدقة بـ 1080p مع ميزة إعادة الاتصال التلقائي السريع
    dl_cmd = [
        ytdlp_path,
        "--download-sections", f"*{clip['start']}-{clip['end']}",
        "-f", "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best",
        "--downloader-args", "ffmpeg_i:-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
        "--force-keyframes-at-cuts",
        "-o", str(raw),
        YOUTUBE_URL
    ]
    subprocess.run(dl_cmd, check=True)

    print("[2/3] Rendering 9:16 vertical layout (Preset: veryfast)...")
    vf = "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg];[0:v]scale=1080:-1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"
    ff_cmd = [
        ffmpeg_path, "-y",
        "-i", str(raw),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "20",
        "-c:a", "aac",
        "-b:a", "128k",
        str(final)
    ]
    subprocess.run(ff_cmd, check=True)

    if raw.exists():
        raw.unlink()
    return final

def dispatch_telegram(file_path, clip):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("[!] Telegram credentials missing in .env")
        return
    import requests
    caption = f"🎬 جاهز للنشر على YouTube Shorts\n\n📌 العنوان:\n{clip['title']}\n\n📝 الوصف:\n{clip['desc']}"
    print(f"[3/3] Sending {clip['id']} to Telegram...")
    with open(file_path, "rb") as f:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendVideo",
            data={"chat_id": chat_id, "caption": caption},
            files={"video": f}
        )
    print(f"[SUCCESS] Dispatched {clip['id']} successfully!")

if __name__ == "__main__":
    for c in CLIPS:
        f = render_vertical(c)
        dispatch_telegram(f, c)
    print("\n[SUCCESS] Pipeline execution finished!")
