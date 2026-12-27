# Telegram Agent System

I text a Telegram bot, and the job runs on my home computer. Small jobs go to a local model (Qwen via Ollama). Bigger jobs go to Claude or Codex.

> Demo video: _coming soon_

## What I use it for

- **Morning brief and follow-ups:** a 7:00 brief and a 17:00 list of open tasks, built from my email, calendar and notes.
- **Voice notes:** transcribed locally with Whisper, then saved as notes or dated reminders.
- **Documents:** `/doc` turns notes into Markdown, Word and PDF.
- **Roblox Studio checks:** `/roblox` reads the connected Studio's console and writes a report; `/playtest` runs an 8-second smoke test.
- **Handing work to Claude:** a message tagged `@claude` wakes a Claude session, which answers back on Telegram.

## How it works

```
Me (Telegram / email)
        |
  assistant/telegram_bot.py   only accepts messages from my own user id
        |
        +--> plain commands (/brief, /task, /find ...)  -> Python, no AI
        +--> "@anderdingus ..."                         -> Qwen 3.5 4B (Ollama, local GPU);
        |                                                  hands big jobs on to Codex or Claude
        +--> "@anderdingus codex: ..."                  -> straight to Codex
        +--> "@claude ..."                              -> claude_bridge/inbox.py wakes a Claude session
        |
  answer comes back on Telegram

Dashboard: http://127.0.0.1:8765 (assistant/server.py + ui.html)
Shared memory: an Obsidian vault the agents read and write
```

1. I send a message, like `@claude check flight prices` or `/brief`.
2. The bot checks the message is from me, then routes it by command or @mention.
3. Plain commands run in Python with no model. `@anderdingus` goes to the local Qwen model, which hands big jobs to Codex or Claude. `@claude` goes straight to a Claude session.
4. The answer comes back to me on Telegram.

## Decisions I made

- **Python first, models second.** Search, checklists, reminders and calendar export never call a model. They're instant, free and predictable.
- **The local model only gets small jobs.** _[Andrew: what happened when Qwen got bigger ones]_
- **Only my account can command it.** Messages from any other Telegram user or email sender are ignored, and email commands need an explicit `/approve`.
- **The bridge always re-arms.** `inbox.py` exits when a message arrives so the Claude session wakes up. It must be restarted after every reply, or the bridge goes silent.
- _[Andrew: why all the models share one Obsidian vault]_

## What broke

_[Andrew: the vacation story: what failed, why, and what you changed]_

Another failure: two programs polled the same Telegram bot at once. Telegram only allows one poller, so messages went to whichever grabbed them first (HTTP 409). The fix was one poller per bot and a reset token.

## What it can't do yet

- It runs only while my PC is on and online.
- Scanned PDFs need OCR. The text extractor won't pretend an empty page is complete.
- Personal Gmail needs either a Google OAuth app or a Codex sync running every 30 minutes.

## Tests

```
cd assistant
python -m unittest discover -s tests
```

60 tests cover routing, mail rules, calendar export, the Qwen relay and the Claude watch.

## Run it yourself

1. Install Python 3.11+ and [Ollama](https://ollama.com), then run `ollama pull qwen3.5:4b`.
2. Run `pip install -r assistant/requirements.txt`.
3. Copy `.env.example` to `.env` and fill in your own bot token and Telegram user id.
4. Edit `assistant/config.json` with your paths and timezone.
5. Run `assistant/Start Assistant.bat`, then open http://127.0.0.1:8765.

## Who wrote what

I designed the system, chose what each model handles, and wrote the agent instructions. AI coding assistants wrote most of the Python from my direction, and I tested and reviewed it.
