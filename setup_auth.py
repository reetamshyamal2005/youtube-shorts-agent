"""One-time YouTube OAuth setup helper.

Run this once on your Windows PC after placing `client_secrets.json` in this folder.
It opens a browser window to authorize your YouTube channel and saves `token.json`
(or `token_en.json` via `--token-file token_en.json`).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from agent.config import AgentConfig
from agent.youtube_uploader import _load_credentials


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", default="token.json", help="Target token filename (e.g. token.json or token_en.json)")
    parser.add_argument("--force", action="store_true", help="Remove existing token first to request fresh scopes in browser")
    args = parser.parse_args()

    config = AgentConfig()
    config.token_file = Path(args.token_file) if Path(args.token_file).is_absolute() else (config.root_dir / args.token_file)
    if args.force and config.token_file.exists():
        backup = config.token_file.with_suffix(".json.bak")
        config.token_file.replace(backup)
        print(f"Backed up old token to: {backup.name}")

    print("=== YouTube Channel OAuth Setup ===")
    print(f"Looking for: {config.client_secrets_file}")
    print(f"Saving token to: {config.token_file.name}")
    creds = _load_credentials(config, allow_interactive=True)
    if creds and creds.valid:
        print("\nSUCCESS! Your YouTube channel is now connected with ALL scopes.")
        print(f"Token saved to: {config.token_file}")
        secret_name = "YOUTUBE_TOKEN_JSON_EN" if "en" in config.token_file.name.lower() else "YOUTUBE_TOKEN_JSON"
        print("\nNext step (GitHub Actions):")
        print("1. Go to GitHub repo -> Settings -> Secrets and variables -> Actions")
        print(f"2. Update secret named: {secret_name}")
        print(f"3. Paste the ENTIRE contents of `{config.token_file.name}` into that secret.")
    else:
        print("Failed to obtain valid credentials.")


if __name__ == "__main__":
    main()
