# Bangla Trendz — 100% Free Automated Bengali YouTube Shorts Agent

An open-source, **100% free**, end-to-end automated YouTube Shorts pipeline for Bengali audiences (**India / West Bengal**). Runs 24×7 on **GitHub Actions** (even when your PC is off) with **zero paid APIs** and **pinned dependencies**.

## Features

- **Multi-Category Live Trend Analysis** ([trend_analyzer.py](agent/trend_analyzer.py)) — Google Trends RSS (`IN,BD`) + Google News RSS across **8 categories** (`gaming`, `sports`, `sharemarket`, `weather`, `nature`, `tech`, `plants`, `anime`) with smart category rotation.
- **5-Title Scoring + Fact-Check Guard** ([script_writer.py](agent/script_writer.py)) — Generates 5 Bengali titles in a single Gemini call (`gemini-3.5-flash-lite` with `gemini-3.8-flash` fallback), picks the highest-scoring one, and verifies narration claims against source context.
- **Multi-Person Indian Bengali Neural Voices** ([voice_generator.py](agent/voice_generator.py)) — Free `edge-tts` alternating **Male (`bn-IN-BashkarNeural`)** and **Female (`bn-IN-TanishaaNeural`)** voices with exact **`WordBoundary`** timestamps.
- **Pro Pure-FFmpeg Animation & Karaoke Captions** ([video_composer.py](agent/video_composer.py)):
  - Smooth cosine-eased camera motion (Zoom In/Out, Pan Left/Right)
  - Varied `xfade` transitions (`slideleft`, `fade`, `wipeleft`, `smoothup`) with synced `acrossfade`
  - **Karaoke-style Bengali active-word captions** via `libass`/HarfBuzz (proper conjunct rendering)
  - Subtle glow overlay, animated progress bar, bouncy `SUBSCRIBE` CTA pill
  - Toggle any effect in `.env` (`ENABLE_EASED_MOTION`, `ENABLE_KARAOKE`, `ENABLE_XFADE`, `ENABLE_GLOW_OVERLAY`)
- **Copyright-Safe Media + Auto CC Credits** ([media_fetcher.py](agent/media_fetcher.py)) — Prioritizes official **Wikipedia API** & relevance-guarded **Wikimedia Commons** photos (auto-appending license & artist credits to descriptions), optional Pexels/Pixabay, rotating AI art, and **6 built-in `1080x1920` animated MP4 loops** (`assets/animations/`).
- **2 Copyright-Free BGM Tracks** (`assets/music/`) synthesized locally via FFmpeg.
- **QA Quality-Check Sub-Agent** ([qa_agent.py](agent/qa_agent.py)) — Checks duration, `9:16` resolution, video/audio streams, file size, and SEO metadata before every upload.
- **Viral Bengali Quiz / Mini-Game Mode** ([quiz_generator.py](agent/quiz_generator.py)) — `python main.py --quiz` builds a 3-2-1 countdown quiz Short with ticking SFX and green answer reveal.
- **Auto-Cleanup & Deduplication** ([history.py](agent/history.py)) — Tracks `topic` + `topic_entity` to prevent duplicate uploads, logs metrics to `data/run_log.jsonl`, and deletes local MP4/JSON files right after upload.
- **Interactive Bengali Console & Audit** — `python chat.py` (Bangla/Banglish commands) and `python audit.py` (channel metrics dashboard).

## Quick Start (Local)

```powershell
# 1. Install FFmpeg (Windows) and pinned Python packages
winget install Gyan.FFmpeg
pip install -r requirements.txt

# 2. Copy config and add your free GEMINI_API_KEY
cp .env.example .env

# 3. Connect your YouTube channel (one-time OAuth)
python setup_auth.py

# 4. Test safely (no upload)
python main.py --dry-run
python main.py --skip-upload

# 5. Commands
python main.py              # Full trend -> video -> upload -> cleanup
python main.py --quiz       # Bengali countdown quiz Short
python main.py --topic "…"  # Manual topic override
python audit.py             # View upload stats & photo match rate
python chat.py              # Interactive Bengali command console
```

## 24×7 Free Cloud Automation (GitHub Actions)

Runs automatically twice daily via [`.github/workflows/daily_shorts.yml`](.github/workflows/daily_shorts.yml) at **`11:47 AM IST`** (`17 6 * * *`) and **`6:47 PM IST`** (`17 13 * * *`).

Add these in **Settings → Secrets and variables → Actions**:
- **Secrets:** `GEMINI_API_KEY`, `YOUTUBE_TOKEN_JSON` *(entire contents of `token.json`)*
- **Variables:** `UPLOAD_PRIVACY=public` *(optional: `VOICE_NAMES`, `VOICE_RATE`, `VISUAL_STYLE`)*

## Security & Privacy

- `.env`, `client_secrets.json`, `token.json`, `*.zip`, `output/`, and `tmp/` are excluded in `.gitignore`.
- Uses least-privilege `youtube.upload` scope only.
- Zero paid APIs, zero runtime `pip install --upgrade`, and all dependencies are pinned in `requirements.txt`.
