# MentionReplyBot

A simple Reddit bot that automatically replies when:
- Someone **mentions your username** (u/YourUsername) in a comment
- Someone **replies to your comment**

Uses Google Gemini to generate context-aware responses.

## Setup

1. Clone this repo
2. Create a virtual environment and install dependencies:
   ```
   python -m venv venv
   .\venv\Scripts\Activate.ps1   # Windows
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in your credentials
4. Run the bot:
   ```
   python bot.py
   ```

## How it works

- Checks your Reddit inbox every 60 seconds for new username mentions and comment replies
- Uses Gemini to generate a relevant, helpful response
- Only replies to unread messages, marks them as read after responding
- Built-in rate limiting (30s between replies)
- `DRY_RUN = True` by default — logs replies without posting. Set to `False` when ready.

## License

MIT
