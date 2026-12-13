"""Embeds and interactive components (buttons and the collection dropdown).

The components are DynamicItems: their state is packed into the custom_id, so
buttons on old messages keep working after the bot restarts.
"""
import json
import math
import time

import discord

import banners
import config
import effects
import gacha
import leaderboard
from core import CARDS, CARDS_BY_ID, store

GRAY = 0x4E5058
NEUTRAL = 0x2B2D31
PAGE_SIZE = 25  # Discord's max options per dropdown


def card_title(card: gacha.Card, modifier: str | None = None) -> str:
    info = gacha.RARITY_INFO[card.rarity]
    title = f"{info['emoji']} {card.rarity} {info['stars']}  {card.name}"
    if modifier in gacha.MODIFIERS:
        mod = gacha.MODIFIERS[modifier]
        title = f"{mod['emoji']} {mod['label'].upper()} · {title}"
    return title


def card_color(card: gacha.Card, modifier: str | None = None) -> int:
    """Finishes override the rarity color so they stand out."""
    if modifier in gacha.MODIFIERS:
        return gacha.MODIFIERS[modifier]["color"]
    return gacha.RARITY_INFO[card.rarity]["color"]


def mod_emoji(modifier: str | None) -> str:
    return f" {gacha.MODIFIERS[modifier]['emoji']}" if modifier in gacha.MODIFIERS else ""


def mod_label(modifier: str | None) -> str:
    return f" · {gacha.MODIFIERS[modifier]['label']}" if modifier in gacha.MODIFIERS else ""


BANNER_LINES = {
    "won": "🎌 **Won the 50/50!** That's the banner card!",
    "lost": "🎌 Lost the 50/50, so not the banner card this time.",
}


def extra_lines(drop) -> list[str]:
    """Pity, banner and finish call-outs for a pulled card."""
    lines = []
    if drop["forced_by"]:
        lines.append(f"🎯 **{drop['forced_by']} pity triggered!**")
    if drop["banner_result"] in BANNER_LINES:
        lines.append(BANNER_LINES[drop["banner_result"]])
    if drop["modifier"] in gacha.MODIFIERS:
        mod = gacha.MODIFIERS[drop["modifier"]]
        lines.append(f"{mod['emoji']} **{mod['label']} finish!** ({mod['chance']:g}% chance)")
    if drop["used_items"]:
        lines.append("🛒 Used: " + ", ".join(effects.EFFECT_LABELS.get(k, k) for k in drop["used_items"].split(",")))
    return lines


def claimed_line(drop, new_copy: bool = False) -> str:
    who, puller = drop["claimed_by"], drop["puller_id"]
    if drop["intercepted"]:
        return f"🐴 <@{who}> claimed her, but **Air Shakur's Trojan** intercepted the card! She's gone somewhere else..."
    verb = "✅ Claimed" if who == puller else "🏴‍☠️ Sniped"
    reward = f" · +{drop['reward']:,} {config.CARAT_EMOJI}" if drop["reward"] else ""
    return f"{verb} by <@{who}> · ID `{drop['pull_id']}`{reward}" + (" · ✨ **NEW!**" if new_copy else "")


def completion_bonuses(user_id: int, now: float | None = None) -> list[str]:
    """Pay any one-time completion bonuses the user just earned. Returns announcement lines."""
    now = time.time() if now is None else now
    owned = {r["card_id"] for r in store.owned_by(user_id)}
    lines = []
    for key, amount in config.COMPLETION_REWARDS.items():
        pool = CARDS_BY_ID.values() if key == "ALL" else CARDS.get(key, [])
        if pool and all(c.id in owned for c in pool) and store.give_reward(user_id, f"complete_{key}", amount, now):
            what = "the **entire** Tap Dance City collection" if key == "ALL" else f"every **{key}**"
            lines.append(f"🎉 <@{user_id}> collected {what}! **+{amount:,}** {config.CARAT_EMOJI}")
    return lines


async def announce_bonuses(interaction: discord.Interaction, user_id: int):
    lines = completion_bonuses(user_id)
    if lines:
        await interaction.followup.send("\n".join(lines), allowed_mentions=discord.AllowedMentions(users=[discord.Object(user_id)]))


def card_file(card: gacha.Card) -> discord.File:
    return discord.File(card.path, filename=card.file)


def pity_line(pity: dict[str, int]) -> str:
    return " · ".join(f"{tier} {pity.get(tier, 0)}/{n}" for tier, n in config.PITY.items())


def notice(text: str, color=GRAY) -> discord.Embed:
    return discord.Embed(description=text, color=color)


def carats(n: int) -> str:
    return f"{config.CARAT_EMOJI} **{n:,}** Carats"


HIDDEN_EFFECTS = {"trojan", "castle"}  # the trojan is secret; the castle shows as a badge


def active_effects_text(user_id: int, now: float | None = None) -> str:
    now = time.time() if now is None else now
    parts = []
    for e in store.effects_of(user_id, now):
        if e["kind"] in HIDDEN_EFFECTS:
            continue
        label = effects.EFFECT_LABELS.get(e["kind"], e["kind"])
        if e["until"]:
            parts.append(f"{label} (ends <t:{int(e['until'])}:R>)")
        else:
            parts.append(f"{label} ×{e['charges']}")
    return "\n".join(parts)[:1024]


def lockout_text(user_id: int, now: float | None = None) -> str | None:
    """A message if an admin has locked this user out of pulling/claiming, else None."""
    now = time.time() if now is None else now
    until = store.locked_until(user_id)
    if until > now:
        return f"🚫 You're locked out of pulling and claiming until <t:{int(until)}:T> (<t:{int(until)}:R>)."
    return None


async def fetch_user(client: discord.Client, user_id: int) -> discord.User:
    return client.get_user(user_id) or await client.fetch_user(user_id)


# --- Pulls ------------------------------------------------------------------------

def pull_embed(drop, now: float | None = None, new_copy: bool = False) -> discord.Embed:
    now = time.time() if now is None else now
    card = CARDS_BY_ID[drop["card_id"]]
    puller, status = drop["puller_id"], drop["status"]
    opens, expires = int(drop["open_at"]), int(drop["expires_at"])

    lines = [f"<@{puller}> pulled a Tap Dance City!", *extra_lines(drop)]
    if status == "pending" and now < drop["open_at"]:
        lines.append(f"🔒 Reserved for <@{puller}>. Anyone can grab her <t:{opens}:R>; she leaves <t:{expires}:R>.")
    elif status == "pending":
        lines.append(f"🏴‍☠️ **Up for grabs!** Anyone can claim her. She leaves <t:{expires}:R>.")
    elif status == "claimed":
        lines.append(claimed_line(drop, new_copy))
    else:
        lines.append("💨 Nobody claimed her, so she wandered off.")

    color = GRAY if status == "expired" else card_color(card, drop["modifier"])
    embed = discord.Embed(title=card_title(card, drop["modifier"]), description="\n".join(lines), color=color)
    embed.set_image(url=f"attachment://{card.file}")
    embed.add_field(name="Pity", value=pity_line(json.loads(drop["pity_json"])))
    next_at = drop["next_at"] or drop["created_at"] + config.COOLDOWN_SECONDS
    embed.add_field(name="Next pull", value=f"<t:{int(next_at)}:R>")
    embed.set_footer(text=f"{config.name(config.TRIGGER_PULL)} to pull · {config.name(config.TRIGGER_COLLECTION)} to view your collection")
    return embed


def pull_view(drop, now: float | None = None) -> discord.ui.View | None:
    if drop["status"] != "pending":
        return None
    now = time.time() if now is None else now
    view = discord.ui.View(timeout=None)
    view.add_item(ClaimButton(drop["pull_id"]))
    if now < drop["open_at"]:
        view.add_item(PassButton(drop["pull_id"]))
    return view


class ClaimButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tdc:claim:(?P<id>TDC-[A-Z0-9]{4})"):
    def __init__(self, pull_id: str):
        super().__init__(discord.ui.Button(label="Claim", emoji="🎴", style=discord.ButtonStyle.success,
                                           custom_id=f"tdc:claim:{pull_id}"))
        self.pull_id = pull_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["id"])

    async def callback(self, interaction: discord.Interaction):
        now = time.time()
        if locked := lockout_text(interaction.user.id, now):
            await interaction.response.send_message(locked, ephemeral=True)
            return
        result = store.claim_drop(self.pull_id, interaction.user.id, now)
        drop = store.get_drop(self.pull_id)
        if result == "ok":
            new = not drop["intercepted"] and store.count_copies(interaction.user.id, drop["card_id"]) == 1
            await interaction.response.edit_message(embed=pull_embed(drop, now, new_copy=new), view=None)
            await announce_bonuses(interaction, interaction.user.id)
        elif result == "expired":
            await interaction.response.edit_message(embed=pull_embed(drop, now), view=None)
        elif result == "reserved":
            await interaction.response.send_message(
                f"🔒 She's reserved for <@{drop['puller_id']}> until <t:{int(drop['open_at'])}:T>.", ephemeral=True)
        else:
            await interaction.response.send_message("Too slow! This one's already gone.", ephemeral=True)


class PassButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tdc:pass:(?P<id>TDC-[A-Z0-9]{4})"):
    def __init__(self, pull_id: str):
        super().__init__(discord.ui.Button(label="Pass", emoji="👋", style=discord.ButtonStyle.secondary,
                                           custom_id=f"tdc:pass:{pull_id}"))
        self.pull_id = pull_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["id"])

    async def callback(self, interaction: discord.Interaction):
        drop = store.get_drop(self.pull_id)
        if drop is None or interaction.user.id != drop["puller_id"]:
            await interaction.response.send_message("Only the person who pulled her can pass.", ephemeral=True)
            return
        now = time.time()
        store.open_drop(self.pull_id, now)
        drop = store.get_drop(self.pull_id)
        await interaction.response.edit_message(embed=pull_embed(drop, now), view=pull_view(drop, now))


# --- 10-pull viewer -------------------------------------------------------------------

def tenpull_payload(batch_id: str, slot: int | None = None, now: float | None = None):
    """Returns (embed, file, view) for a 10-pull: image window + dropdown + Claim for the shown card."""
    now = time.time() if now is None else now
    batch = store.get_batch(batch_id)
    drops = store.batch_drops(batch_id)
    slot = batch["shown_slot"] if slot is None else max(0, min(slot, len(drops) - 1))
    shown = drops[slot]
    card = CARDS_BY_ID[shown["card_id"]]
    puller = batch["puller_id"]
    active = any(d["status"] == "pending" and now < d["expires_at"] for d in drops)
    expires = int(drops[0]["expires_at"])

    lines = [f"🎰 <@{puller}>'s 10-pull!"]
    if active and now < drops[0]["open_at"]:
        lines.append(f"🔒 <@{puller}> picks first. Everyone else can take **one each** once they do, "
                     f"or <t:{int(drops[0]['open_at'])}:R>. All unclaimed cards leave <t:{expires}:R>.")
    elif active:
        lines.append(f"🏴‍☠️ **Up for grabs! One card per person.** Unclaimed cards leave <t:{expires}:R>.")
    else:
        lines.append("This 10-pull is over.")
    lines.append("")
    for d in drops:
        c = CARDS_BY_ID[d["card_id"]]
        mark = "▶" if d["slot"] == slot else "▫"
        if d["status"] == "claimed":
            status = f"🐴 intercepted" if d["intercepted"] else f"✅ <@{d['claimed_by']}>"
        elif d["status"] == "expired" or now >= d["expires_at"]:
            status = "💨 gone"
        else:
            status = "🎴 open"
        tags = (" 🎯" if d["forced_by"] else "") + (" 🎌" if d["banner_result"] == "won" else "") + mod_emoji(d["modifier"])
        lines.append(f"{mark} `{d['slot'] + 1:>2}` {gacha.RARITY_INFO[c.rarity]['emoji']} **{c.rarity}** {c.name}{tags} · {status}")

    gone = shown["status"] == "expired" or (shown["status"] == "pending" and now >= shown["expires_at"])
    callouts = extra_lines(shown)
    if callouts:
        lines += ["", f"**#{slot + 1}:** " + " · ".join(callouts)]
    embed = discord.Embed(title=f"#{slot + 1} · {card_title(card, shown['modifier'])}", description="\n".join(lines),
                          color=GRAY if gone else card_color(card, shown["modifier"]))
    embed.set_image(url=f"attachment://{card.file}")
    if shown["status"] == "claimed":
        embed.add_field(name="This card", value=claimed_line(shown))
    elif gone:
        embed.add_field(name="This card", value="💨 Nobody claimed her")
    embed.add_field(name="Pity", value=pity_line(json.loads(batch["pity_json"])))
    next_ten = batch["next_at"] or batch["created_at"] + config.TENPULL_COOLDOWN_SECONDS
    embed.add_field(name="Next 10-pull", value=f"<t:{int(next_ten)}:R>")
    embed.set_footer(text="Pick a card from the menu, then press Claim · one card per person")

    options = []
    for d in drops:
        c = CARDS_BY_ID[d["card_id"]]
        state = ("claimed" if d["status"] == "claimed"
                 else "gone" if d["status"] == "expired" or now >= d["expires_at"] else "up for grabs")
        options.append(discord.SelectOption(
            label=f"#{d['slot'] + 1} {c.name}"[:100], value=str(d["slot"]),
            description=f"{c.rarity}{mod_label(d['modifier'])} · {state}", emoji=gacha.RARITY_INFO[c.rarity]["emoji"],
            default=d["slot"] == slot,
        ))
    view = discord.ui.View(timeout=None)
    view.add_item(TenPullSelect(batch_id, options))
    if shown["status"] == "pending" and now < shown["expires_at"]:
        view.add_item(TenPullClaimButton(batch_id, slot))
    return embed, card_file(card), view


class TenPullSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"tdc:ten:(?P<b>[A-Z0-9]{6})"):
    def __init__(self, batch_id: str, options=None):
        super().__init__(discord.ui.Select(custom_id=f"tdc:ten:{batch_id}", placeholder="Browse the 10 cards",
                                           options=options or [discord.SelectOption(label="…")]))
        self.batch_id = batch_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["b"])

    async def callback(self, interaction: discord.Interaction):
        if store.get_batch(self.batch_id) is None:
            await interaction.response.send_message("This 10-pull no longer exists.", ephemeral=True)
            return
        values = (interaction.data or {}).get("values") or ["0"]
        slot = int(values[0])
        store.set_shown_slot(self.batch_id, slot)
        embed, file, view = tenpull_payload(self.batch_id, slot)
        await interaction.response.edit_message(embed=embed, attachments=[file], view=view)


class TenPullClaimButton(discord.ui.DynamicItem[discord.ui.Button],
                         template=r"tdc:tenclaim:(?P<b>[A-Z0-9]{6}):(?P<slot>\d+)"):
    def __init__(self, batch_id: str, slot: int):
        super().__init__(discord.ui.Button(label=f"Claim #{slot + 1}", emoji="🎴", style=discord.ButtonStyle.success,
                                           custom_id=f"tdc:tenclaim:{batch_id}:{slot}"))
        self.batch_id, self.slot = batch_id, slot

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["b"], int(match["slot"]))

    async def callback(self, interaction: discord.Interaction):
        drops = store.batch_drops(self.batch_id)
        if not 0 <= self.slot < len(drops):
            await interaction.response.send_message("This 10-pull no longer exists.", ephemeral=True)
            return
        drop = drops[self.slot]
        now = time.time()
        if locked := lockout_text(interaction.user.id, now):
            await interaction.response.send_message(locked, ephemeral=True)
            return
        result = store.claim_drop(drop["pull_id"], interaction.user.id, now)
        if result in ("ok", "expired"):
            store.set_shown_slot(self.batch_id, self.slot)
            embed, file, view = tenpull_payload(self.batch_id, self.slot, now)
            await interaction.response.edit_message(embed=embed, attachments=[file], view=view)
            if result == "ok":
                await announce_bonuses(interaction, interaction.user.id)
        elif result == "reserved":
            await interaction.response.send_message(
                f"🔒 <@{drop['puller_id']}> gets first pick. You can claim one once they do, "
                f"or <t:{int(drop['open_at'])}:R>.", ephemeral=True)
        elif result == "one_each":
            await interaction.response.send_message("You already took a card from this 10-pull. One each!",
                                                    ephemeral=True)
        else:
            await interaction.response.send_message("Too slow! That one's already gone.", ephemeral=True)


# --- Collection viewer ----------------------------------------------------------------

def _sorted_owned(user_id: int):
    rows = store.owned_by(user_id)  # newest first
    return sorted(rows, key=lambda r: -gacha.RANK[CARDS_BY_ID[r["card_id"]].rarity])  # stable: rarity, then newest


def collection_payload(owner: discord.abc.User, viewer_id: int, page: int = 0, selected_uid: str | None = None):
    """Returns (embed, file or None, view or None) for the gachapon-style collection viewer."""
    rows = _sorted_owned(owner.id)
    if not rows:
        return notice(f"**{owner.display_name}** doesn't have any Tap Dance Cities yet. "
                      f"Type `{config.name(config.TRIGGER_PULL)}` to pull one!\n"
                      f"{carats(store.get_carats(owner.id))}"), None, None

    index = next((i for i, r in enumerate(rows) if r["uid"] == selected_uid), None)
    pages = math.ceil(len(rows) / PAGE_SIZE)
    page = index // PAGE_SIZE if index is not None else max(0, min(page, pages - 1))
    chunk = rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    selected = rows[index] if index is not None else chunk[0]
    card = CARDS_BY_ID[selected["card_id"]]

    unique = {r["card_id"] for r in rows}
    progress = []
    for k in reversed(list(gacha.RANK)):
        have = sum(1 for c in CARDS[k] if c.id in unique)
        done = " ✅" if have == len(CARDS[k]) else ""
        progress.append(f"{gacha.RARITY_INFO[k]['emoji']} {k} **{have}/{len(CARDS[k])}**{done}")
    progress.append(f"📖 All **{len(unique)}/{len(CARDS_BY_ID)}**")

    embed = discord.Embed(title=card_title(card, selected["modifier"]), color=card_color(card, selected["modifier"]),
                          description=(f"{carats(store.get_carats(owner.id))} · **{len(rows)}** cards owned\n"
                                       + " · ".join(progress)))
    castle = " 🏰" if store.get_effect(owner.id, "castle") else ""
    embed.set_author(name=f"{owner.display_name}'s Tap Dance Cities{castle}", icon_url=owner.display_avatar.url)
    embed.set_image(url=f"attachment://{card.file}")
    if selected["nickname"]:
        embed.description = f"🏷️ **“{selected['nickname']}”**\n" + embed.description
    embed.add_field(name="Card ID", value=f"`{selected['uid']}`")
    embed.add_field(name="Obtained", value=f"<t:{int(selected['obtained_at'])}:D>")
    embed.add_field(name="Copies", value=f"×{store.count_copies(owner.id, card.id)}")
    active = active_effects_text(owner.id)
    if active:
        embed.add_field(name="Active boosts", value=active, inline=False)
    footer = f"{config.name(config.TRIGGER_TRADE)} {selected['uid']} @user to give this one away"
    if pages > 1:
        footer = f"Page {page + 1}/{pages} · " + footer
    embed.set_footer(text=footer)

    options = [
        discord.SelectOption(
            label=(f"“{r['nickname']}” " if r["nickname"] else "") + CARDS_BY_ID[r["card_id"]].name[:80],
            value=r["uid"],
            description=f"{CARDS_BY_ID[r['card_id']].rarity}{mod_label(r['modifier'])} · {r['uid']}",
            emoji=gacha.RARITY_INFO[CARDS_BY_ID[r["card_id"]].rarity]["emoji"],
            default=r["uid"] == selected["uid"],
        )
        for r in chunk
    ]
    view = discord.ui.View(timeout=None)
    view.add_item(CollectionSelect(owner.id, viewer_id, page, options))
    if pages > 1:
        view.add_item(PageButton(owner.id, viewer_id, max(page - 1, 0), "◀", disabled=page == 0))
        view.add_item(PageButton(owner.id, viewer_id, min(page + 1, pages - 1), "▶", disabled=page == pages - 1))
    return embed, card_file(card), view


async def _refresh_collection(interaction: discord.Interaction, owner_id: int, viewer_id: int,
                              page: int, selected_uid: str | None):
    if interaction.user.id != viewer_id:
        await interaction.response.send_message(
            f"This viewer belongs to <@{viewer_id}>. Type `{config.name(config.TRIGGER_COLLECTION)}` to open your own.",
            ephemeral=True)
        return
    owner = await fetch_user(interaction.client, owner_id)
    embed, file, view = collection_payload(owner, viewer_id, page, selected_uid)
    await interaction.response.edit_message(embed=embed, attachments=[file] if file else [], view=view)


class CollectionSelect(discord.ui.DynamicItem[discord.ui.Select],
                       template=r"tdc:col:(?P<owner>\d+):(?P<viewer>\d+):(?P<page>\d+)"):
    def __init__(self, owner_id: int, viewer_id: int, page: int, options=None):
        super().__init__(discord.ui.Select(
            custom_id=f"tdc:col:{owner_id}:{viewer_id}:{page}",
            placeholder="Pick a Tap Dance City to view",
            options=options or [discord.SelectOption(label="…")],
        ))
        self.owner_id, self.viewer_id, self.page = owner_id, viewer_id, page

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["owner"]), int(match["viewer"]), int(match["page"]))

    async def callback(self, interaction: discord.Interaction):
        values = (interaction.data or {}).get("values") or [None]
        await _refresh_collection(interaction, self.owner_id, self.viewer_id, self.page, values[0])


class PageButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"tdc:colpg:(?P<owner>\d+):(?P<viewer>\d+):(?P<page>\d+)"):
    def __init__(self, owner_id: int, viewer_id: int, page: int, label: str = "·", disabled: bool = False):
        super().__init__(discord.ui.Button(label=label, disabled=disabled, style=discord.ButtonStyle.secondary,
                                           custom_id=f"tdc:colpg:{owner_id}:{viewer_id}:{page}"))
        self.owner_id, self.viewer_id, self.page = owner_id, viewer_id, page

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["owner"]), int(match["viewer"]), int(match["page"]))

    async def callback(self, interaction: discord.Interaction):
        await _refresh_collection(interaction, self.owner_id, self.viewer_id, self.page, None)


# --- Trades ------------------------------------------------------------------------------

TRADE_OUTCOMES = {
    "accepted": "✅ <@{to}> accepted! **{name}** (`{uid}`) now belongs to <@{to}>.",
    "declined": "❌ <@{to}> declined the offer.",
    "cancelled": "🚫 <@{frm}> cancelled the offer.",
    "void": "🚫 Offer cancelled: <@{frm}> no longer owns `{uid}`.",
    "expired": "⌛ The offer expired.",
}


def trade_embed(trade) -> discord.Embed:
    card = CARDS_BY_ID[trade["card_id"]]
    owned = store.get_owned(trade["uid"])
    modifier = owned["modifier"] if owned else None
    fmt = dict(to=trade["to_id"], frm=trade["from_id"], name=card.name, uid=trade["uid"])
    offer = "🎁 <@{frm}> wants to give <@{to}> **{name}** (`{uid}`).".format(**fmt)
    if trade["status"] == "pending":
        text = offer + f"\n<@{trade['to_id']}>, accept or decline. The offer expires <t:{int(trade['expires_at'])}:R>."
        color = card_color(card, modifier)
    else:
        text = offer + "\n" + TRADE_OUTCOMES[trade["status"]].format(**fmt)
        color = 0x3BA55D if trade["status"] == "accepted" else GRAY
    embed = discord.Embed(title=f"Trade offer · {card_title(card, modifier)}", description=text, color=color)
    embed.set_thumbnail(url=f"attachment://{card.file}")
    return embed


def trade_view(trade) -> discord.ui.View | None:
    if trade["status"] != "pending":
        return None
    view = discord.ui.View(timeout=None)
    for action in ("accept", "decline", "cancel"):
        view.add_item(TradeButton(trade["trade_id"], action))
    return view


class TradeButton(discord.ui.DynamicItem[discord.ui.Button],
                  template=r"tdc:trade:(?P<action>accept|decline|cancel):(?P<id>\d+)"):
    STYLES = {
        "accept": ("Accept", discord.ButtonStyle.success),
        "decline": ("Decline", discord.ButtonStyle.danger),
        "cancel": ("Cancel offer", discord.ButtonStyle.secondary),
    }

    def __init__(self, trade_id: int, action: str):
        label, style = self.STYLES[action]
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"tdc:trade:{action}:{trade_id}"))
        self.trade_id, self.action = trade_id, action

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["id"]), match["action"])

    async def callback(self, interaction: discord.Interaction):
        result = store.resolve_trade(self.trade_id, interaction.user.id, self.action, time.time())
        trade = store.get_trade(self.trade_id)
        if result in ("ok", "expired", "void"):
            await interaction.response.edit_message(embed=trade_embed(trade), view=None)
            if result == "ok" and trade["status"] == "accepted":
                await announce_bonuses(interaction, trade["to_id"])
        elif result == "not_yours":
            who = "the sender" if self.action == "cancel" else f"<@{trade['to_id']}>"
            await interaction.response.send_message(f"Only {who} can do that.", ephemeral=True)
        else:
            await interaction.response.send_message("This offer is already closed.", ephemeral=True)


# --- Recycling ------------------------------------------------------------------------------

def recycle_payload(owned, now: float | None = None):
    """Confirm screen for recycling one owned copy. Returns (embed, file, view)."""
    now = time.time() if now is None else now
    card = CARDS_BY_ID[owned["card_id"]]
    college = effects.recycle_multiplier(owned["owner_id"], now)
    value = round(gacha.recycle_value(card, owned["modifier"]) * college)
    expires = int(now + config.RECYCLE_CONFIRM_SECONDS)
    copies = store.count_copies(owned["owner_id"], card.id)
    warn = ("\n⚠️ **This is your only copy**, so it will leave your collection count."
            if copies == 1 else f"\nYou have ×{copies}, so you'll keep ×{copies - 1}.")
    mult = config.RECYCLE_FINISH_MULTIPLIER.get(owned["modifier"])
    breakdown = (f"{config.RECYCLE_VALUES.get(card.rarity, 0)} ({card.rarity}) × {mult:g} "
                 f"({gacha.MODIFIERS[owned['modifier']]['label']})" if mult else f"{card.rarity} value")
    if college > 1:
        breakdown += f" × {college:g} (🎓 Tap's College Funding)"
    embed = discord.Embed(
        title=f"♻️ Recycle {card_title(card, owned['modifier'])}?",
        color=card_color(card, owned["modifier"]),
        description=(f"`{owned['uid']}` will be **destroyed forever** for {carats(value)}.\n"
                     f"-# {breakdown}{warn}\n\nConfirm <t:{expires}:R>, or it'll cancel itself."),
    )
    embed.set_thumbnail(url=f"attachment://{card.file}")
    view = discord.ui.View(timeout=None)
    view.add_item(RecycleButton("confirm", owned["uid"], owned["owner_id"], expires))
    view.add_item(RecycleButton("cancel", owned["uid"], owned["owner_id"], expires))
    return embed, card_file(card), view


class RecycleButton(discord.ui.DynamicItem[discord.ui.Button],
                    template=r"tdc:rec:(?P<action>confirm|cancel):(?P<uid>TDC-[A-Z0-9]{4}):(?P<owner>\d+):(?P<exp>\d+)"):
    def __init__(self, action: str, uid: str, owner_id: int, expires: int):
        confirm = action == "confirm"
        super().__init__(discord.ui.Button(
            label="Recycle" if confirm else "Keep it", emoji="♻️" if confirm else "✋",
            style=discord.ButtonStyle.danger if confirm else discord.ButtonStyle.secondary,
            custom_id=f"tdc:rec:{action}:{uid}:{owner_id}:{expires}"))
        self.action, self.uid, self.owner_id, self.expires = action, uid, owner_id, expires

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["action"], match["uid"], int(match["owner"]), int(match["exp"]))

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("This isn't your card to recycle.", ephemeral=True)
            return
        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else notice("")
        now = time.time()
        if self.action == "cancel" or now > self.expires:
            embed.description = ("✋ Kept it. Nothing was recycled." if self.action == "cancel"
                                 else "⌛ Timed out. Nothing was recycled.")
            embed.color = GRAY
            await interaction.response.edit_message(embed=embed, view=None)
            return
        owned = store.get_owned(self.uid)
        if owned is None or owned["owner_id"] != self.owner_id:
            embed.description, embed.color = f"`{self.uid}` isn't in your collection anymore.", GRAY
            await interaction.response.edit_message(embed=embed, view=None)
            return
        value = round(gacha.recycle_value(CARDS_BY_ID[owned["card_id"]], owned["modifier"])
                      * effects.recycle_multiplier(self.owner_id, now))
        result, balance = store.recycle(self.uid, self.owner_id, value, now)
        if result == "in_trade":
            await interaction.response.send_message(
                f"`{self.uid}` is in a pending trade. Cancel the trade first.", ephemeral=True)
            return
        if result != "ok":
            embed.description, embed.color = f"`{self.uid}` isn't in your collection anymore.", GRAY
            await interaction.response.edit_message(embed=embed, view=None)
            return
        embed.title = embed.title.replace("♻️ Recycle", "♻️ Recycled").rstrip("?")
        embed.description = f"`{self.uid}` is gone. **+{value:,}** {config.CARAT_EMOJI}\nBalance: {carats(balance)}"
        await interaction.response.edit_message(embed=embed, view=None)


# --- Recycling duplicates ---------------------------------------------------------------------

KEEP_NICK, KEEP_FINISH = 1, 2          # settings bitmask; tiers use the bits after these
TIER_BIT = {k: 4 << i for i, k in enumerate(gacha.RARITY_KEYS)}


def dupe_plan(owner_id: int, flags: int, now: float | None = None):
    """Which copies taprecycledupe would sell. Keeps the best copy of every card (nicknamed, then
    best finish, then oldest). Returns [(owned row, carats)] best value first."""
    now = time.time() if now is None else now
    mult = effects.recycle_multiplier(owner_id, now)
    by_card = {}
    for r in store.owned_by(owner_id):
        by_card.setdefault(r["card_id"], []).append(r)
    plan = []
    for card_id, copies in by_card.items():
        card = CARDS_BY_ID[card_id]
        if flags & TIER_BIT[card.rarity]:
            continue
        copies.sort(key=lambda c: (c["nickname"] is None, -gacha.FINISH_ORDER.index(c["modifier"]), c["obtained_at"]))
        for c in copies[1:]:  # copies[0] is the one you keep
            if flags & KEEP_NICK and c["nickname"]:
                continue
            if flags & KEEP_FINISH and c["modifier"]:
                continue
            if store.in_pending_trade(c["uid"], now):
                continue
            plan.append((c, round(gacha.recycle_value(card, c["modifier"]) * mult)))
    plan.sort(key=lambda p: (-p[1], p[0]["uid"]))
    return plan


def dupes_payload(owner_id: int, flags: int = 0, now: float | None = None):
    now = time.time() if now is None else now
    plan = dupe_plan(owner_id, flags, now)
    total = sum(v for _, v in plan)
    exp = int(now + config.RECYCLE_DUPES_CONFIRM_SECONDS)

    counts = {}
    for c, v in plan:
        rarity = CARDS_BY_ID[c["card_id"]].rarity
        n, s = counts.get(rarity, (0, 0))
        counts[rarity] = (n + 1, s + v)
    lines = []
    if plan:
        lines.append(f"Sells **{len(plan)}** duplicate{'s' if len(plan) != 1 else ''} for {carats(total)}. "
                     f"Your best copy of every card is kept.")
        lines.append(" · ".join(f"{gacha.RARITY_INFO[k]['emoji']} {k} ×{counts[k][0]} ({counts[k][1]:,})"
                                for k in reversed(gacha.RARITY_KEYS) if k in counts))
        lines.append("")
        for c, v in plan[:12]:
            card = CARDS_BY_ID[c["card_id"]]
            nick = f" “{c['nickname']}”" if c["nickname"] else ""
            lines.append(f"`{c['uid']}` {gacha.RARITY_INFO[card.rarity]['emoji']}{mod_emoji(c['modifier'])} "
                         f"{card.name}{nick} · {v:,}")
        if len(plan) > 12:
            lines.append(f"-# …and {len(plan) - 12} more")
    else:
        lines.append("Nothing to recycle with these settings. Every card you own is either your only copy or protected.")
    if effects.recycle_multiplier(owner_id, now) > 1:
        lines.append("🎓 Tap's College Funding is doubling these payouts!")
    protected = [name for bit, name in ((KEEP_NICK, "nicknamed"), (KEEP_FINISH, "finishes")) if flags & bit]
    protected += [k for k in gacha.RARITY_KEYS if flags & TIER_BIT[k]]
    lines += ["", f"🛡️ Protected: **{', '.join(protected) or 'nothing'}** · confirm <t:{exp}:R>"]

    embed = discord.Embed(title="♻️ Recycle duplicates", description="\n".join(lines)[:4096],
                          color=0x3BA55D if plan else GRAY)
    view = discord.ui.View(timeout=None)
    view.add_item(DupeTierSelect(owner_id, flags, exp))
    view.add_item(DupeButton("nick", owner_id, flags, exp))
    view.add_item(DupeButton("fin", owner_id, flags, exp))
    view.add_item(DupeButton("go", owner_id, flags, exp, disabled=not plan))
    view.add_item(DupeButton("no", owner_id, flags, exp))
    return embed, view


async def _dupe_guard(interaction: discord.Interaction, owner_id: int, exp: int) -> bool:
    if interaction.user.id != owner_id:
        await interaction.response.send_message("These aren't your cards to recycle.", ephemeral=True)
        return False
    if time.time() > exp:
        await interaction.response.edit_message(embed=notice("⌛ Timed out. Nothing was recycled."), view=None)
        return False
    return True


class DupeButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"tdc:rd:(?P<act>nick|fin|go|no):(?P<owner>\d+):(?P<flags>\d+):(?P<exp>\d+)"):
    def __init__(self, act: str, owner_id: int, flags: int, exp: int, disabled: bool = False):
        if act in ("nick", "fin"):
            on = bool(flags & (KEEP_NICK if act == "nick" else KEEP_FINISH))
            label = ("Keep nicknamed" if act == "nick" else "Keep finishes") + (": ON" if on else ": off")
            style, emoji = (discord.ButtonStyle.success if on else discord.ButtonStyle.secondary), ("🏷️" if act == "nick" else "✨")
        elif act == "go":
            label, style, emoji = "Recycle them", discord.ButtonStyle.danger, "♻️"
        else:
            label, style, emoji = "Cancel", discord.ButtonStyle.secondary, "✋"
        super().__init__(discord.ui.Button(label=label, style=style, emoji=emoji, disabled=disabled,
                                           custom_id=f"tdc:rd:{act}:{owner_id}:{flags}:{exp}"))
        self.act, self.owner_id, self.flags, self.exp = act, owner_id, flags, exp

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["act"], int(match["owner"]), int(match["flags"]), int(match["exp"]))

    async def callback(self, interaction: discord.Interaction):
        if not await _dupe_guard(interaction, self.owner_id, self.exp):
            return
        if self.act == "no":
            await interaction.response.edit_message(embed=notice("✋ Cancelled. Nothing was recycled."), view=None)
            return
        if self.act in ("nick", "fin"):
            flags = self.flags ^ (KEEP_NICK if self.act == "nick" else KEEP_FINISH)
            embed, view = dupes_payload(self.owner_id, flags)
            await interaction.response.edit_message(embed=embed, view=view)
            return
        now = time.time()
        plan = dupe_plan(self.owner_id, self.flags, now)  # recomputed, so it matches what you own right now
        done, paid, balance = store.recycle_many(self.owner_id, [(c["uid"], v) for c, v in plan], now)
        embed = discord.Embed(
            title="♻️ Duplicates recycled",
            color=0x3BA55D,
            description=(f"Recycled **{done}** duplicate{'s' if done != 1 else ''} for **+{paid:,}** "
                         f"{config.CARAT_EMOJI}\nBalance: {carats(balance)}"),
        )
        await interaction.response.edit_message(embed=embed, view=None)


class DupeTierSelect(discord.ui.DynamicItem[discord.ui.Select],
                     template=r"tdc:rdt:(?P<owner>\d+):(?P<flags>\d+):(?P<exp>\d+)"):
    def __init__(self, owner_id: int, flags: int, exp: int):
        options = [discord.SelectOption(label=f"Protect {k}", value=k, emoji=gacha.RARITY_INFO[k]["emoji"],
                                        default=bool(flags & TIER_BIT[k]))
                   for k in reversed(gacha.RARITY_KEYS)]
        super().__init__(discord.ui.Select(custom_id=f"tdc:rdt:{owner_id}:{flags}:{exp}", options=options,
                                           min_values=0, max_values=len(options),
                                           placeholder="🛡️ Protect tiers (none)"))
        self.owner_id, self.flags, self.exp = owner_id, flags, exp

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(int(match["owner"]), int(match["flags"]), int(match["exp"]))

    async def callback(self, interaction: discord.Interaction):
        if not await _dupe_guard(interaction, self.owner_id, self.exp):
            return
        chosen = set((interaction.data or {}).get("values") or [])
        flags = self.flags & (KEEP_NICK | KEEP_FINISH)
        for k in chosen:
            if k in TIER_BIT:
                flags |= TIER_BIT[k]
        embed, view = dupes_payload(self.owner_id, flags)
        await interaction.response.edit_message(embed=embed, view=view)


# --- Banners ------------------------------------------------------------------------------

def banner_payload(viewer_id: int, now: float | None = None):
    """Returns (embeds, files, view): a header plus one embed (with art) per banner."""
    now = time.time() if now is None else now
    todays = banners.todays(now)
    mine = store.get_banner_slot(viewer_id)
    pct = f"{config.BANNER_FEATURED_CHANCE:.0%}"
    header = discord.Embed(
        title="🎌 Today's banners",
        color=NEUTRAL,
        description=(
            f"Join one and every pull of its rarity is a **{pct}** coin flip for the featured card "
            f"(otherwise one of the other cards of that rarity), plus a small rate boost for that rarity.\n"
            f"New banners <t:{int(banners.next_reset(now))}:R>. Your pick stays on its slot when they change.\n\n"
            f"<@{viewer_id}>: " + (f"on **{banners.short_name(todays[mine])}** (`{mine}`)" if mine in todays
                                   else "not on a banner") +
            f"\nJoin: `{config.name(config.TRIGGER_BANNER)} <name, initials or slot>` · "
            f"leave: `{config.name(config.TRIGGER_BANNER)} cancel`"
        ),
    )
    embeds, files = [header], []
    for slot, card in todays.items():
        cfg = banners.SLOTS[slot]
        base = gacha.RARITY_INFO[cfg["rarity"]]["weight"]
        e = discord.Embed(
            title=f"{gacha.RARITY_INFO[card.rarity]['emoji']} {cfg['rarity']} banner · {banners.short_name(card)}",
            color=gacha.RARITY_INFO[card.rarity]["color"],
            description=(f"Slot `{slot}` · shortcut `{banners.initials(banners.short_name(card))}`\n"
                         f"{cfg['rarity']} rate {base:g}% → **{base + cfg['boost']:g}%** · "
                         f"{pct} featured on {cfg['rarity']} pulls"
                         + ("\n✅ **You're on this banner**" if slot == mine else "")),
        )
        e.set_image(url=f"attachment://{card.file}")
        embeds.append(e)
        files.append(card_file(card))
    view = discord.ui.View(timeout=None)
    for slot, card in todays.items():
        view.add_item(BannerButton(slot, f"Join: {banners.short_name(card)}"[:80]))
    view.add_item(BannerButton("cancel", "Leave banner"))
    return embeds, files, view


def banner_joined_text(slot: str | None, now: float | None = None) -> str:
    if slot is None:
        return "🎌 You left your banner. Pulls are back to normal rates."
    card = banners.todays(now)[slot]
    cfg = banners.SLOTS[slot]
    return (f"🎌 You're on the **{cfg['rarity']} banner: {banners.short_name(card)}** (`{slot}`). "
            f"Every {cfg['rarity']} you pull has a {config.BANNER_FEATURED_CHANCE:.0%} chance to be her, "
            f"and your {cfg['rarity']} rate is up {cfg['boost']:g}%. "
            f"When banners change at midnight you stay on `{slot}`.")


class BannerButton(discord.ui.DynamicItem[discord.ui.Button], template=r"tdc:banner:(?P<slot>[a-z0-9]+)"):
    def __init__(self, slot: str, label: str = "Join"):
        style = discord.ButtonStyle.secondary if slot == "cancel" else discord.ButtonStyle.primary
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"tdc:banner:{slot}"))
        self.slot = slot

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["slot"])

    async def callback(self, interaction: discord.Interaction):
        slot = None if self.slot == "cancel" else self.slot
        if slot is not None and slot not in banners.SLOTS:
            await interaction.response.send_message("That banner doesn't exist anymore.", ephemeral=True)
            return
        store.set_banner_slot(interaction.user.id, slot)
        await interaction.response.send_message(embed=notice(banner_joined_text(slot), 0x5865F2), ephemeral=True)


# --- Leaderboards ----------------------------------------------------------------------------

MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
LB_SIZE = 10


def leaderboard_payload(board: str, guild_id: int | None, viewer_id: int):
    rows = leaderboard.rank(board, guild_id)
    castles = store.users_with_effect("castle", time.time())
    badge = lambda uid: " 🏰" if uid in castles else ""  # noqa: E731
    lines = [f"{MEDALS.get(place, f'`#{place}`')} <@{uid}>{badge(uid)} · {text}" for place, uid, text in rows[:LB_SIZE]]
    if not lines:
        lines = ["Nobody here has any Carats yet." if board == "carats" else "Nobody here owns any cards yet."]
    mine = next((r for r in rows if r[1] == viewer_id), None)
    if mine and mine not in rows[:LB_SIZE]:
        lines += ["", f"You: `#{mine[0]}` · {mine[2]}"]
    if board == "completion":
        lines += ["", "-# Ranked by unique cards. Full sets tie, then the next set (duplicates) decides."]
    embed = discord.Embed(title=f"🏆 Leaderboard · {leaderboard.BOARDS[board]}", description="\n".join(lines),
                          color=0xF2B93B)
    embed.set_footer(text="Players who've used the bot in this server" if guild_id else "All players")
    view = discord.ui.View(timeout=None)
    for key, label in leaderboard.BOARDS.items():
        view.add_item(LeaderboardButton(key, guild_id or 0, label, current=key == board))
    return embed, view


class LeaderboardButton(discord.ui.DynamicItem[discord.ui.Button],
                        template=r"tdc:lb:(?P<board>[a-z]+):(?P<guild>\d+)"):
    def __init__(self, board: str, guild_id: int, label: str = "·", current: bool = False):
        super().__init__(discord.ui.Button(
            label=label, custom_id=f"tdc:lb:{board}:{guild_id}", disabled=current,
            style=discord.ButtonStyle.primary if current else discord.ButtonStyle.secondary))
        self.board, self.guild_id = board, guild_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["board"], int(match["guild"]))

    async def callback(self, interaction: discord.Interaction):
        if self.board not in leaderboard.BOARDS:
            self.board = "completion"
        embed, view = leaderboard_payload(self.board, self.guild_id or None, interaction.user.id)
        await interaction.response.edit_message(embed=embed, view=view)



DYNAMIC_ITEMS = (ClaimButton, PassButton, CollectionSelect, PageButton, TradeButton,
                 TenPullSelect, TenPullClaimButton, BannerButton, LeaderboardButton,
                 RecycleButton, DupeButton, DupeTierSelect)
