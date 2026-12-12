# Tap Dance City Gacha Bot

Type `tapgg` to pull a random Tap Dance City card. Each user can pull once every 5 minutes.

| Command | What it does |
|---|---|
| `tapgg` | Pull a card, then press **Claim** to keep it |
| `taptenpull` | Pull 10 at once, once an hour (separate from `tapgg`). Browse them with the dropdown. You pick first, then everyone else can claim **one each** until all 10 expire at 5 min. |
| `tapcollection [@user]` / `tapcol` | Open the collection viewer: a big image plus a dropdown of the cards you own |
| `taptrade <card ID> @user` | Give one of your cards away. They press Accept or Decline. |
| `tapreminder on` / `off` | Get pinged when your 10-pull is ready again. The ping goes to the channel where you last 10-pulled. |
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
- **Cards:** add an image to `assets/images/` and an entry to `cards.json`. Give each card a unique `id`, and don't change the `id` of a card people already own, because collections are stored by `id`.
- **Data:** `data/tapgg.sqlite3`. Stop the bot and delete it to wipe all collections, pity, cooldowns and trades.

### Pity
Each pity tier counts the pulls since you last got that rarity **or higher**. When the count reaches the threshold (SR 10, SSR 100, UR 500), that pull is guaranteed to be at least that rarity. If more than one tier is due at once, the highest one applies.

There are 53 cards: 30 R, 12 SR, 7 SSR and 4 UR. Images come from the [Umamusume Wiki](https://umamusu.wiki/Tap_Dance_City/Gallery) and [GameTora](https://gametora.com/umamusume/characters/tap-dance-city). © Cygames.
