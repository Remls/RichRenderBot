# Rich Render Bot

A Telegram bot that echoes your Markdown or HTML back as a native Telegram **Rich Message**: tables, headings, lists, task lists, collapsible sections, footnotes, and math.

## How it works

- **Private chat:** send any Rich Markdown or Rich HTML and the bot replies with the rendered Rich Message.
- **Groups:** add the bot, then use `/render <text>`, or reply to a message with a bare `/render`, `/md`, or `/html` to render that message. This works with privacy mode on, since commands and replies to the bot are always delivered.
- **Inline mode (optional):** type `@YourBot <markdown>` in any chat and pick the result to send it rendered.

The bot auto-detects Markdown vs HTML. If a render fails it retries with the other dialect, then falls back to a plain-text error message. When a user's client had already formatted the message (bold, links, and so on), the bot rebuilds equivalent inline tags from Telegram's entity offsets so the re-render keeps that formatting.

## Commands

| Command          | Effect                                              |
| ---------------- | --------------------------------------------------- |
| `/start`, `/help`| Usage info                                          |
| `/render <text>` | Render, auto-detecting Markdown vs HTML             |
| `/md <text>`     | Force Rich Markdown parsing                          |
| `/html <text>`   | Force Rich HTML parsing                              |

`/render`, `/md`, and `/html` also work as a bare reply to another message; the bot renders that message instead.

## Requirements

- Python 3.9+
- [`requests`](https://pypi.org/project/requests/)

```sh
pip install requests
```

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Put the token in a `.env` file next to the script:

   ```sh
   echo 'BOT_TOKEN=123456:ABC-DEF...' > .env
   ```

   A real `BOT_TOKEN` environment variable overrides the `.env` file.

3. Run it:

   ```sh
   python rich_render_bot.py
   ```

## License

[MIT](LICENSE)
