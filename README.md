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
- **The local model only gets small jobs.** Qwen is a persistent, capable little model, but its limits show quickly. When I asked it to track flight prices, it pulled from strange sources. It quoted believable prices from real airlines, but the reasoning in between was junk and looked made up. Speed wasn't the problem, since my PC handles it fine. The small context window was: at this parameter count it always ran out. So I changed what it gets. It's great as a simple agent that runs macros, scripts and basic searches. Anything past fetching and calling tools now goes to Claude or Codex.
- **Only my account can command it.** Messages from any other Telegram user or email sender are ignored, and email commands need an explicit `/approve`.
- **The bridge always re-arms.** `inbox.py` exits when a message arrives so the Claude session wakes up. It must be restarted after every reply, or the bridge goes silent.
- **All the models share one Obsidian vault.** It works like a task log, labelled by who did what, like git with names on it. If anything breaks, I can see what was done, how, when and by which model. Each project also gets one shared goal in a short, readable `.md`. For my keepsake business, every product has a README with its cost and manufacturing constraints, design choices and how it was executed. Any model or chat, whatever it has in context, can read the whole picture and what other models already tried before it starts. It can learn from their mistakes instead of repeating them.

## What broke

While I was away on vacation, I left the agents building 3D product models for my business. When I got back, most of them were rubbish. None met the quality standards I had written for them to follow. Worse, the longer I was away, the more the agents accepted lower-quality work and labelled bad work as on par.

The cause was my own rules: they were too loose and too vague to stand in for my judgement. I rewrote how the agents judge work:
- a fixed quality baseline, with my two best pieces shown next to every new one;
- a separate reviewer that didn't build the piece;
- a step-by-step procedure for telling good work from bad.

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
