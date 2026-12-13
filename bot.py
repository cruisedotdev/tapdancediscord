"""Tap Dance City gacha bot. Start: python bot.py   Stop: Ctrl+C in the same terminal."""
import logging
import os
import re
import time

from dotenv import load_dotenv

load_dotenv()  # must run before importing config, which reads env vars

import discord  # noqa: E402
from discord.ext import tasks  # noqa: E402

import banners  # noqa: E402
import config  # noqa: E402
import effects  # noqa: E402
import gacha  # noqa: E402
import leaderboard  # noqa: E402
import pulls  # noqa: E402
import shop  # noqa: E402
import shop_ui  # noqa: E402
import ui  # noqa: E402
from core import CARDS, CARDS_BY_ID, store  # noqa: E402
from storage import normalize_uid  # noqa: E402

log = logging.getLogger("tapgg")
MENTION_RE = re.compile(r"<@!?(\d+)>")
ALL_COMMANDS = {a for n in dir(config) if n.startswith("TRIGGER_") for a in config.aliases(getattr(config, n))}


class TapBot(discord.Client):
    async def setup_hook(self):
        # Buttons/dropdowns on old messages keep working after a restart.
        self.add_dynamic_items(*ui.DYNAMIC_ITEMS, *shop_ui.DYNAMIC_ITEMS)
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
    guild_id = message.guild.id if message.guild else None
    if why := pulls.blocked(user.id, 1, now):
        await message.reply(embed=ui.notice(why, 0xED4245))
        return
    next_at = effects.next_pull_at(user.id, guild_id, now)
    if now < next_at and user.id not in config.COOLDOWN_BYPASS_IDS:
        await message.reply(
            embed=ui.notice(f"⏳ Tap Dance City is still catching her breath.\n"
                            f"You can pull again <t:{int(next_at)}:R> (<t:{int(next_at)}:T>).", 0x5865F2),
            delete_after=config.COOLDOWN_MSG_DELETE_AFTER,
        )
        return
    # No awaits between the checks and saving, so a pull can't happen twice.
    toll = pulls.pay_toll(user.id, 1, now)
    drop = pulls.single(user.id, guild_id, now)
    await pulls.post_single(message.reply, user, drop, now, toll)


async def handle_tenpull(message: discord.Message):
    user = message.author
    now = time.time()
    guild_id = message.guild.id if message.guild else None
    if why := pulls.blocked(user.id, config.TENPULL_SIZE, now):
        await message.reply(embed=ui.notice(why, 0xED4245))
        return
    next_at = effects.next_tenpull_at(user.id, guild_id, now)
    if now < next_at and user.id not in config.COOLDOWN_BYPASS_IDS:
        await message.reply(
            embed=ui.notice(f"⏳ Your next 10-pull is ready <t:{int(next_at)}:R> (<t:{int(next_at)}:T>).", 0x5865F2),
            delete_after=config.COOLDOWN_MSG_DELETE_AFTER,
        )
        return
    toll = pulls.pay_toll(user.id, config.TENPULL_SIZE, now)
    batch_id, rolls = pulls.ten(user.id, guild_id, now)
    sent = await pulls.post_ten(message.reply, user, batch_id, rolls, now, toll)
    store.set_remind_channel(user.id, sent.channel.id)  # reminders ping where you last 10-pulled


async def handle_reminder(message: discord.Message, words: list[str]):
    user = message.author
    arg = words[1].lower() if len(words) > 1 else None
    if arg not in (None, "on", "off"):
        await message.reply(embed=ui.notice(f"Usage: `{config.name(config.TRIGGER_REMINDER)} on` or `{config.name(config.TRIGGER_REMINDER)} off`"))
        return
    on = (not store.reminder_on(user.id)) if arg is None else arg == "on"  # no argument = toggle
    ready = store.set_reminder(user.id, on, message.channel.id, time.time(), config.TENPULL_COOLDOWN_SECONDS)
    if not on:
        text = "🔕 10-pull reminders are **off**."
    elif ready:
        text = (f"🔔 10-pull reminders are **on**. Your 10-pull is ready right now, so type `{config.name(config.TRIGGER_TENPULL)}`! "
                f"After that, I'll ping you here when the next one is ready.")
    else:
        next_at = int(effects.next_tenpull_at(user.id, message.guild.id if message.guild else None))
        text = f"🔔 10-pull reminders are **on**. I'll ping you in this channel <t:{next_at}:R>."
    await message.reply(embed=ui.notice(text, 0x5865F2))


async def handle_banner(message: discord.Message, words: list[str]):
    name = config.name(config.TRIGGER_BANNER)
    if len(words) == 1:
        embeds, files, view = ui.banner_payload(message.author.id)
        await message.reply(embeds=embeds, files=files, view=view)
        return
    slot, error = banners.match(" ".join(words[1:]))
    if error:
        options = " · ".join(f"`{s}` {banners.short_name(c)}" for s, c in banners.todays().items())
        why = "matches more than one banner" if error == "ambiguous" else "isn't one of today's banners"
        await message.reply(embed=ui.notice(f"“{' '.join(words[1:])}” {why}.\nToday: {options}\n"
                                            f"Use `{name} <name, initials or slot>` or `{name} cancel`."))
        return
    store.set_banner_slot(message.author.id, None if slot == "cancel" else slot)
    await message.reply(embed=ui.notice(ui.banner_joined_text(None if slot == "cancel" else slot), 0x5865F2))


async def handle_leaderboard(message: discord.Message, words: list[str]):
    board = leaderboard.BOARD_ALIASES.get(words[1].lower(), "completion") if len(words) > 1 else "completion"
    guild_id = message.guild.id if message.guild else None
    embed, view = ui.leaderboard_payload(board, guild_id, message.author.id)
    await message.reply(embed=embed, view=view)


async def handle_collection(message: discord.Message):
    owner = first_mention(message) or message.author
    embed, file, view = ui.collection_payload(owner, message.author.id)
    kwargs = {"embed": embed}
    if file:
        kwargs.update(file=file, view=view)
    await message.reply(**kwargs)


async def handle_trade(message: discord.Message, words: list[str]):
    usage = f"Usage: `{config.name(config.TRIGGER_TRADE)} <card ID> @user`, e.g. `{config.name(config.TRIGGER_TRADE)} TDC-7F3K @friend`."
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
            f"You don't own `{uid}`. Check your card IDs with `{config.name(config.TRIGGER_COLLECTION)}`."))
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


async def handle_recycle(message: discord.Message, words: list[str]):
    name = config.name(config.TRIGGER_RECYCLE)
    uid = next((u for u in map(normalize_uid, words[1:]) if u), None)
    if uid is None:
        values = " · ".join(f"{r} {v}" for r, v in config.RECYCLE_VALUES.items())
        finishes = " · ".join(f"{gacha.MODIFIERS[k]['emoji']} ×{m:g}" for k, m in config.RECYCLE_FINISH_MULTIPLIER.items())
        await message.reply(embed=ui.notice(
            f"Usage: `{name} <card ID>`, e.g. `{name} TDC-7F3K`. Destroys that copy for Carats.\n"
            f"Values: {values} {config.CARAT_EMOJI} · finishes multiply: {finishes}"))
        return
    owned = store.get_owned(uid)
    if owned is None or owned["owner_id"] != message.author.id:
        await message.reply(embed=ui.notice(
            f"You don't own `{uid}`. Check your card IDs with `{config.name(config.TRIGGER_COLLECTION)}`."))
        return
    if store.in_pending_trade(uid, time.time()):
        await message.reply(embed=ui.notice(f"`{uid}` is in a pending trade. Cancel the trade first."))
        return
    embed, file, view = ui.recycle_payload(owned)
    await message.reply(embed=embed, file=file, view=view)


async def handle_shop(message: discord.Message):
    embeds, view = shop_ui.shop_payload(message.author.id)
    await message.reply(embeds=embeds, view=view)


async def handle_daily(message: discord.Message):
    user, now = message.author, time.time()
    streak = store.claim_daily(user.id, banners.today(now), shop.yesterday(now))
    reset = int(banners.next_reset(now))
    if streak is None:
        await message.reply(embed=ui.notice(f"📅 You already got today's Carats. Come back <t:{reset}:R>.", 0x5865F2))
        return
    days = min(streak, config.DAILY_STREAK_CAP)
    amount = config.DAILY_BASE + config.DAILY_STREAK_BONUS * (days - 1)
    balance = store.add_carats(user.id, amount)
    nxt = config.DAILY_BASE + config.DAILY_STREAK_BONUS * (min(streak + 1, config.DAILY_STREAK_CAP) - 1)
    await message.reply(embed=ui.notice(
        f"📅 **+{amount:,}** {config.CARAT_EMOJI} · 🔥 {streak}-day streak\n"
        f"Balance: {ui.carats(balance)}\n"
        f"-# Tomorrow: {nxt:,} if you keep the streak (resets <t:{reset}:R>, miss a day and it starts over)",
        0x3BA55D))


# --- Admin -------------------------------------------------------------------------------

DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(secs|sec|s|mins|min|m|hrs|hr|h|days|day|d)")
UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> float | None:
    """'30s', '10m', '2h', '1d', '1h30m' -> seconds. None if it isn't a duration."""
    text = text.lower().replace(" ", "")
    parts = DURATION_RE.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return sum(float(n) * UNIT_SECONDS[u[0]] for n, u in parts)


def fmt_duration(seconds: float) -> str:
    out, rest = [], int(seconds)
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if rest >= size:
            out.append(f"{rest // size}{unit}")
            rest %= size
    return " ".join(out) or "0s"


async def require_admin(message: discord.Message) -> bool:
    if message.author.id in config.ADMIN_IDS:
        return True
    await message.reply(embed=ui.notice("🔒 That's an admin-only command."))
    return False


async def handle_coolreset(message: discord.Message, words: list[str]):
    if not await require_admin(message):
        return
    target = first_mention(message)
    if target is None:
        await message.reply(embed=ui.notice(f"Usage: `{config.name(config.TRIGGER_COOLRESET)} @user`"))
        return
    store.reset_cooldowns(target.id)
    log.info("ADMIN %s reset cooldowns for %s (%s)", message.author, target, target.id)
    await message.reply(embed=ui.notice(f"🔄 Reset {target.mention}'s cooldowns. "
                                        f"Their single pull and 10-pull are both ready now.", 0x3BA55D))


async def handle_lockout(message: discord.Message, words: list[str]):
    if not await require_admin(message):
        return
    name = config.name(config.TRIGGER_LOCKOUT)
    target = first_mention(message)
    args = [w for w in words[1:] if not MENTION_RE.fullmatch(w)]
    arg = "".join(args).lower()
    if target is None or not arg:
        await message.reply(embed=ui.notice(
            f"Usage: `{name} @user <time>` (e.g. `30s`, `10m`, `2h`, `1d`, `1h30m`) or `{name} @user off`"))
        return
    now = time.time()
    if arg in ("off", "0", "unlock", "cancel", "clear"):
        store.set_lockout(target.id, 0)
        log.info("ADMIN %s lifted lockout on %s (%s)", message.author, target, target.id)
        await message.reply(embed=ui.notice(f"🔓 {target.mention} can pull and claim again.", 0x3BA55D))
        return
    seconds = parse_duration(arg)
    if seconds is None or seconds <= 0:
        await message.reply(embed=ui.notice(f"“{' '.join(args)}” isn't a time. Try `30s`, `10m`, `2h`, `1d` or `1h30m`."))
        return
    until = now + seconds
    store.set_lockout(target.id, until)
    log.info("ADMIN %s locked out %s (%s) for %s", message.author, target, target.id, fmt_duration(seconds))
    await message.reply(embed=ui.notice(
        f"🚫 {target.mention} is locked out of pulling and claiming for **{fmt_duration(seconds)}**, "
        f"until <t:{int(until)}:T> (<t:{int(until)}:R>).", 0xED4245))


async def handle_givecarats(message: discord.Message, words: list[str]):
    if not await require_admin(message):
        return
    target = first_mention(message)
    nums = [w.replace(",", "") for w in words[1:] if not MENTION_RE.fullmatch(w)]
    amount = next((int(n) for n in nums if re.fullmatch(r"[+-]?\d+", n)), None)
    if target is None or not amount:
        await message.reply(embed=ui.notice(
            f"Usage: `{config.name(config.TRIGGER_GIVECARATS)} @user <amount>`, e.g. `500`, or `-200` to take some away."))
        return
    before = store.get_carats(target.id)
    balance = store.add_carats(target.id, amount)
    change = balance - before
    log.info("ADMIN %s changed %s (%s) carats by %+d -> %d", message.author, target, target.id, change, balance)
    verb = (f"Gave {target.mention} **{change:,}** Carats" if change >= 0
            else f"Took **{-change:,}** Carats from {target.mention}")
    await message.reply(embed=ui.notice(f"{config.CARAT_EMOJI} {verb}. They now have {ui.carats(balance)}.",
                                        0x3BA55D if change >= 0 else 0xED4245))


def rates_embed() -> discord.Embed:
    total = sum(r["weight"] for r in config.RARITIES)
    lines = [f"{r['emoji']} **{r['key']}** {r['stars']}: {r['weight'] / total:.2%}" for r in reversed(config.RARITIES)]
    embed = discord.Embed(title="Pull rates", description="\n".join(lines), color=ui.NEUTRAL)
    embed.add_field(name="Pity", inline=False, value="\n".join(
        f"• {n} pulls without {tier}+ → guaranteed {tier}" for tier, n in config.PITY.items()))
    embed.add_field(name="Cooldowns", inline=False, value=(
        f"`{config.name(config.TRIGGER_PULL)}`: {config.COOLDOWN_SECONDS // 60} min · "
        f"`{config.name(config.TRIGGER_TENPULL)}`: {config.TENPULL_COOLDOWN_SECONDS // 3600} h (separate)"))
    embed.add_field(name="Banners", inline=False, value=(
        f"On a banner, its rarity gets a small boost ("
        + ", ".join(f"{b['rarity']} +{b['boost']:g}%" for b in config.BANNERS)
        + f") and each pull of that rarity is a {config.BANNER_FEATURED_CHANCE:.0%} flip for the featured card. "
        f"See `{config.name(config.TRIGGER_BANNER)}`."))
    embed.add_field(name="Finishes", inline=False, value=" · ".join(
        f"{m['emoji']} {m['label']} {m['chance']:g}%" for m in config.MODIFIERS) + " (per card, cosmetic)")
    embed.add_field(name="Earning Carats", inline=False, value=(
        "Claims: " + " · ".join(f"{r} {v}" for r, v in config.CLAIM_REWARDS.items())
        + f" (snipes ×{config.SNIPE_REWARD_MULTIPLIER:g})\n"
        f"Daily: {config.DAILY_BASE} +{config.DAILY_STREAK_BONUS}/streak day "
        f"(max {config.DAILY_BASE + config.DAILY_STREAK_BONUS * (config.DAILY_STREAK_CAP - 1)})\n"
        "Completing a rarity (one-time): " + " · ".join(f"{k} {v:,}" for k, v in config.COMPLETION_REWARDS.items())))
    embed.add_field(name="Claiming", inline=False, value=(
        f"Press **Claim** to keep your pull. After {config.CLAIM_EXCLUSIVE_SECONDS}s anyone can snipe it, "
        f"and after {config.CLAIM_EXPIRE_SECONDS // 60} min it's gone.\n"
        f"10-pulls: the puller picks one first; then everyone can claim **one card each** "
        f"until all {config.TENPULL_SIZE} expire at {config.CLAIM_EXPIRE_SECONDS // 60} min."))
    return embed


def help_embed(admin: bool = False) -> discord.Embed:
    c = config
    embed = discord.Embed(title="Tap Dance City Gacha", color=ui.NEUTRAL, description=(
        f"`{c.name(c.TRIGGER_PULL)}`: pull a Tap Dance City (every {c.COOLDOWN_SECONDS // 60} min), then press Claim\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_TENPULL))}: pull {c.TENPULL_SIZE} at once (every {c.TENPULL_COOLDOWN_SECONDS // 3600} h). "
        f"You pick first, then everyone can grab one each\n"
        f"`{c.name(c.TRIGGER_COLLECTION)} [@user]`: browse a collection\n"
        f"`{c.name(c.TRIGGER_TRADE)} <card ID> @user`: give one of your cards away (they must accept)\n"
        f"`{c.name(c.TRIGGER_REMINDER)} on/off`: get pinged when your 10-pull is ready\n"
        f"`{c.name(c.TRIGGER_BANNER)} [name | cancel]`: see today's banners, join or leave one\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_RECYCLE))} `<card ID>`: destroy a copy for {c.CARAT_EMOJI} Carats\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_RECYCLE_DUPES))}: recycle all your duplicates at once (keeps your best copy)\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_SHOP))}: spend Carats (plus a daily shop)\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_DAILY))}: free daily Carats, more with a streak\n"
        f"{' / '.join(f'`{a}`' for a in c.aliases(c.TRIGGER_LEADERBOARD))} `[ssr | ur | cards | carats]`: server leaderboards\n"
        f"`{c.name(c.TRIGGER_RATES)}`: rates, pity, and claim rules\n"
        f"`{c.name(c.TRIGGER_HELP)}`: this message"
    ))
    if admin:  # only admins see these
        embed.add_field(name="🔒 Admin", inline=False, value=(
            f"`{c.name(c.TRIGGER_COOLRESET)} @user`: make their single pull and 10-pull ready now\n"
            f"`{c.name(c.TRIGGER_LOCKOUT)} @user <30s | 10m | 2h | 1d | off>`: block pulling and claiming\n"
            f"`{c.name(c.TRIGGER_GIVECARATS)} @user <amount>`: give Carats (negative takes them away)"))
    return embed


# --- Events / background --------------------------------------------------------------

@client.event
async def on_ready():
    log.info("Logged in as %s (%s); %d cards loaded", client.user, client.user.id, len(CARDS_BY_ID))
    # Work out which servers existing players belong to, from where they've pulled/claimed/traded.
    pairs = set()
    for user_id, channel_id in store.activity_channels():
        channel = client.get_channel(channel_id)
        if channel is not None and getattr(channel, "guild", None):
            pairs.add((user_id, channel.guild.id))
    store.mark_seen_many(sorted(pairs))
    today = banners.todays()
    log.info("Today's banners: %s", {slot: card.id for slot, card in today.items()})


@client.event
async def on_interaction(interaction: discord.Interaction):
    if interaction.guild_id and interaction.user:  # claiming/trading also counts as playing here
        store.mark_seen(interaction.user.id, interaction.guild_id)


@client.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.content:
        return
    words = message.content.strip().split()
    if not words:
        return
    cmd = words[0].lower()
    if cmd not in ALL_COMMANDS:
        return
    if message.guild:
        store.mark_seen(message.author.id, message.guild.id)  # for per-server leaderboards

    if cmd in config.aliases(config.TRIGGER_PULL) and len(words) == 1:
        await handle_pull(message)
    elif cmd in config.aliases(config.TRIGGER_TENPULL) and len(words) == 1:
        await handle_tenpull(message)
    elif cmd in config.aliases(config.TRIGGER_COLLECTION):
        await handle_collection(message)
    elif cmd in config.aliases(config.TRIGGER_TRADE):
        await handle_trade(message, words)
    elif cmd in config.aliases(config.TRIGGER_REMINDER):
        await handle_reminder(message, words)
    elif cmd in config.aliases(config.TRIGGER_BANNER):
        await handle_banner(message, words)
    elif cmd in config.aliases(config.TRIGGER_LEADERBOARD):
        await handle_leaderboard(message, words)
    elif cmd in config.aliases(config.TRIGGER_RECYCLE_DUPES):
        embed, view = ui.dupes_payload(message.author.id)
        await message.reply(embed=embed, view=view)
    elif cmd in config.aliases(config.TRIGGER_RECYCLE):
        await handle_recycle(message, words)
    elif cmd in config.aliases(config.TRIGGER_SHOP):
        await handle_shop(message)
    elif cmd in config.aliases(config.TRIGGER_DAILY):
        await handle_daily(message)
    elif cmd in config.aliases(config.TRIGGER_COOLRESET):
        await handle_coolreset(message, words)
    elif cmd in config.aliases(config.TRIGGER_LOCKOUT):
        await handle_lockout(message, words)
    elif cmd in config.aliases(config.TRIGGER_GIVECARATS):
        await handle_givecarats(message, words)
    elif cmd in config.aliases(config.TRIGGER_RATES):
        await message.reply(embed=rates_embed())
    elif cmd in config.aliases(config.TRIGGER_HELP):
        await message.reply(embed=help_embed(admin=message.author.id in config.ADMIN_IDS))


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
            f"⏰ <@{user_id}> your 10-pull is ready! Type `{config.name(config.TRIGGER_TENPULL)}`.\n"
            f"-# Turn these off with `{config.name(config.TRIGGER_REMINDER)} off`",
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
        for row in store.due_reminders(now, lambda uid: effects.tenpull_cooldown(uid, None, now),
                                       effects.min_tenpull_cooldown()):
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
