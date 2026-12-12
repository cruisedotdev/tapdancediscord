"""Tap Dance City gacha bot. Start: python bot.py   Stop: Ctrl+C in the same terminal."""
import logging
import os
import re
import time

from dotenv import load_dotenv

load_dotenv()  # must run before importing config, which reads env vars

import discord  # noqa: E402
from discord.ext import tasks  # noqa: E402

import config  # noqa: E402
import gacha  # noqa: E402
import ui  # noqa: E402
from core import CARDS, CARDS_BY_ID, store  # noqa: E402
from storage import normalize_uid  # noqa: E402

log = logging.getLogger("tapgg")
MENTION_RE = re.compile(r"<@!?(\d+)>")


class TapBot(discord.Client):
    async def setup_hook(self):
        # Buttons/dropdowns on old messages keep working after a restart.
        self.add_dynamic_items(*ui.DYNAMIC_ITEMS)
        sweep.start()


intents = discord.Intents.default()
intents.message_content = True  # needed to read "tapgg"; enable it in the Dev Portal too
client = TapBot(intents=intents, allowed_mentions=discord.AllowedMentions(replied_user=False))


def first_mention(message: discord.Message) -> discord.abc.User | None:
    """The first user @mentioned in the text (ignores the implicit mention from replying)."""
    match = MENTION_RE.search(message.content)
    if not match:
        return None
    uid = int(match[1])
    return next((u for u in message.mentions if u.id == uid), None)


# --- Commands ----------------------------------------------------------------------

async def handle_pull(message: discord.Message):
    user = message.author
    now = time.time()
    next_at = store.next_pull_at(user.id, config.COOLDOWN_SECONDS)
    if now < next_at and user.id not in config.COOLDOWN_BYPASS_IDS:
        await message.reply(
            embed=ui.notice(f"⏳ Tap Dance City is still catching her breath.\n"
                            f"You can pull again <t:{int(next_at)}:R> (<t:{int(next_at)}:T>).", 0x5865F2),
            delete_after=config.COOLDOWN_MSG_DELETE_AFTER,
        )
        return

    # No awaits between the cooldown check and saving, so a pull can't be claimed twice.
    rarity, forced_by, pity = gacha.roll_rarity(store.get_pity(user.id))
    card = gacha.pick_card(CARDS, rarity)
    drop = store.create_drop(user.id, card.id, pity, forced_by, now,
                             config.CLAIM_EXCLUSIVE_SECONDS, config.CLAIM_EXPIRE_SECONDS)
    log.info("%s (%s) pulled %s %s [%s]%s", user, user.id, drop["pull_id"], card.id, rarity,
             f" via {forced_by} pity" if forced_by else "")

    sent = await message.reply(
        content=f"👑 **{user.mention} PULLED A UR!!** 👑" if rarity == "UR" else None,
        embed=ui.pull_embed(drop, now),
        file=ui.card_file(card),
        view=ui.pull_view(drop, now),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    store.set_drop_message(drop["pull_id"], sent.channel.id, sent.id)


async def handle_tenpull(message: discord.Message):
    user = message.author
    now = time.time()
    next_at = store.next_tenpull_at(user.id, config.TENPULL_COOLDOWN_SECONDS)
    if now < next_at and user.id not in config.COOLDOWN_BYPASS_IDS:
        await message.reply(
            embed=ui.notice(f"⏳ Your next 10-pull is ready <t:{int(next_at)}:R> (<t:{int(next_at)}:T>).", 0x5865F2),
            delete_after=config.COOLDOWN_MSG_DELETE_AFTER,
        )
        return

    pity = store.get_pity(user.id)
    rolls = []
    for _ in range(config.TENPULL_SIZE):
        rarity, forced_by, pity = gacha.roll_rarity(pity)
        rolls.append((gacha.pick_card(CARDS, rarity).id, forced_by))
    # Open the viewer on the best card.
    best = max(range(len(rolls)), key=lambda i: gacha.RANK[CARDS_BY_ID[rolls[i][0]].rarity])
    batch_id = store.create_tenpull(user.id, rolls, pity, now, config.CLAIM_EXCLUSIVE_SECONDS,
                                    config.CLAIM_EXPIRE_SECONDS, shown_slot=best)
    log.info("%s (%s) 10-pulled %s: %s", user, user.id, batch_id, [c for c, _ in rolls])

    has_ur = any(CARDS_BY_ID[c].rarity == "UR" for c, _ in rolls)
    embed, file, view = ui.tenpull_payload(batch_id, now=now)
    sent = await message.reply(
        content=f"👑 **{user.mention}'s 10-pull has a UR!!** 👑" if has_ur else None,
        embed=embed, file=file, view=view,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    store.set_batch_message(batch_id, sent.channel.id, sent.id)
    store.set_remind_channel(user.id, sent.channel.id)  # reminders ping where you last 10-pulled


async def handle_reminder(message: discord.Message, words: list[str]):
    user = message.author
    arg = words[1].lower() if len(words) > 1 else None
    if arg not in (None, "on", "off"):
        await message.reply(embed=ui.notice(f"Usage: `{config.TRIGGER_REMINDER} on` or `{config.TRIGGER_REMINDER} off`"))
        return
    on = (not store.reminder_on(user.id)) if arg is None else arg == "on"  # no argument = toggle
    ready = store.set_reminder(user.id, on, message.channel.id, time.time(), config.TENPULL_COOLDOWN_SECONDS)
    if not on:
        text = "🔕 10-pull reminders are **off**."
    elif ready:
        text = (f"🔔 10-pull reminders are **on**. Your 10-pull is ready right now, so type `{config.TRIGGER_TENPULL}`! "
                f"After that, I'll ping you here when the next one is ready.")
    else:
        next_at = int(store.next_tenpull_at(user.id, config.TENPULL_COOLDOWN_SECONDS))
        text = f"🔔 10-pull reminders are **on**. I'll ping you in this channel <t:{next_at}:R>."
    await message.reply(embed=ui.notice(text, 0x5865F2))


async def handle_collection(message: discord.Message):
    owner = first_mention(message) or message.author
    embed, file, view = ui.collection_payload(owner, message.author.id)
    kwargs = {"embed": embed}
    if file:
        kwargs.update(file=file, view=view)
    await message.reply(**kwargs)


async def handle_trade(message: discord.Message, words: list[str]):
    usage = f"Usage: `{config.TRIGGER_TRADE} <card ID> @user`, e.g. `{config.TRIGGER_TRADE} TDC-7F3K @friend`."
    uid = next((u for u in map(normalize_uid, words[1:]) if u), None)
    target = first_mention(message)
    if uid is None or target is None:
        await message.reply(embed=ui.notice(usage))
        return
    if target.bot or target.id == message.author.id:
        await message.reply(embed=ui.notice("You can only trade with another (human) user."))
        return

    trade, error = store.create_trade(uid, message.author.id, target.id, time.time(), config.TRADE_EXPIRE_SECONDS)
    if error == "not_owner":
        await message.reply(embed=ui.notice(
            f"You don't own `{uid}`. Check your card IDs with `{config.TRIGGER_COLLECTION[0]}`."))
        return
    if error == "busy":
        await message.reply(embed=ui.notice(f"`{uid}` is already in a pending trade."))
        return

    sent = await message.reply(
        content=target.mention,
        embed=ui.trade_embed(trade),
        file=ui.card_file(CARDS_BY_ID[trade["card_id"]]),
        view=ui.trade_view(trade),
        allowed_mentions=discord.AllowedMentions(users=[target]),
    )
    store.set_trade_message(trade["trade_id"], sent.channel.id, sent.id)
    log.info("%s offered %s to %s (trade %s)", message.author, uid, target, trade["trade_id"])


def rates_embed() -> discord.Embed:
    total = sum(r["weight"] for r in config.RARITIES)
    lines = [f"{r['emoji']} **{r['key']}** {r['stars']}: {r['weight'] / total:.2%}" for r in reversed(config.RARITIES)]
    embed = discord.Embed(title="Pull rates", description="\n".join(lines), color=ui.NEUTRAL)
    embed.add_field(name="Pity", inline=False, value="\n".join(
        f"• {n} pulls without {tier}+ → guaranteed {tier}" for tier, n in config.PITY.items()))
    embed.add_field(name="Cooldowns", inline=False, value=(
        f"`{config.TRIGGER_PULL}`: {config.COOLDOWN_SECONDS // 60} min · "
        f"`{config.TRIGGER_TENPULL}`: {config.TENPULL_COOLDOWN_SECONDS // 3600} h (separate)"))
    embed.add_field(name="Claiming", inline=False, value=(
        f"Press **Claim** to keep your pull. After {config.CLAIM_EXCLUSIVE_SECONDS}s anyone can snipe it, "
        f"and after {config.CLAIM_EXPIRE_SECONDS // 60} min it's gone.\n"
        f"10-pulls: the puller picks one first; then everyone can claim **one card each** "
        f"until all {config.TENPULL_SIZE} expire at {config.CLAIM_EXPIRE_SECONDS // 60} min."))
    return embed


def help_embed() -> discord.Embed:
    c = config
    return discord.Embed(title="Tap Dance City Gacha", color=ui.NEUTRAL, description=(
        f"`{c.TRIGGER_PULL}`: pull a Tap Dance City (every {c.COOLDOWN_SECONDS // 60} min), then press Claim\n"
        f"`{c.TRIGGER_TENPULL}`: pull {c.TENPULL_SIZE} at once (every {c.TENPULL_COOLDOWN_SECONDS // 3600} h). "
        f"You pick first, then everyone can grab one each\n"
        f"`{c.TRIGGER_COLLECTION[0]} [@user]`: browse a collection\n"
        f"`{c.TRIGGER_TRADE} <card ID> @user`: give one of your cards away (they must accept)\n"
        f"`{c.TRIGGER_REMINDER} on/off`: get pinged when your 10-pull is ready\n"
        f"`{c.TRIGGER_RATES}`: rates, pity, and claim rules\n"
        f"`{c.TRIGGER_HELP}`: this message"
    ))


# --- Events / background --------------------------------------------------------------

@client.event
async def on_ready():
    log.info("Logged in as %s (%s); %d cards loaded", client.user, client.user.id, len(CARDS_BY_ID))


@client.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.content:
        return
    words = message.content.strip().split()
    if not words:
        return
    cmd = words[0].lower()

    if cmd == config.TRIGGER_PULL and len(words) == 1:
        await handle_pull(message)
    elif cmd == config.TRIGGER_TENPULL and len(words) == 1:
        await handle_tenpull(message)
    elif cmd in config.TRIGGER_COLLECTION:
        await handle_collection(message)
    elif cmd == config.TRIGGER_TRADE:
        await handle_trade(message, words)
    elif cmd == config.TRIGGER_REMINDER:
        await handle_reminder(message, words)
    elif cmd == config.TRIGGER_RATES:
        await message.reply(embed=rates_embed())
    elif cmd == config.TRIGGER_HELP:
        await message.reply(embed=help_embed())


async def edit_message(channel_id, message_id, **kwargs):
    if not channel_id or not message_id:
        return
    try:
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        await channel.get_partial_message(message_id).edit(**kwargs)
    except discord.HTTPException as e:
        log.warning("Couldn't update message %s: %s", message_id, e)


async def send_reminder(user_id: int, channel_id: int):
    try:
        channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
        await channel.send(
            f"⏰ <@{user_id}> your 10-pull is ready! Type `{config.TRIGGER_TENPULL}`.\n"
            f"-# Turn these off with `{config.TRIGGER_REMINDER} off`",
            allowed_mentions=discord.AllowedMentions(users=[discord.Object(user_id)]),
        )
    except discord.HTTPException as e:  # channel gone or no permission: skip this one
        log.warning("Couldn't send 10-pull reminder to %s in %s: %s", user_id, channel_id, e)


@tasks.loop(seconds=config.SWEEP_INTERVAL_SECONDS)
async def sweep():
    """Update pull messages when they open up or expire, and close expired trade offers."""
    try:
        now = time.time()
        batches = set()
        for drop in store.sweep_drops(now):
            if drop["batch_id"]:
                batches.add(drop["batch_id"])
                continue
            await edit_message(drop["channel_id"], drop["message_id"],
                               embed=ui.pull_embed(drop, now), view=ui.pull_view(drop, now))
        for batch_id in batches:  # one edit per 10-pull, not per card
            batch = store.get_batch(batch_id)
            embed, _, view = ui.tenpull_payload(batch_id, now=now)
            await edit_message(batch["channel_id"], batch["message_id"], embed=embed, view=view)
        for trade in store.sweep_trades(now):
            await edit_message(trade["channel_id"], trade["message_id"], embed=ui.trade_embed(trade), view=None)
        for row in store.due_reminders(now, config.TENPULL_COOLDOWN_SECONDS):
            await send_reminder(row["user_id"], row["remind_channel_id"])
    except Exception:
        log.exception("sweep failed")  # keep the loop alive


@sweep.before_loop
async def before_sweep():
    await client.wait_until_ready()


def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token or token.startswith("paste-"):
        raise SystemExit("Set DISCORD_TOKEN in .env (copy .env.example to .env first).")
    client.run(token, root_logger=True)


if __name__ == "__main__":
    main()
