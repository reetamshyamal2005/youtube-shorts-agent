"""Interactive Bengali / Banglish command console for the YouTube Shorts Super Agent."""

from __future__ import annotations

import subprocess
import sys

from google import genai

from agent.config import AgentConfig
from agent.self_updater import maybe_auto_update


def _ask_gemini_bangla(config: AgentConfig, user_text: str) -> str:
    if not config.gemini_api_key:
        return "GEMINI_API_KEY সেট করা নেই। .env ফাইল চেক করুন।"
    client = genai.Client(api_key=config.gemini_api_key)
    prompt = (
        "You are a friendly Bengali YouTube Shorts assistant managing an automated "
        "free YouTube Shorts channel (topics: gaming, sports, share market, weather, "
        "nature, tech, plants, anime). Reply briefly and helpfully in natural Bengali.\n\n"
        f"User: {user_text}"
    )
    for model_name in (config.gemini_model, "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt)
            return (resp.text or "").strip()
        except Exception:
            continue
    return "এই মুহূর্তে AI ব্যস্ত আছে, কিছুক্ষণ পর আবার চেষ্টা করুন।"


def main() -> None:
    config = AgentConfig()
    config.ensure_dirs()

    print("=== YouTube Shorts Super Agent — বাংলা কমান্ড কনসোল ===")
    print("কমান্ড উদাহরণ:")
    print("  - 'report' / 'রিপোর্ট'   → অডিট রিপোর্ট ও সব লিংক দেখুন")
    print("  - 'schedule' / 'সময়'    → পরবর্তী অটো-আপলোড সময় দেখুন")
    print("  - 'post' / 'বানাও'      → এখনই একটি নতুন ট্রেন্ডিং Short আপলোড করুন")
    print("  - 'quiz' / 'কুইজ'       → বাংলা কুইজ/মিনি-গেম (৩-২-১ কাউন্টডাউন) Short আপলোড করুন")
    print("  - 'topic: <বিষয়>'       → নির্দিষ্ট টপিকে Short বানিয়ে আপলোড করুন")
    print("  - 'update' / 'আপডেট'    → লাইব্রেরি লেটেস্ট ভার্সনে আপডেট করুন")
    print("  - 'exit' / 'বন্ধ'       → বের হয়ে যান\n")

    while True:
        try:
            user_input = input("আপনি: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nবিদায়!")
            break

        if not user_input:
            continue
        low = user_input.lower()

        if low in {"exit", "quit", "bye", "বন্ধ"}:
            print("এজেন্ট: বিদায়! আমি শিডিউল অনুযায়ী কাজ চালিয়ে যাব।")
            break
        if any(k in low for k in ("report", "audit", "রিপোর্ট", "অডিট")):
            subprocess.run([sys.executable, "audit.py"])
        elif any(k in low for k in ("schedule", "সময়", "শিডিউল")):
            subprocess.run(
                [
                    "powershell",
                    "-Command",
                    "Get-ScheduledTask -TaskName 'YouTubeShorts*' | "
                    "Select-Object TaskName, State, "
                    "@{N='NextRunTime';E={(Get-ScheduledTaskInfo -TaskName $_.TaskName).NextRunTime}} | "
                    "Sort-Object NextRunTime",
                ]
            )
        elif low.startswith("topic:"):
            topic = user_input.split(":", 1)[1].strip()
            if topic:
                print(f"এজেন্ট: '{topic}' নিয়ে নতুন Short তৈরি ও আপলোড করছি...")
                subprocess.run([sys.executable, "main.py", "--topic", topic])
            else:
                print("এজেন্ট: topic: এর পরে একটি বিষয় লিখুন।")
        elif any(k in low for k in ("quiz", "কুইজ", "ধাঁধা", "game", "গেম")):
            print("এজেন্ট: নতুন বাংলা কুইজ/মিনি-গেম (৩-২-১ কাউন্টডাউন) Short তৈরি ও আপলোড করছি...")
            subprocess.run([sys.executable, "main.py", "--quiz"])
        elif any(k in low for k in ("post", "upload", "বানাও", "পোস্ট", "আপলোড")):
            print("এজেন্ট: লাইভ ট্রেন্ড অ্যানালাইজ করে নতুন Short তৈরি ও আপলোড করছি...")
            subprocess.run([sys.executable, "main.py"])
        elif any(k in low for k in ("update", "আপডেট")):
            maybe_auto_update(config.data_dir, force=True)
            print("এজেন্ট: আপডেট চেক সম্পন্ন!")
        else:
            print(f"এজেন্ট: {_ask_gemini_bangla(config, user_input)}")


if __name__ == "__main__":
    main()
