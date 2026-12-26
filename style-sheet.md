# Bangla Trendz — Always-On Channel Style Sheet

Every automated YouTube Short follows this consistent, 100% free visual identity:

- **Format:** `1080x1920` (9:16 vertical), `30fps`, target **`~50s`** (`6` scenes)
- **Motion:** Cosine-eased smooth zoom/pan (`ENABLE_EASED_MOTION=true`), zero jitter
- **Transitions:** Varied FFmpeg `xfade` (`slideleft`, `fade`, `wipeleft`, `smoothup`, `0.28s`) with synced `acrossfade`
- **Voices:** Multi-person Indian Bengali (`bn-IN-BashkarNeural` ↔ `bn-IN-TanishaaNeural`, `+12%`)
- **Captions:** Karaoke-style 3-word Bengali captions synced via `edge-tts WordBoundary` (active word highlighted in electric yellow `#FFEA00` with crisp black outline; HarfBuzz preserves Bengali conjuncts)
- **Brand HUD:** Subtle top-left **`Bangla Trendz`** pill + top-right **scene progress counter (`01/06`)** + animated cyan top progress bar + final **`SUBSCRIBE 🔔`** CTA pill
- **Audio:** Subtle copyright-free BGM (`assets/music/*.mp3` at `0.08` volume)
- **Media Safety:** Wikipedia API + relevance-guarded Wikimedia Commons (auto CC credits) + local `assets/animations/*.mp4` loops (no news `og:image` scraping)
- **Cost:** **₹0 forever** (zero paid APIs, pinned `requirements.txt`)
