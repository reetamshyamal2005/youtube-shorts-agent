# 100% Free Automated Bengali YouTube Shorts Super Agent

Ei agent ta **completely free** tools diye automatic vabe:
1. **Live Trend Analyze** kore (Google Trends RSS `IN,BD` + YouTube Data API v3 `mostPopular`).
2. **Gemini API (Free Tier)** diye sobcheye viral safe Bengali Shorts topic pick kore ebong **hook, script, scene visuals, title, description, tags** generate kore.
3. **Edge-TTS (100% Free)** diye natural **Bangla Neural Voiceover** banay (`bn-IN-BashkarNeural` / `bn-IN-TanishaaNeural` / `bn-BD-PradeepNeural` / `bn-BD-NabanitaNeural`).
4. **Pexels / Pixabay (100% Free)** theke vertical 9:16 stock video/photo niye **FFmpeg + HarfBuzz Bengali subtitles** diye `1080x1920` Short MP4 render kore.
5. **YouTube Data API v3** diye direct apnar YouTube channel e title, description, tags soho auto-upload kore.
6. `data/history.json` e record rakhe jate **ek topic 2 bar repeat na hoy**.

---

## Step 1: Install FFmpeg & Python Packages (Windows)

```powershell
# FFmpeg install (ekbar install korlei hobe)
winget install Gyan.FFmpeg

# Terminal restart kore Python packages install korun
pip install -r requirements.txt
```

## Step 2: Free API Keys Collect Korun

1. `.env.example` file copy kore `.env` nam din.
2. **Gemini API Key (FREE):** https://aistudio.google.com/apikey -> `GEMINI_API_KEY`
3. **Pexels API Key (FREE):** https://www.pexels.com/api/ -> `PEXELS_API_KEY`
4. *(Optional)* **Pixabay API Key (FREE backup):** https://pixabay.com/api/docs/ -> `PIXABAY_API_KEY`
5. *(Optional)* **YouTube Data API Key (FREE trend bonus):** Google Cloud Console -> YouTube Data API v3 -> `YOUTUBE_API_KEY`

> **Tip:** `assets/music/` folder e kono royalty-free `.mp3` rakhle agent automatic halka volume e background music mix kore debe!

## Step 3: Local Test (Upload chara)

Prothome dry-run kore dekhen trend + script kemon hocche:
```powershell
python main.py --dry-run
```

Tarpor full video generate kore local e dekhun (`output/` folder e save hobe):
```powershell
python main.py --skip-upload
```

## Step 4: YouTube Channel Connect Korun (1-time Setup)

1. [Google Cloud Console](https://console.cloud.google.com/) e giye notun project banan.
2. **YouTube Data API v3** enable korun.
3. **OAuth consent screen** configure korun (External -> Testing mode e nijer Gmail ke **Test user** hisebe add korun).
4. **Credentials -> Create Credentials -> OAuth client ID -> Desktop app** create kore JSON file download korun.
5. File ta rename kore project folder e `client_secrets.json` nam diye rakhun.
6. Terminal e chalun:
```powershell
python setup_auth.py
```
Browser khulbe -> apnar YouTube channel select kore Allow korun -> `token.json` save hoye jabe!

Ebar test upload (`private` mode):
```powershell
python main.py --privacy private
```
Sob thik thakle `.env` e `UPLOAD_PRIVACY=public` kore din!

---

## Step 5: Full Automation (2 ta Option)

### Option A: Windows PC te Daily Automatic
```powershell
powershell -ExecutionPolicy Bypass -File .\schedule_windows.ps1 -RunTime "12:00"
```

### Option B: GitHub Actions (PC off thakleo Cloud e Daily Free Cholbe!)
1. Ei project ta ekta **private GitHub repo** te push korun.
2. GitHub Repo -> **Settings -> Secrets and variables -> Actions -> Secrets** e add korun:
   - `GEMINI_API_KEY`
   - `PEXELS_API_KEY`
   - `YOUTUBE_TOKEN_JSON` *(apnar `token.json` file er puro text copy-paste korun)*
   - *(Optional)* `PIXABAY_API_KEY`, `YOUTUBE_API_KEY`
3. *(Optional)* **Variables** tab e `UPLOAD_PRIVACY=public`, `VOICE_NAME=bn-IN-BashkarNeural`, `TREND_REGIONS=IN,BD` set korte paren.
4. **Actions** tab e giye **Daily Bengali YouTube Shorts Agent -> Run workflow** diye test korun!
