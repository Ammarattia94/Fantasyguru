"""One-time GitHub setup for Fantasy Guru: saves your Instagram token as repo secrets, turns on Pages and starts a test run.

Run:  python scripts\\setup_github.py   (needs: pip install -r requirements-dev.txt)

Your token is pasted into this window only. It is encrypted with the repo's
public key and sent straight to GitHub; nothing is written to disk.
"""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path
import sys

import httpx
from nacl import encoding, public

OWNER, REPO = "Ammarattia94", "fantasyguru"
API = f"https://api.github.com/repos/{OWNER}/{REPO}"

ENV = Path(__file__).resolve().parents[1] / ".env"  # optional, never committed: NAME=value lines, used instead of typing
PRESET = dict(line.strip().split("=", 1) for line in ENV.read_text(encoding="utf-8").splitlines() if "=" in line) if ENV.exists() else {}


def ask(label: str, optional: bool = False, name: str = "") -> str:
    if PRESET.get(name):
        print(f"  {label}: (from .env)")
        return PRESET[name].strip()
    while True:
        value = input(f"  {label}: ").strip()  # visible on purpose: pasting into a hidden prompt fails in PowerShell
        if value or optional:
            return value
        print("    (empty, try again)")


def instagram_user(token: str) -> tuple[str, str]:
    """The Instagram account a token posts to: (account ID, username). Works for both token types."""
    if token.startswith("IG"):  # Instagram Login token
        r = httpx.get("https://graph.instagram.com/me", params={"fields": "user_id,username", "access_token": token})
        if r.status_code != 200:
            sys.exit(f"Instagram rejected that token: {r.text[:200]}")
        return str(r.json()["user_id"]), r.json().get("username", "")
    # Facebook Login token (starts with EAA): the account hangs off a Facebook Page
    fb = "https://graph.facebook.com/v21.0"
    r = httpx.get(f"{fb}/me/accounts", params={"fields": "instagram_business_account{id,username}", "access_token": token})
    if r.status_code != 200:
        sys.exit(f"Facebook rejected that token: {r.text[:200]}")
    found = [p["instagram_business_account"] for p in r.json().get("data", []) if p.get("instagram_business_account")]
    if len(found) == 1:
        return str(found[0]["id"]), found[0].get("username", "")
    print("    This token cannot list your Pages, so type the Instagram account ID (a long number starting with 1784).")
    ig_id = ask("Instagram account ID", name="IG_USER_ID")
    r = httpx.get(f"{fb}/{ig_id}", params={"fields": "username", "access_token": token})
    if r.status_code != 200:
        sys.exit(f"That ID does not work with this token: {r.text[:200]}")
    return ig_id, r.json().get("username", "")


def github_token() -> str:
    """Reuse the GitHub login that git already has on this PC."""
    query = f"protocol=https\nhost=github.com\nusername={OWNER}\n\n"
    out = subprocess.run(["git", "credential", "fill"], input=query, capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    sys.exit("Could not find a GitHub login on this PC.")


def main() -> None:
    gh = httpx.Client(
        headers={"Authorization": f"Bearer {github_token()}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
        timeout=30,
    )

    key = gh.get(f"{API}/actions/secrets/public-key")
    key.raise_for_status()
    box = public.SealedBox(public.PublicKey(key.json()["key"].encode(), encoding.Base64Encoder()))

    print("\nPaste the token of the Fantasy Guru Instagram account and press Enter (right-click pastes in PowerShell).\n")
    ig_token = ask("Instagram token (starts with IGAA or EAA)", name="IG_ACCESS_TOKEN")
    ig_id, username = instagram_user(ig_token)
    print(f"    Instagram OK: @{username}")

    values = {"IG_ACCESS_TOKEN": ig_token, "IG_USER_ID": ig_id}
    print("\n  Telegram alerts (optional: press Enter to skip). You can reuse the bot you already have.")
    tg_token = ask("Telegram bot token (from @BotFather)", optional=True, name="TELEGRAM_BOT_TOKEN")
    if tg_token:
        r = httpx.get(f"https://api.telegram.org/bot{tg_token}/getMe")
        if r.status_code != 200:
            sys.exit("Telegram rejected that bot token.")
        print(f"    Telegram OK: @{r.json()['result'].get('username')}")
        values |= {"TELEGRAM_BOT_TOKEN": tg_token, "TELEGRAM_CHAT_ID": ask("Telegram chat ID (a number)", name="TELEGRAM_CHAT_ID")}
    for name, value in values.items():
        enc = base64.b64encode(box.encrypt(value.encode())).decode()
        r = gh.put(f"{API}/actions/secrets/{name}", json={"encrypted_value": enc, "key_id": key.json()["key_id"]})
        r.raise_for_status()
        print(f"    saved {name}")
    if ENV.exists():
        ENV.unlink()
        print("    deleted .env (the tokens now live only in GitHub)")

    r = gh.post(f"{API}/pages", json={"build_type": "workflow"})
    if r.status_code in (201, 409):  # 409 = already on
        print("\nGitHub Pages: on")
    else:
        print(f"\nGitHub Pages: could not turn on automatically ({r.status_code}). "
              "Do it in Settings > Pages > Source: GitHub Actions.")

    r = gh.post(f"{API}/actions/workflows/post.yml/dispatches",
                json={"ref": "main", "inputs": {"kind": "buy_sell", "dry_run": "true"}})
    if r.status_code == 204:
        print("Test run started (dry run, nothing is posted).")
    else:
        print(f"Could not start the test run ({r.status_code}).")
    print(f"\nWatch it here: https://github.com/{OWNER}/{REPO}/actions\n")


if __name__ == "__main__":
    main()
