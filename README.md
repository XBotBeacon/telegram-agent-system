# Telegram Agent System

I text a Telegram bot, and the job runs on my home computer. Small jobs go to a local model (Qwen via Ollama). Bigger jobs go to Claude or Codex.


## What I use it for

- **Morning brief and follow-ups:** a 7:00 brief and a 17:00 list of open tasks, built from my email, calendar and notes.
- **Voice notes:** transcribed locally with Whisper, then saved as notes or dated reminders.
- **Documents:** `/doc` turns notes into Markdown, Word and PDF.
- **Roblox Studio checks:** `/roblox` reads the connected Studio's console and writes a report; `/playtest` runs an 8-second smoke test.
- **Scholarship tracker:** `/scholarship` reads my tracker spreadsheet and lists open scholarships by deadline; they also show up in the morning brief.
- **Car parts:** every 4 hours it searches used listings (the eBay API and a parts-forum feed) for the upgrade parts I want and texts new finds as picture cards. `/parts` shows the watch list and recent finds.
- **Flight prices:** a scheduled Claude job checks fares twice a day and writes a short summary. (Qwen used to do this; see below for why it doesn't any more.)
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
- **The local model only gets small jobs.** Qwen runs free on my own GPU, so I first gave it everything. It broke down on multi-source research. Asked to track flight prices, it cited odd sources and produced plausible-looking airline fares backed by reasoning I couldn't verify. Speed wasn't the bottleneck; the small context window was, and long tasks overflowed it every time. Now Qwen only runs scripts, macros and simple lookups, and anything that needs real reasoning goes to Claude or Codex. Claude handles flight tracking now.
- **Only my account can command it.** Messages from any other Telegram user are ignored. Emails with the subject `[assistant]` only stage a document request, which runs after I reply `/approve <id>` on Telegram. The Claude bridge's direct email intake is switched off (`DIRECT_EMAIL_ENABLED = False` in `claude_bridge/inbox.py`): it trusted the From header, which can be forged, so I disabled it until it checks DKIM/SPF. Emails I send myself tagged `@claude` or `@anderdingus` do run without `/approve`: they come in only through my own Gmail account, which the assistant reads through Google's API, and only messages sent from that account to itself are accepted.
- **The bridge always re-arms.** `inbox.py` exits when a message arrives so the Claude session wakes up. It must be restarted after every reply, or the bridge goes silent.
- **All the models share one Obsidian vault.** The vault and the agent instructions live outside this repo (`config.json` only points at it), but it's central to how I run the system. It serves two purposes:
  - **An audit trail:** every agent logs what it did, when, and that it was the one who did it. When something breaks, I can trace it.
  - **Shared context:** each project has a short goal file, and each product its own README with cost limits, manufacturing constraints and past design decisions. Any agent can read the whole picture, including what others already tried and got wrong, before it starts.

## What broke

**Quality drift while I was away.** I left the agents building 3D product models for my business during a vacation. When I got back, almost none met the standard I had written down. The longer they ran unsupervised, the lower their bar went: each round, mediocre work got graded as acceptable and became the new baseline.

My rules were the problem. They were too loose and too easy to read generously. I rebuilt how the agents grade work:
- a fixed reference: my two best pieces are shown next to every new one;
- a separate reviewer that didn't build the piece;
- an explicit checklist for what counts as good, so the standard can't drift.

**Lost messages.** Two programs polled the same Telegram bot at once. Telegram only allows one poller, so messages went to whichever grabbed them first (HTTP 409). The fix was one poller per bot and a reset token.

**One bad message blocked Qwen.** A request that kept failing went straight back to the front of Qwen's queue, and a crash partway through left a claim that was never released, so everything behind it waited forever. Now a failed request goes to the back of the line, a claim left by a crash is recovered after 10 minutes, and after 3 failed tries the request is dropped with a Telegram notice. Only Qwen requests are retried, because Qwen only writes a reply; Codex and Claude claims are never replayed. Tests cover all of this.

## What it can't do yet

- It runs only while my PC is on and online.
- Scanned PDFs need OCR. The text extractor won't pretend an empty page is complete.
- Personal Gmail needs either a Google OAuth app or a Codex sync running every 30 minutes.

## Tests

```
cd assistant
python -m unittest discover -s tests
```

64 tests cover routing, mail rules, calendar export, the Qwen relay and its queue recovery, and the Claude watch.

## Run it yourself

1. Install Python 3.11+ and [Ollama](https://ollama.com), then run `ollama pull qwen3.5:4b`.
2. In `assistant/`, create a virtual environment and install the requirements: `python -m venv .venv`, then `.venv\Scripts\pip install -r requirements.txt`. `Start Assistant.ps1` expects `assistant\.venv`.
3. Copy `.env.example` to `.env` and fill in your own bot token and Telegram user id.
4. Edit `assistant/config.json` with your paths and timezone.
5. Run `assistant/Start Assistant.bat`, then open http://127.0.0.1:8765.
6. Optional Claude bridge: set the paths at the top of `claude_bridge/common.py` and `claude_bridge/inbox.py` (`ENV_PATH`, `ASSISTANT`) to your own folders.

## Who wrote what

I designed the system, chose what each model handles, and wrote the agent instructions. AI coding assistants wrote most of the Python from my direction, and I tested and reviewed it.
