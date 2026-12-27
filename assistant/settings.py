import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo
from probe import env_file

ROOT = Path(__file__).resolve().parent

class Settings:
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.config = json.loads((self.root / "config.json").read_text(encoding="utf-8"))
        self.env = {}
        legacy = Path(self.config.get("legacy_env", ""))
        if legacy.is_file():
            self.env.update(env_file(legacy))
        home_env = Path.home() / "agent_os" / ".env"          # Andrew saved the eBay keys here (2026-11-08)
        if home_env.is_file():
            self.env.update({k: v for k, v in env_file(home_env).items() if (k.startswith("EBAY_") or k == "TELEGRAM_BOT_TOKEN") and v.strip()})  # new bot token lives here, off OneDrive (2026-12-12)
        local = self.root / ".env"
        if local.is_file():
            self.env.update(env_file(local))
        self.env.update({k: v for k, v in os.environ.items() if k in self.env or k.startswith(("EMAIL", "TELEGRAM", "OCR_", "ZEROGPT_"))})
        self.zone = ZoneInfo(self.config["timezone"])
        for folder in ("state", "output", "logs", "state/inbox"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    def __getitem__(self, key):
        return self.config[key]

    def accounts(self):
        return [{"address": self.env[f"EMAIL{n}_ADDRESS"], "password": self.env.get(f"EMAIL{n}_APP_PASSWORD", "").replace(" ", ""),
                 "host": self.env.get(f"EMAIL{n}_IMAP_HOST", "imap.gmail.com"), "label": self.env.get(f"EMAIL{n}_LABEL", f"Account {n}")}
                for n in (1, 2) if self.env.get(f"EMAIL{n}_ADDRESS")]
