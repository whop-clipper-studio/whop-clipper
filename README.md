# Whop Content Rewards Clipping Pipeline

A production-ready, $0-budget video clipping pipeline for creating TikTok/Whop Shorts content from YouTube videos. Built for both local Windows execution and GitHub Actions automation.

## Overview

This pipeline automates the process of:
1. **Scouting** - Extracting video transcripts without downloading entire videos
2. **Hook Detection** - Analyzing transcripts to identify viral clip segments
3. **Virality Prediction** - Scoring clip candidates 0-100 across multiple dimensions
4. **Clipping** - Downloading and rendering optimized short clips
5. **Mashup** - Combining creator footage with screen recordings for Google-Drive campaigns
6. **Notification** - Sending finished clips to Telegram

## Project Structure

```
whop-clipper/
├── .env.example           # Environment variable template
├── .gitignore            # Git ignore rules (excludes .env, raw_clips/, ready_to_post/, etc.)
├── requirements.txt      # Python dependencies
├── README.md             # This file
├── campaigns/
│   └── campaigns.json    # Campaign configurations
├── src/
│   ├── config.py         # Configuration loader
│   ├── scout_agent.py    # Video scouting and transcript fetching
│   ├── hook_agent.py     # LLM-based clip proposal generation
│   ├── virality_agent.py # Virality scoring and ranking (0-100)
│   ├── clipper_agent.py  # yt-dlp and ffmpeg processing with WAV extraction
│   ├── mashup_agent.py   # Google-Drive mashup campaign support
│   ├── notifier_agent.py # Telegram video delivery
│   └── run_pipeline.py   # Main CLI runner
└── .github/workflows/
    └── clip_pipeline.yml # GitHub Actions workflow
```

## Setup Instructions

### Local Windows Setup

1. **Install Python 3.11+**
   - Download from https://www.python.org/downloads/
   - Ensure Python is added to PATH

2. **Install FFmpeg**
   - Download from https://ffmpeg.org/download.html
   - Extract and add `bin` folder to system PATH
   - Verify: `ffmpeg -version`

3. **Clone and Setup**
   ```powershell
   cd C:\Whop-Clipper
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. **Configure Environment**
   ```powershell
   copy .env.example .env
   # Edit .env with your API keys
   ```

5. **Test CLI**
   ```powershell
   python src\run_pipeline.py --help
   ```

### GitHub Actions Setup

1. **Create Organization/Repository Secrets**
   Go to: `Settings` > `Secrets and variables` > `Actions` > `New repository secret`

   Required secrets:
   - `GEMINI_API_KEY` - Your Google Gemini API key
   - `GROQ_API_KEY` - Your Groq API key
   - `OPENROUTER_API_KEY` - Your OpenRouter API key
   - `TELEGRAM_BOT_TOKEN` - Bot token from @BotFather
   - `TELEGRAM_CHAT_ID` - Target chat ID for video delivery
   - `YT_COOKIES_B64` - (Optional) Base64-encoded YouTube cookies for private content

2. **Add New Repository**
   ```bash
   git remote add origin https://github.com/<ORG>/whop-clipper.git
   git push -u origin main
   ```

## Usage

### CLI Commands

```bash
# YouTube Clip Mode (default)
# Dry run - analyze transcript only
python src/run_pipeline.py --url "https://youtube.com/watch?v=VIDEO_ID" --dry-run

# Full pipeline with default campaign
python src/run_pipeline.py --url "https://youtube.com/watch?v=VIDEO_ID"

# Specific campaign with multiple clips
python src/run_pipeline.py --url "https://youtube.com/watch?v=VIDEO_ID" \
  --campaign-id sample_campaign \
  --max-clips 3

# Verbose output
python src/run_pipeline.py --url "https://youtube.com/watch?v=VIDEO_ID" --verbose
```

### Mashup Mode (Google-Drive Campaigns)

```bash
# Dry run - check campaign configuration
python src/run_pipeline.py --mode mashup --campaign-id hintora_ai --dry-run

# Generate 2 distinct cuts for Instagram and TikTok
python src/run_pipeline.py --mode mashup --campaign-id hintora_ai --max-clips 2

# MENA Tech Talks campaign
python src/run_pipeline.py --mode mashup --campaign-id mena_tech_talks --max-clips 2
```

### CLI Arguments

| Argument | Required | Default | Description |
|----------|----------|---------|-------------|
| `--mode` | No | `clip` | Pipeline mode: `clip` (YouTube) or `mashup` (local files) |
| `--url` | Yes (clip mode) | - | YouTube video URL to process |
| `--campaign-id` | No | First active campaign | Campaign to use |
| `--max-clips` | No | 1 (clip) / 2 (mashup) | Maximum clips/cuts to generate |
| `--dry-run` | No | False | Analyze only, skip download |
| `--verbose` | No | False | Enable detailed output |
| `--no-notify` | No | False | Skip Telegram notification |

### GitHub Actions Workflow

1. Go to `Actions` tab in your GitHub repository
2. Select "Clip Pipeline" workflow
3. Click "Run workflow"
4. Enter YouTube URL (for clip mode) or leave empty (for mashup mode)
5. Specify campaign ID: `hintora_ai` or `mena_tech_talks`
6. Set max-clips (1 or 2)

## Campaign Configuration

Edit `campaigns/campaigns.json` to define your campaigns:

### YouTube Clip Campaign

```json
{
  "id": "sample_campaign",
  "name": "Viral Shorts Campaign",
  "platform": "tiktok_whop",
  "cpm_usd": 2.5,
  "max_payout_usd": 150.0,
  "min_views": 10000,
  "required_hashtags": ["#viral", "#shorts", "#trending"],
  "rules": {
    "min_duration": 20,
    "max_duration": 45,
    "vertical_only": true,
    "first_2sec_climax": true
  },
  "source_channels": ["UC_channel_id_here"],
  "active": true
}
```

### Hintora.ai Mashup Campaign

```json
{
  "id": "hintora_ai",
  "name": "Hintora.ai Mashup Campaign",
  "platform": "contentrewards",
  "cpm_usd": 2.0,
  "max_payout_usd": 250.0,
  "min_views": 2000,
  "required_hashtags": ["#hintora_partner"],
  "rules": {
    "min_duration": 20,
    "max_duration": 26,
    "vertical_only": true,
    "creator_max_share": 0.45,
    "hook_duration_sec": 7,
    "hook_max_duration_sec": 10,
    "screen_duration_sec": 12,
    "screen_max_duration_sec": 16,
    "cta_question": "Which app would you ask it about first?",
    "cta_last_sec": 3,
    "punch_zoom_first_sec": 2,
    "punch_zoom_factor": 1.08
  },
  "creators_dir": "raw_clips/hintora/creators",
  "screens_dir": "raw_clips/hintora/screens",
  "active": true
}
```

## How It Works

### 1. Scout Agent
- Extracts YouTube video IDs from various URL formats
- Fetches transcripts via `youtube-transcript-api` (no video download)
- Supports multiple transcript languages with auto-translation

### 2. Hook Agent
- Uses LLM (Gemini/Groq/OpenRouter) to analyze transcripts
- Enforces **Climax Hook-First Rule**: clips always start with the peak moment
- Generates metadata: title, timestamps, caption, hashtags, viral rationale

### 3. Clipper Agent
- Downloads ONLY the required segment using `yt-dlp --download-sections`
- Generates word-level timestamps with `faster-whisper` (CPU, int8 quantized)
- Creates `.ass` subtitles with karaoke-style styling
- Renders with ffmpeg: 9:16 crop, 1.08x punch zoom, burned subtitles

### 4. Mashup Agent (NEW)
For Google-Drive campaigns (Hintora.ai, MENA Tech Talks):
- Reads creator videos from `raw_clips/<campaign>/creators/`
- Reads screen recordings from `raw_clips/<campaign>/screens/`
- Uses `faster-whisper` + energy/speech-start detection to find 7-10s opening hooks
- Selects 12-16s active screen segments
- Enforces creator footage <= 42% (Hintora <50% rule compliance)
- 1080x1920 rendering with:
  - Creator clip: 9:16 frame with 1.08x punch zoom on first 2s
  - Screen recording: blurred dark background + centered crisp UI capture
  - Hook text overlay (0-3s): "Stop reading AI. Start seeing it."
  - CTA overlay (last 3s): "Which app would you ask it about first?"
  - Burned word-chunk `.ass` subtitles via `libass`
- Generates 2 distinct cuts (`_ig.mp4` and `_tt.mp4`) with different segments

### 5. Notifier Agent
- Sends processed videos to Telegram
- Includes HTML-formatted caption with campaign details
- Ready for copy-paste to TikTok/Whop submission

## API Key Setup

### Gemini
1. Go to https://makersuite.google.com/app/apikey
2. Create API key
3. Add to `.env` as `GEMINI_API_KEY`

### Groq
1. Go to https://platform.groq.com/keys
2. Create new API key
3. Add to `.env` as `GROQ_API_KEY`

### OpenRouter
1. Go to https://openrouter.ai/keys
2. Create API key
3. Add to `.env` as `OPENROUTER_API_KEY`

### Telegram Bot
1. Start @BotFather on Telegram
2. `/newbot` and follow instructions
3. Copy token to `.env` as `TELEGRAM_BOT_TOKEN`
4. Add bot to your channel/group
5. Get chat ID with: `https://api.telegram.org/bot<token>/getUpdates`

## Output

Processed videos are saved to `ready_to_post/` with:
- Resolution: 1080x1920 (9:16 vertical)
- Codec: H.264 video, AAC audio
- Bitrate: CRF 20 (high quality)
- Subtitles: Burned into video
- File size: ~10-20 MB per 30-second clip

## Troubleshooting

### FFmpeg Not Found
```powershell
ffmpeg -version
# If not found, add FFmpeg bin directory to PATH
```

### Transcript Not Available
- Video must have auto-generated or manual captions
- Some channels disable transcripts

### API Key Errors
- Verify keys are correct in `.env`
- Check API quotas and billing status
- Test keys independently

### Download Issues
- Try adding YouTube cookies via `YT_COOKIES_PATH`
- Private videos require authentication

### Whisper/PyAV Error
- The pipeline extracts audio to WAV format before transcribing to avoid PyAV metadata_errors
- Ensure faster-whisper>=1.2.1 is installed

## License

This project is provided as-is for educational and automation purposes.

## Contributing

1. Fork the repository
2. Create feature branch
3. Make changes
4. Submit pull request

---

Built for Whop Content Rewards automation pipeline.