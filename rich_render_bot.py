#!/usr/bin/env python3
"""
RichRender Bot — echo formatted text as native Telegram Rich Messages.

Requires: Telegram Bot API 10.1+ (Rich Messages, June 2026).
Dependencies: requests  (pip install requests)

Usage:
    echo 'BOT_TOKEN=123456:ABC-DEF...' > .env
    python3 richrender_bot.py

    (A real BOT_TOKEN environment variable overrides the .env file.)

How it works
------------
* Private chat: send any Rich Markdown or Rich HTML content —
  the bot replies with the rendered Rich Message.
* Groups: add the bot, then use  /render <your markdown/html>  or reply to a
  message with a bare  /render, /md, or /html  — the bot posts the rendered
  version in the group. (Works with privacy mode ON, since commands and
  replies to the bot are always delivered.)
* Inline mode (optional): enable via @BotFather (/setinline). Type
  @YourBot <markdown>  in any chat and pick the result to send it rendered.

Commands:
    /start, /help  — usage info
    /html <text>   — force Rich HTML parsing
    /md <text>     — force Rich Markdown parsing
    /render <text> — render (auto-detect); all three work as bare replies
"""

from __future__ import annotations

import html
import logging
import os
import re
import sys
import time

import requests


def load_env(path: str = ".env") -> None:
    """Minimal .env loader (no python-dotenv dependency).

    Supports KEY=VALUE lines, ignores blanks/comments, strips quotes.
    Real environment variables take precedence over the file.
    """
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    if not os.path.isfile(env_path):
        return
    with open(env_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("'\"")
            os.environ.setdefault(key, value)


load_env()

TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    sys.exit("BOT_TOKEN not set — put it in a .env file next to this script (see .env.example).")

API = f"https://api.telegram.org/bot{TOKEN}"
MAX_RICH_LEN = 32_768  # Bot API 10.1 rich message limit (UTF-8)
INLINE_QUERY_LIMIT = 256  # Telegram truncates InlineQuery.query at 256 chars

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("richrender")

session = requests.Session()

HELP_TEXT = (
    "Send me *Rich Markdown* or *Rich HTML* and I'll send it back rendered "
    "as a native Rich Message — tables, headings, lists, task lists, "
    "collapsible sections, footnotes, math (`$x^2$` inline, `$$E = mc^2$$` "
    "block), and more.\n\n"
    "Commands:\n"
    "/render `<text>` — render, auto-detecting Markdown vs HTML\n"
    "/md `<text>` — force Markdown parsing\n"
    "/html `<text>` — force HTML parsing\n"
    "Any of these also work as a bare reply to another message — I'll render "
    "that message instead.\n\n"
    "Example:\n"
    "`| Name | Score |`\n"
    "`| --- | --- |`\n"
    "`| Alice | 9 |`"
)

HTML_TAG_RE = re.compile(
    r"</?(table|tr|td|th|thead|tbody|h[1-6]|p|ul|ol|li|details|summary|blockquote|pre|code|b|i|u|s|em|strong|br|hr|caption|math|sub|sup|mark|ins|del|img|a|footnote)\b",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- #
# Telegram API helpers
# --------------------------------------------------------------------------- #
def call(method: str, payload: dict) -> dict:
    """Call a Bot API method, return the parsed JSON response."""
    resp = session.post(f"{API}/{method}", json=payload, timeout=60)
    data = resp.json()
    if not data.get("ok"):
        log.warning("%s failed: %s", method, data.get("description"))
    return data


def send_plain(chat_id: int, text: str, reply_to: int | None = None) -> None:
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}
    if reply_to:
        payload["reply_parameters"] = {
            "message_id": reply_to,
            "allow_sending_without_reply": True,
        }
    call("sendMessage", payload)


def send_rich(chat_id: int, content: str, mode: str, reply_to: int | None = None) -> bool:
    """Send `content` as a Rich Message. mode is 'markdown' or 'html'."""
    rich_message = {mode: content}
    payload = {"chat_id": chat_id, "rich_message": rich_message}
    if reply_to:
        payload["reply_parameters"] = {
            "message_id": reply_to,
            "allow_sending_without_reply": True,
        }
    data = call("sendRichMessage", payload)
    return bool(data.get("ok"))


# --------------------------------------------------------------------------- #
# Content handling
# --------------------------------------------------------------------------- #
def detect_mode(text: str) -> str:
    """Guess whether the input is Rich HTML or Rich Markdown."""
    return "html" if HTML_TAG_RE.search(text) else "markdown"


def render(chat_id: int, text: str, mode: str | None, reply_to: int | None) -> None:
    text = text.strip()
    if not text:
        send_plain(chat_id, "Nothing to render — send some Markdown or HTML.", reply_to)
        return
    if len(text.encode("utf-8")) > MAX_RICH_LEN:
        send_plain(chat_id, f"Too long: rich messages max out at {MAX_RICH_LEN} bytes.", reply_to)
        return

    mode = mode or detect_mode(text)
    if send_rich(chat_id, text, mode, reply_to):
        return

    # Fallback: retry with the other mode (e.g. malformed HTML), then give up gracefully.
    other = "html" if mode == "markdown" else "markdown"
    if send_rich(chat_id, text, other, reply_to):
        return
    send_plain(
        chat_id,
        "Couldn't render that as a Rich Message — check the syntax "
        "(e.g. HTML tags must be closed; GFM tables need a `| --- |` row).",
        reply_to,
    )


def strip_command(text: str) -> tuple[str | None, str]:
    """Return (command, remainder). command is None if text isn't a command."""
    m = re.match(r"^/(\w+)(?:@\w+)?\s*", text)
    if not m:
        return None, text
    return m.group(1).lower(), text[m.end():]


ENTITY_TAGS = {
    "bold": "b",
    "italic": "i",
    "underline": "u",
    "strikethrough": "s",
    "spoiler": "tg-spoiler",
    "code": "code",
    "pre": "pre",
    "blockquote": "blockquote",
    "expandable_blockquote": "blockquote",
}


def restore_markup(text: str, entities: list[dict] | None) -> str:
    """Re-insert inline tags for formatting Telegram already parsed.

    When a user's message was formatted by their Telegram client, the Bot API
    strips the markers and delivers `entities` (UTF-16 offsets) instead. This
    rebuilds equivalent HTML tags so a re-render keeps that formatting, while
    unparsed markup (tables, math, ...) still sits verbatim in the text.
    """
    if not entities:
        return text
    u16 = text.encode("utf-16-le")
    n_units = len(u16) // 2

    opens: dict[int, list] = {}
    closes: dict[int, list] = {}
    for ent in entities:
        etype, off, length = ent.get("type"), ent.get("offset", 0), ent.get("length", 0)
        if etype == "text_link" and ent.get("url"):
            open_tag, close_tag = f'<a href="{ent["url"]}">', "</a>"
        elif etype in ENTITY_TAGS:
            tag = ENTITY_TAGS[etype]
            open_tag, close_tag = f"<{tag}>", f"</{tag}>"
        else:
            continue  # mentions, hashtags, etc. read fine as plain text
        opens.setdefault(off, []).append((length, open_tag))
        closes.setdefault(off + length, []).append((length, close_tag))

    boundaries = sorted(set(opens) | set(closes) | {0, n_units})
    out, prev = [], 0
    for pos in boundaries:
        if pos > prev:
            out.append(u16[2 * prev : 2 * pos].decode("utf-16-le"))
        # innermost (shortest) entities close first, outermost open first
        for _, tag in sorted(closes.get(pos, [])):
            out.append(tag)
        for _, tag in sorted(opens.get(pos, []), reverse=True):
            out.append(tag)
        prev = pos
    if prev < n_units:
        out.append(u16[2 * prev :].decode("utf-16-le"))
    return "".join(out)


# --------------------------------------------------------------------------- #
# Update handlers
# --------------------------------------------------------------------------- #
def handle_message(msg: dict) -> None:
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    chat_type = chat.get("type")
    text = msg.get("text")
    if not chat_id or not text:
        return

    reply_to = msg["message_id"]
    cmd, rest = strip_command(text)

    if cmd in ("start", "help"):
        send_plain(chat_id, HELP_TEXT)
        return

    # /render guesses the dialect; /md and /html force one.
    modes = {"render": None, "md": "markdown", "markdown": "markdown", "html": "html"}
    if cmd in modes:
        source = rest
        mode = modes[cmd]
        # Bare command as a reply: render the replied-to message instead.
        reply_src = msg.get("reply_to_message", {})
        if not source.strip() and reply_src.get("text"):
            source = restore_markup(reply_src["text"], reply_src.get("entities"))
            reply_to = reply_src["message_id"]
            # If we injected HTML tags for pre-formatted parts, Markdown mode is
            # the safest umbrella: Rich Markdown parses pipe tables AND inline
            # HTML tags, whereas HTML mode would ignore pipe tables.
            if mode is None and reply_src.get("entities"):
                mode = "markdown"
        render(chat_id, source, mode, reply_to)
        return

    if cmd is not None:
        return  # unknown command — ignore (important in groups)

    # Plain text: only auto-echo in private chats to avoid group spam.
    if chat_type == "private":
        source = restore_markup(text, msg.get("entities"))
        mode = "markdown" if msg.get("entities") else None
        render(chat_id, source, mode, reply_to)


def handle_inline_query(iq: dict) -> None:
    """Inline mode: @bot <markdown> -> tap the result to send it rendered."""
    raw = iq.get("query") or ""
    query = raw.strip()
    # Telegram caps InlineQuery.query at 256 chars and truncates silently, so a
    # long input arrives here already cut off. Flag it so the render doesn't just
    # look mysteriously broken; the bot can't recover the lost tail.
    truncated = len(raw) >= INLINE_QUERY_LIMIT
    results = []
    if query:
        mode = detect_mode(query)
        title = "Send as Rich Message"
        description = query[:80]
        if truncated:
            title = "⚠️ Truncated — send as Rich Message"
            description = "Input hit Telegram's 256-char inline limit. Use /render for long content."
        results.append(
            {
                "type": "article",
                "id": "render-1",
                "title": title,
                "description": description,
                # InputRichMessageContent (Bot API 10.1) as InputMessageContent
                "input_message_content": {"rich_message": {mode: query}},
            }
        )
        # Plain-text fallback result in case the client can't send rich content.
        results.append(
            {
                "type": "article",
                "id": "plain-1",
                "title": "Send as plain text",
                "description": "Unformatted fallback",
                "input_message_content": {"message_text": html.escape(query)[:4096]},
            }
        )
    call(
        "answerInlineQuery",
        {"inline_query_id": iq["id"], "results": results, "cache_time": 0},
    )


# --------------------------------------------------------------------------- #
# Main loop (long polling)
# --------------------------------------------------------------------------- #
def main() -> None:
    me = call("getMe", {}).get("result", {})
    log.info("Running as @%s", me.get("username"))

    offset = 0
    allowed = ["message", "inline_query"]
    while True:
        try:
            data = call(
                "getUpdates",
                {"offset": offset, "timeout": 50, "allowed_updates": allowed},
            )
        except requests.RequestException as exc:
            log.warning("Network error: %s — retrying in 5 s", exc)
            time.sleep(5)
            continue

        for update in data.get("result", []):
            offset = update["update_id"] + 1
            try:
                if "message" in update:
                    handle_message(update["message"])
                elif "inline_query" in update:
                    handle_inline_query(update["inline_query"])
            except Exception:
                log.exception("Failed to handle update %s", update.get("update_id"))


if __name__ == "__main__":
    main()
