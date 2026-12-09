# Whop Content Rewards Clipping Pipeline

A production-ready, $0-budget video clipping pipeline for creating TikTok/Whop Shorts content from YouTube videos. Built for both local Windows execution and GitHub Actions automation.

## Overview

This pipeline automates the process of:
1. **Scouting** - Extracting video transcripts without downloading entire videos
2. **Hook Detection** - Analyzing transcripts to identify viral clip segments
3. **Clipping** - Downloading and rendering optimized short clips
4. **Notification** - Sending finished clips to Telegram

## Project Structure

```
whop-clipper/
├── .env.example           # Environment variable template
├── .gitignore            # Git ignore rules
├── requirements.txt      # Python dependencies
├── README.md             # This file
├── campaigns/
│   └── campaigns.json    # Campaign configurations
├── src/
│   ├── config.py         # Configuration loader
│   ├── scout_agent.py    # Video scouting and transcript fetching
│   ├── hook_agent.py     # LLM-based clip proposal generation
│   ├── clipper_agent.py  # yt-dlp and ffmpeg processing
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

### CLI Arguments

| Argument | Required | Default | Description |
|----------|----------|---------|-------------|
| `--url` | Yes | - | YouTube video URL to process |
| `--campaign-id` | No | First active campaign | Campaign to use |
| `--max-clips` | No | 1 | Maximum clips to generate |
| `--dry-run` | No | False | Analyze only, skip download |
| `--verbose` | No | False | Enable detailed output |

### GitHub Actions Workflow

1. Go to `Actions` tab in your GitHub repository
2. Select "Clip Pipeline" workflow
3. Click "Run workflow"
4. Enter YouTube URL
5. Optionally specify campaign ID and max clips
6. Toggle dry-run if needed

## Campaign Configuration

Edit `campaigns/campaigns.json` to define your campaigns:

```json
[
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
]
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

### 4. Notifier Agent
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

## License

This project is provided as-is for educational and automation purposes.

## Contributing

1. Fork the repository
2. Create feature branch
3. Make changes
4. Submit pull request

---

Built for Whop Content Rewards automation pipeline.