"""
MentionReplyBot — replies to username mentions and comment replies.

Only responds when someone:
  1. Mentions your username (u/YourName) anywhere on Reddit
  2. Replies directly to one of your comments

This is fully compliant with Reddit's API rules.
"""

import logging
import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()

import requests
import google.generativeai as genai

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
REDDIT_CLIENT_ID = os.environ.get("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET = os.environ.get("REDDIT_CLIENT_SECRET", "")
REDDIT_USERNAME = os.environ.get("REDDIT_USERNAME", "")
REDDIT_PASSWORD = os.environ.get("REDDIT_PASSWORD", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

USER_AGENT = f"python:MentionReplyBot:v1.0 (by /u/{REDDIT_USERNAME})"
CHECK_INTERVAL = 60   # seconds between inbox checks
REPLY_DELAY = 30      # seconds between posting replies
DRY_RUN = True        # True = log only, False = actually post replies

SYSTEM_PROMPT = (
    "You are a helpful Reddit user. Someone mentioned you or replied to your "
    "comment. Write a friendly, relevant reply. Be concise (1-3 short paragraphs). "
    "Match the tone of the conversation. Do NOT mention that you are an AI or a bot."
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("mentionbot")

# ---------------------------------------------------------------------------
# Reddit auth
# ---------------------------------------------------------------------------
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API_BASE = "https://oauth.reddit.com"

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT
_token_expires = 0.0


def authenticate():
    """Get or refresh Reddit OAuth token."""
    global _token_expires
    if time.time() < _token_expires - 60:
        return

    resp = _session.post(
        TOKEN_URL,
        auth=(REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET),
        data={
            "grant_type": "password",
            "username": REDDIT_USERNAME,
            "password": REDDIT_PASSWORD,
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "access_token" not in data:
        raise RuntimeError(f"Auth failed: {data}")

    _session.headers["Authorization"] = f"bearer {data['access_token']}"
    _token_expires = time.time() + data.get("expires_in", 3600)
    log.info("Authenticated with Reddit")


# ---------------------------------------------------------------------------
# Inbox
# ---------------------------------------------------------------------------

def get_unread_messages():
    """Fetch unread inbox items (mentions + comment replies only)."""
    authenticate()
    resp = _session.get(
        f"{API_BASE}/message/unread",
        params={"limit": 25, "raw_json": 1},
        timeout=30,
    )
    resp.raise_for_status()
    items = resp.json().get("data", {}).get("children", [])

    relevant = []
    for item in items:
        kind = item["data"].get("type", "")
        # "username_mention" = someone tagged you
        # "comment_reply"   = someone replied to your comment
        if kind in ("username_mention", "comment_reply"):
            relevant.append(item["data"])
    return relevant


def mark_as_read(message_id):
    """Mark a message as read so we don't process it again."""
    authenticate()
    _session.post(
        f"{API_BASE}/api/read_message",
        data={"id": message_id},
        timeout=30,
    )


# ---------------------------------------------------------------------------
# Reply posting
# ---------------------------------------------------------------------------

def post_reply(parent_fullname, body):
    """Post a comment reply. Returns the new comment's fullname."""
    authenticate()
    resp = _session.post(
        f"{API_BASE}/api/comment",
        data={"thing_id": parent_fullname, "text": body, "api_type": "json"},
        timeout=30,
    )
    resp.raise_for_status()
    errors = resp.json().get("json", {}).get("errors", [])
    if errors:
        raise RuntimeError(f"Reddit API error: {errors}")

    things = resp.json().get("json", {}).get("data", {}).get("things", [])
    return things[0]["data"]["name"] if things else ""


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------

def generate_reply_text(context_body, post_title=""):
    """Generate a reply using Gemini."""
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel("gemini-2.0-flash")

    prompt = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Post/thread title: {post_title or '(unknown)'}\n"
        f"Their message:\n{context_body}\n\n"
        f"Write your reply:"
    )

    response = model.generate_content(
        prompt,
        generation_config=genai.types.GenerationConfig(
            max_output_tokens=512,
            temperature=0.7,
        ),
    )
    return response.text.strip() if response.text else ""


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def validate_config():
    missing = []
    for var in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET",
                "REDDIT_USERNAME", "REDDIT_PASSWORD", "GEMINI_API_KEY"):
        if not os.environ.get(var):
            missing.append(var)
    if missing:
        log.error("Missing env vars: %s — fill in your .env file", ", ".join(missing))
        return False
    return True


def run_cycle():
    messages = get_unread_messages()
    if not messages:
        log.info("No new mentions or replies")
        return

    log.info("Found %d new mention(s)/reply(ies)", len(messages))

    for msg in messages:
        author = msg.get("author", "[deleted]")
        body = msg.get("body", "")
        subject = msg.get("subject", "")
        name = msg.get("name", "")         # fullname for marking read
        link_title = msg.get("link_title", "")

        log.info("From u/%s | %s | %.80s", author, subject, body)

        # Generate AI reply
        reply_text = generate_reply_text(body, post_title=link_title)
        if not reply_text:
            log.warning("Empty reply generated — skipping")
            mark_as_read(name)
            continue

        if DRY_RUN:
            log.info("[DRY RUN] Would reply to %s:\n---\n%s\n---", name, reply_text)
        else:
            try:
                comment_id = post_reply(name, reply_text)
                log.info("Posted reply -> %s", comment_id)
            except Exception:
                log.exception("Failed to post reply to %s", name)
                continue

        mark_as_read(name)
        time.sleep(REPLY_DELAY)


def main():
    if not validate_config():
        sys.exit(1)

    mode = "DRY RUN" if DRY_RUN else "LIVE"
    log.info("MentionReplyBot started [mode=%s, check_interval=%ds]", mode, CHECK_INTERVAL)

    while True:
        try:
            run_cycle()
        except KeyboardInterrupt:
            log.info("Shutting down")
            break
        except Exception:
            log.exception("Error in cycle — retrying after sleep")

        try:
            time.sleep(CHECK_INTERVAL)
        except KeyboardInterrupt:
            log.info("Shutting down")
            break


if __name__ == "__main__":
    main()
