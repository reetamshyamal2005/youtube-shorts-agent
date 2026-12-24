"""One-time YouTube OAuth setup helper.

Run this once on your Windows PC after placing `client_secrets.json` in this folder.
It opens a browser window to authorize your YouTube channel and saves `token.json`.
"""

from __future__ import annotations

from agent.config import AgentConfig
from agent.youtube_uploader import _load_credentials


def main() -> None:
    config = AgentConfig()
    print("=== YouTube Channel OAuth Setup ===")
    print(f"Looking for: {config.client_secrets_file}")
    creds = _load_credentials(config, allow_interactive=True)
    if creds and creds.valid:
        print("\nSUCCESS! Your YouTube channel is now connected.")
        print(f"Token saved to: {config.token_file}")
        print("\nIf you want to run on GitHub Actions (free cloud automation even when PC is off):")
        print("1. Go to your GitHub repo -> Settings -> Secrets and variables -> Actions")
        print("2. Create a new secret named: YOUTUBE_TOKEN_JSON")
        print("3. Paste the ENTIRE contents of `token.json` into that secret.")
    else:
        print("Failed to obtain valid credentials.")


if __name__ == "__main__":
    main()
