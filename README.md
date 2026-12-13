# Tap Dance City Gacha Bot

Type `tapgg` to pull a random Tap Dance City card. Each user can pull once every 5 minutes.

| Command | What it does |
|---|---|
| `tapgg` | Pull a card, then press **Claim** to keep it |
| `taptenpull` | Pull 10 at once, once an hour (separate from `tapgg`). Browse them with the dropdown. You pick first, then everyone else can claim **one each** until all 10 expire at 5 min. |
| `tapcollection [@user]` / `tapcol` | Open the collection viewer: a big image plus a dropdown of the cards you own |
| `taptrade <card ID> @user` | Give one of your cards away. They press Accept or Decline. |
| `tapreminder on` / `off` | Get pinged when your 10-pull is ready again. The ping goes to the channel where you last 10-pulled. |
| `tapbanner` | Show today's banners (2 SSR, 1 UR) with their art and Join buttons. |
| `tapbanner <name>` / `tapbanner cancel` | Join a banner by slot (`ssr1`, `ssr2`, `ur`), card name, initials (`sd` = Samurai Duel) or any unique part of the name. `cancel` leaves. |
| `tapleaderboard` / `tapleader` / `taplb` `[ssr \| ur \| cards \| carats]` | Server leaderboards: completion, SSR copies, UR copies, total cards, Carats (tab buttons switch). |
| `taprecycle` / `taprec` / `tapr` `<card ID>` | Destroy one of your copies for Carats (asks for confirmation). |
| `taprecycledupe` / `taprecdupe` / `taprd` | Recycle every duplicate at once, keeping your best copy of each card. Toggles protect nicknamed copies, finishes and whole tiers (all off by default). |
| `tapshop` / `taps` | The Carat shop plus today's daily shop. Purchases are private. |
| `tapdaily` / `tapd` | Free daily Carats; a streak pays more. |
| `taprates` | Show rates, pity and claim rules |
| `taphelp` | List the commands |

**Claiming:** a pull is reserved for the puller for 1 minute. After that anyone can snipe it, and after 5 minutes it's gone. **Pass** opens it to everyone right away. Cooldown and pity count either way.

**Card IDs:** every claimed copy gets its own ID like `TDC-7F3K`. You'll see it in the collection viewer. Trades use it, and the offer expires after 10 minutes.

## Setup

1. **Developer Portal → Bot:** turn on **Message Content Intent**. The bot can't see `tapgg` without it.
2. **Invite the bot** (OAuth2 → URL Generator → scope `bot`) with these permissions: View Channels, Send Messages, Embed Links, Attach Files, Read Message History.
3. Install and run:
   ```sh
   python3 -m venv .venv            # on Ubuntu without python3-venv: add --without-pip, then
   .venv/bin/pip install -r requirements.txt   # ...use: python3 -m pip --python .venv/bin/python install -r requirements.txt
   cp .env.example .env             # then paste your token into .env
   .venv/bin/python bot.py
   ```
4. **To stop the bot:** press **Ctrl+C** in the terminal it's running in. If you started it from your IDE, press the red Stop button.
   Buttons on old messages keep working after a restart.

**Hosting on PebbleHost:** see [DEPLOY_PEBBLEHOST.md](DEPLOY_PEBBLEHOST.md) for a step-by-step checklist.

## Customizing

- **Rates, pity, cooldown, claim/trade timers, trigger words:** `config.py`
- **Cards:** see [Adding new cards](#adding-new-cards) below.
- **Command names / aliases:** in `config.py`, each `TRIGGER_...` can be one name (`"tapgg"`) or several (`("taptenpull", "tapten")`). With several, the first is the one shown in help text.
- **Data:** `data/tapgg.sqlite3`. Stop the bot and delete it to wipe all collections, pity, cooldowns and trades.

## Adding new cards

The card list is the `cards.json` file. The bot reads it on startup, so adding a card is: drop in an image, add one line, restart. You don't touch the SQLite database at all. It only records *who owns which copy*, by card `id`.

### 1. Add the image

- Put the file in `assets/images/`. `.png`, `.jpg` and `.gif` (animated works) are all fine.
- **Keep it under ~2 MB.** Discord's upload limit is 10 MB, and smaller files make pulls load faster. Anything over ~1400 px wide or tall can be shrunk without visible loss.
- **Name it** `<rarity>_<short_name>.<ext>`, lowercase with no spaces, e.g. `ssr_beach_episode.png`. The rarity prefix is only for your own tidiness; the bot uses the `rarity` field below.

### 2. Add a line to `cards.json`

Add an entry inside the `[ ... ]` list. Each entry looks like this:

```json
{"id": "beach_episode", "name": "Tap Dance City Beach Episode", "rarity": "SSR", "file": "ssr_beach_episode.png"},
```

| Field | What to put |
|---|---|
| `id` | A short, unique, permanent code: lowercase letters, numbers and `_`. **Never change or reuse an `id` once people own the card**, because collections are saved by `id`. |
| `name` | What players see. Should be unique, and can be changed any time. |
| `rarity` | Exactly one of `R`, `SR`, `SSR`, `UR` (uppercase). Can be changed any time; owned copies follow the change. |
| `file` | The image's file name inside `assets/images/`, matching exactly (including `.png`/`.jpg`). |

**JSON gotchas:** every entry except the last one in the list needs a comma after its `}`. Use straight double quotes `"`. To put a `"` inside a name, write `\"`, as in `"Tap Dance City \"Excellent!!\" Sticker"`. If you're unsure, paste the file into https://jsonlint.com to check it.

### 3. Check it, then deploy

- Run the bot locally (`.venv/bin/python bot.py`). It refuses to start if something's wrong, and tells you exactly what: a missing image, an unknown rarity, a duplicate `id`, or broken JSON. If the log says `... N cards loaded`, the card is in.
- Then commit and push to `main`, and press **Restart** in the PebbleHost panel. The server pulls the new image and `cards.json` automatically.

### Changing or removing cards

- **Rename or change rarity:** edit `name`/`rarity` and restart. Everyone's existing copies update.
- **Swap the art:** replace the image file (or point `file` at a new one) and restart.
- **Remove from the pool:** don't delete entries people may already own. Their copies would point at a card that no longer exists, and the bot's collection viewer would error for them. If a card needs to go, ask first, and the bot can get a "retired cards" option that keeps owned copies but stops them dropping.
- **Rates:** every card in a rarity has an equal chance. Adding more SSR cards doesn't make SSRs more common; it spreads the same 3% across more cards. Overall rarity chances are in `config.py`.

## Banners
Every day at midnight Pacific, 2 SSR cards and 1 UR card are picked as featured banners. Banners avoid repeating yesterday's cards when possible. While you're on a banner:
- Its rarity gets a small boost (SSR 3% → 3.25%, UR 0.5% → 0.6%), taken from the R rate.
- Every pull of that rarity is a **50/50**: either the featured card, or one of the *other* cards of that rarity. The pull shows "Won/Lost the 50/50".
- You stay on your slot when banners change, so being on `ur` means you're on whichever card is today's UR banner.
- It applies to `tapgg` and `taptenpull`. Settings are under "Daily banners" in `config.py`.

## Finishes
Each pulled copy can roll a cosmetic finish: ✨ Shiny 1%, 🥇 Gold 3%, 🥈 Silver 5%, 🥉 Copper 7.5% (none 83.5%). The finish belongs to that copy. It shows in pulls, the collection viewer and trades, and it stays with the card when traded. Percentages are under "Finishes" in `config.py`.

## Leaderboards
Per server: they rank players who've used the bot in that server. Existing players are picked up automatically from where they've pulled before.
- **Completion:** unique cards owned. Once people complete the set they're tied, and the *next* set breaks the tie (how many cards they own a 2nd copy of, then a 3rd, …).
- **SSR copies / UR copies:** total copies of that rarity, duplicates included.
- **Total cards:** every copy you own.
- **Carats:** current balance.

## Carats and recycling
Carats are the currency. Your balance shows at the top of `tapcol`, next to per-rarity completion counters (e.g. `🟣 SSR 3/8`).
`taprecycle <card ID>` shows a confirm screen, then destroys that copy for Carats. A card in a pending trade can't be recycled.

| Rarity | Carats |   | Finish | Multiplier |
|---|---|---|---|---|
| R | 5 | | 🥉 Copper | ×1.5 |
| SR | 20 | | 🥈 Silver | ×2 |
| SSR | 100 | | 🥇 Gold | ×3 |
| UR | 500 | | ✨ Shiny | ×5 |

Change these in `config.py` (`RECYCLE_VALUES`, `RECYCLE_FINISH_MULTIPLIER`).

## Shop
`tapshop` shows every item, plus a **daily shop**: 6 random slots that restock at midnight Pacific, with regular items 10–20% off and a chance of daily-only exclusives. Each daily slot can be bought once per person per day.
Choosing an item opens a **private** panel. You pick a target there if the item needs one (a person, a card ID, or an SSR), then press Buy. Nobody sees what you bought unless the item announces itself (tickets, Spotlight, Happy Hour, Castle, Ransomware, DDoS). **Air Shakur's Trojan is completely silent.**

| Item | Carats | Where | Effect |
|---|---|---|---|
| ☕ Coffee Break | 75 | shop | Your single-pull cooldown is ready right now. |
| 🥤 Energy Drink | 500 | shop | Your 10-pull cooldown is ready right now. |
| ⏱️ Fast Pass | 450 | shop | Single-pull cooldown halved for 1 hour. |
| 🚄 Express Pass | 1,600 | shop | 10-pull cooldown is 30 min for 24 hours. |
| 🎫 Pull Ticket | 110 | shop | An extra pull right now. Doesn't touch your cooldown. |
| 🎟️ Ten Ticket | 1,000 | shop | An extra 10-pull right now. Doesn't touch your cooldown. |
| 🍀 Four-Leaf Clover | 200 | shop | Your next 5 pulls get +3% SR. |
| 🟡 SR Pity Voucher | 275 | shop | Your next pull is SR or better. |
| 🟣 SSR Pity Voucher | 500 | shop | +15 to your SSR pity counter. |
| 💜 SSR Ticket | 2,750 | shop | Your next pull is a guaranteed SSR. |
| 🎌 Fate Lock | 700 | shop | Your next pull of your banner's rarity wins the 50/50. |
| 🔍 Special Tapifying Glass | 175 | shop | Your next pull is guaranteed a finish (Copper or better). |
| 🧴 Tap Polish | 600 | shop | Finish chances doubled for 1 hour. |
| ⬆️ Tap Upgrade Kit | 250 / 500 / 1,000 | shop | Raises one copy's finish a tier: none→Copper 250 · →Silver 500 · →Gold 1,000. |
| 🧬 Fusion Voucher | 175 | shop | Fuse 5 copies of one card into a random card one rarity higher. |
| 🏷️ Nickname Tag | 75 | shop | Give one copy a custom nickname. |
| 👜 Mystery Bag | 175 | shop | Carats, a card, a cooldown reset... or Tap Dance City steals it. |
| 📣 Spotlight | 50 | shop | The bot shows off your best card to the channel. |
| 🎉 Happy Hour | 4,000 | shop | EVERYONE in this server gets halved cooldowns for 15 minutes. |
| 🦠 Air Shakur's Ransomware | 1,100 | shop | For 1 hour, they pay you 50 Carats every pull (×10 for a 10-pull). Broke = can't pull. |
| 🏰 Tap Dance City's Castle | 75,000 | shop | A 🏰 next to your name on leaderboards and tapcol. Forever. |
| 👑 UR Ticket | 12,500 | daily only | Your next pull is a guaranteed UR. |
| 🎰 SSR Choice Voucher | 5,500 | daily only | Pick ANY SSR you want. |
| 📦 Banner Voucher | 3,500 | daily only | Get one of today's SSR banner cards outright. |
| 🎓 Tap's College Funding | 700 | daily only | Recycle payouts ×2 for 1 hour. |
| 🌈 Luck Voucher | 1,400 | daily only | Finish chances doubled until midnight (Pacific). |
| 📡 Air Shakur's DDoS | 900 | daily only | +2 min on all their cooldowns for 1 hour. |
| 🐴 Air Shakur's Trojan | 17,500 | daily only | Secretly steals the next SSR or UR they claim within 4h. They are NOT told. |

Prices, durations and daily-shop odds (`daily_weight`) are in `shop.py`. Tuning for the timed effects (DDoS minutes, Ransomware toll, Clover bonus) is at the bottom of `effects.py`. Active boosts show in `tapcol`, but never the Trojan.

## Earning Carats
Settings are in `config.py`.
- **Claiming** a card: R 10 · SR 30 · SSR 100 · UR 400, and ×1.5 for snipes (`CLAIM_REWARDS`). A card stolen by a Trojan pays nothing.
- **`tapdaily`**: 250, +50 for each day in a row, up to 700 on day 10+. Miss a day and the streak restarts. Days run on Pacific time.
- **Completion bonuses** (one-time): every R 1,500 · every SR 2,500 · every SSR 5,000 · every UR 7,500 · the full set 15,000. Existing players get theirs the next time they claim a card.
- **Recycling** (see above) and admin `tapcarat`.

## Admin commands
Only user IDs listed in `ADMIN_IDS` in `.env` (comma-separated) can use these. On PebbleHost, edit `.env` in the File Manager and restart.
- `tapcoolreset @user`: makes their single pull and 10-pull ready right now.
- `tapcarat @user <amount>`: gives Carats (a negative amount like `-200` takes them away, never below 0).
- `taplockout @user <time>`: blocks them from pulling and claiming (their collection, trades and recycling still work). Times: `30s`, `10m`, `2h`, `1d`, `1h30m`. `taplockout @user off` lifts it early.

## Pity
Each pity tier counts the pulls since you last got that rarity **or higher**. When the count reaches the threshold (SR 10, SSR 100, UR 500), that pull is guaranteed to be at least that rarity. If more than one tier is due at once, the highest one applies.

There are 107 cards: 55 R, 29 SR, 16 SSR and 7 UR. Official images come from the [Umamusume Wiki](https://umamusu.wiki/Tap_Dance_City/Gallery) and [GameTora](https://gametora.com/umamusume/characters/tap-dance-city) (© Cygames). The `fan_*` cards are fan art; artists and sources are listed in `assets/CREDITS.md`.
