# Moving the bot to PebbleHost: checklist

Work through it top to bottom. Each `[ ]` is one step.

---

## 1. Before you buy

- [ ] Optionally, open a ticket at https://billing.pebblehost.com/submitticket.php and ask:
  - "Does it install `requirements.txt` automatically on startup?"
  - "Does the bot restart automatically if it crashes?"
- [ ] Order the **Python Discord Bot** plan ($3/mo, 1 GB) at https://pebblehost.com/python-discord-bot-hosting
  - Pick **North America** or **Europe**, whichever is closer to most of your users.
  - Pay **monthly** at first. Some reviews say cancelling takes a while.

## 2. Set up the server in the panel

- [ ] Log in to the PebbleHost game/bot panel and open your new bot server.
- [ ] Go to the **Startup** tab (it may be called *Startup Parameters* or *Configuration*):
  - [ ] **Python version: 3.12** if it's offered (it's what the bot was built and tested on). **3.13** works too. Anything from 3.10 up is OK; don't pick 3.7–3.9, because one of the bot's libraries (python-dotenv) needs 3.10+.
  - [ ] **Startup / main file: `bot.py`**
  - [ ] If there's a field for a requirements file or "Python packages", set it to `requirements.txt`. If it wants package names instead, enter `discord.py python-dotenv`.
- [ ] Find your **FTP login** (usually on the *Settings* or *FTP Details* page). You'll need the host, port, username and password.
  - [ ] Install an FTP program if you don't have one, e.g. **FileZilla** (free).

## 3. Stop the bot on your PC

**Important:** if the bot runs in two places at once with the same token, every `tapgg` gets two replies, and the two copies end up with different databases.

- [ ] Press **Ctrl+C** in the terminal where the bot is running, or the red Stop button in IntelliJ.
- [ ] Check it's really stopped. It should show as offline in Discord's member list.
- [ ] Look inside `data/`. If you see `tapgg.sqlite3-wal` or `tapgg.sqlite3-shm` next to `tapgg.sqlite3`, upload those too in the next step. They hold the most recent changes.

## 4. Upload the files (FTP)

Upload into the server's main (root) folder, keeping the same folder structure:

- [ ] `bot.py`
- [ ] `config.py`
- [ ] `core.py`
- [ ] `gacha.py`
- [ ] `storage.py`
- [ ] `ui.py`
- [ ] `cards.json`
- [ ] `requirements.txt`
- [ ] `.env` (your bot token is in here; FileZilla shows hidden files like this one)
- [ ] the whole **`assets/`** folder, about 37 MB with 52 images in `assets/images/`
- [ ] the whole **`data/`** folder: `tapgg.sqlite3`, plus `-wal`/`-shm` if they exist. This holds everyone's cards, pity, cooldowns and trades.

**Do NOT upload:**

- [ ] ~~`.venv/`~~: built for your PC and won't work on their server
- [ ] ~~`__pycache__/`~~, ~~`.idea/`~~, ~~`.git/`~~: not needed

When you're done, the server's file list should look like this:

```
/
├── assets/images/   (52 image files)
├── data/tapgg.sqlite3
├── .env
├── bot.py  config.py  core.py  gacha.py  storage.py  ui.py
├── cards.json
└── requirements.txt
```

## 5. Check `.env` on the server

- [ ] Open `.env` in the panel's file manager (or re-upload it) and check it contains:
  ```
  DISCORD_TOKEN=<your token>
  COOLDOWN_BYPASS_IDS=
  ```
- [ ] Remove your own user ID from `COOLDOWN_BYPASS_IDS` if you added it while testing, unless you want to keep skipping cooldowns.
- [ ] **Never share `.env` or paste your token anywhere.** If it ever leaks, reset the token in the Discord Developer Portal (Bot → Reset Token) and update `.env`.

## 6. First start

- [ ] Press **Start** in the panel and watch the **Console**.
- [ ] You should see a line like:
  ```
  tapgg: Logged in as GachaTap#4497 (...); 52 cards loaded
  ```
- [ ] If you get an error instead, see **Troubleshooting** below.

## 7. Test in Discord

- [ ] `taphelp`: the bot replies.
- [ ] `tapcol`: your existing collection is there. This confirms the database came across.
- [ ] `tapgg`, then press **Claim**.
- [ ] `taptenpull`: browse the dropdown and claim one card.
- [ ] `taptrade <card ID> @friend`, and have them press Accept.
- [ ] Buttons on **old** messages, posted while the bot ran on your PC, should still work.

## 8. Ongoing care

- [ ] **Your own backup:** every week or two, download `data/tapgg.sqlite3` over FTP. PebbleHost keeps 7-day backups, but a copy of your own is the real safety net.
  - For a fully consistent copy, press **Stop** first, download, then **Start**.
- [ ] **Updating the bot later:** Stop → upload the changed files over FTP → Start.
  - Leave the server's `data/` folder alone, or you'll overwrite everyone's progress with an old copy.
- [ ] **Adding new cards:** upload the image to `assets/images/`, upload the updated `cards.json`, then restart.

## 9. If you ever want to leave PebbleHost

- [ ] Press **Stop** in the panel.
- [ ] Download `data/tapgg.sqlite3` (plus `-wal`/`-shm` if present) and `.env`.
- [ ] Put them in the same places on the new host, next to the code, and start it there.
- [ ] Cancel the PebbleHost plan only **after** the new host is working.

---

## Troubleshooting

| Console shows | Fix |
|---|---|
| `ModuleNotFoundError: No module named 'discord'` (or `'dotenv'`) | Packages didn't install. Check the requirements setting in Startup, or ask support how to install from `requirements.txt`. |
| `SyntaxError` / errors about `\|` in type hints | Python version is below 3.10. Set it to **3.12** (or 3.13) in Startup. |
| `No module named 'audioop'` (on 3.13) | Shouldn't happen, because discord.py installs a replacement automatically on 3.13. If it does, add `audioop-lts` to `requirements.txt`, or switch to 3.12. |
| `Set DISCORD_TOKEN in .env` | `.env` is missing, empty or in the wrong folder. It must sit next to `bot.py`. |
| `PrivilegedIntentsRequired` | In the Discord Developer Portal → Bot, turn on **Message Content Intent**. |
| `FileNotFoundError: Card '...' image missing` | Part of `assets/images/` didn't upload. Re-upload that folder. |
| Bot online but ignores `tapgg` | Message Content Intent is off, or the bot can't see/post in that channel (needs View Channel, Send Messages, Embed Links, Attach Files, Read Message History). |
| Every command answered twice | The bot is still running on your PC too. Stop one of them. |
| Collection is empty after moving | `data/tapgg.sqlite3` wasn't uploaded, or went into the wrong folder. It must be at `data/tapgg.sqlite3` next to `bot.py`. Stop, re-upload, Start. |
