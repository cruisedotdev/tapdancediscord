"""Embeds and interactive components (buttons and the collection dropdown).

The components are DynamicItems: their state is packed into the custom_id, so
buttons on old messages keep working after the bot restarts.
"""
import json
import math
import time

import discord

import config
import gacha
from core import CARDS_BY_ID, store

GRAY = 0x4E5058
NEUTRAL = 0x2B2D31
PAGE_SIZE = 25  # Discord's max options per dropdown


def card_title(card: gacha.Card) -> str:
    info = gacha.RARITY_INFO[card.rarity]
    return f"{info['emoji']} {card.rarity} {info['stars']}  {card.name}"


def card_file(card: gacha.Card) -> discord.File:
    return discord.File(card.path, filename=card.file)


def pity_line(pity: dict[str, int]) -> str:
    return " · ".join(f"{tier} {pity.get(tier, 0)}/{n}" for tier, n in config.PITY.items())


def notice(text: str, color=GRAY) -> discord.Embed:
    return discord.Embed(description=text, color=color)


async def fetch_user(client: discord.Client, user_id: int) -> discord.User:
    return client.get_user(user_id) or await client.fetch_user(user_id)


# --- Pulls ------------------------------------------------------------------------

def pull_embed(drop, now: float | None = None, new_copy: bool = False) -> discord.Embed:
    now = time.time() if now is None else now
    card = CARDS_BY_ID[drop["card_id"]]
    puller, status = drop["puller_id"], drop["status"]
    opens, expires = int(drop["open_at"]), int(drop["expires_at"])

    lines = [f"<@{puller}> pulled a Tap Dance City!"]
    if drop["forced_by"]:
        lines.append(f"🎯 **{drop['forced_by']} pity triggered!**")
    if status == "pending" and now < drop["open_at"]:
        lines.append(f"🔒 Reserved for <@{puller}>. Anyone can grab her <t:{opens}:R>; she leaves <t:{expires}:R>.")
    elif status == "pending":
        lines.append(f"🏴‍☠️ **Up for grabs!** Anyone can claim her. She leaves <t:{expires}:R>.")
    elif status == "claimed":
        who = drop["claimed_by"]
        verb = "✅ Claimed" if who == puller else "🏴‍☠️ Sniped"
        lines.append(f"{verb} by <@{who}> · ID `{drop['pull_id']}`" + (" · ✨ **NEW!**" if new_copy else ""))
    else:
        lines.append("💨 Nobody claimed her, so she wandered off.")

    color = GRAY if status == "expired" else gacha.RARITY_INFO[card.rarity]["color"]
    embed = discord.Embed(title=card_title(card), description="\n".join(lines), color=color)
    embed.set_image(url=f"attachment://{card.file}")
    embed.add_field(name="Pity", value=pity_line(json.loads(drop["pity_json"])))
    embed.add_field(name="Next pull", value=f"<t:{int(drop['created_at'] + config.COOLDOWN_SECONDS)}:R>")
    embed.set_footer(text=f"{config.TRIGGER_PULL} to pull · {config.TRIGGER_COLLECTION[0]} to view your collection")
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
        result = store.claim_drop(self.pull_id, interaction.user.id, now)
        drop = store.get_drop(self.pull_id)
        if result == "ok":
            new = store.count_copies(interaction.user.id, drop["card_id"]) == 1
            await interaction.response.edit_message(embed=pull_embed(drop, now, new_copy=new), view=None)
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
            status = f"✅ <@{d['claimed_by']}>"
        elif d["status"] == "expired" or now >= d["expires_at"]:
            status = "💨 gone"
        else:
            status = "🎴 open"
        pity = " 🎯" if d["forced_by"] else ""
        lines.append(f"{mark} `{d['slot'] + 1:>2}` {gacha.RARITY_INFO[c.rarity]['emoji']} **{c.rarity}** {c.name}{pity} · {status}")

    gone = shown["status"] == "expired" or (shown["status"] == "pending" and now >= shown["expires_at"])
    embed = discord.Embed(title=f"#{slot + 1} · {card_title(card)}", description="\n".join(lines),
                          color=GRAY if gone else gacha.RARITY_INFO[card.rarity]["color"])
    embed.set_image(url=f"attachment://{card.file}")
    if shown["status"] == "claimed":
        embed.add_field(name="This card", value=f"✅ Claimed by <@{shown['claimed_by']}> · `{shown['pull_id']}`")
    elif gone:
        embed.add_field(name="This card", value="💨 Nobody claimed her")
    embed.add_field(name="Pity", value=pity_line(json.loads(batch["pity_json"])))
    embed.add_field(name="Next 10-pull", value=f"<t:{int(batch['created_at'] + config.TENPULL_COOLDOWN_SECONDS)}:R>")
    embed.set_footer(text="Pick a card from the menu, then press Claim · one card per person")

    options = []
    for d in drops:
        c = CARDS_BY_ID[d["card_id"]]
        state = ("claimed" if d["status"] == "claimed"
                 else "gone" if d["status"] == "expired" or now >= d["expires_at"] else "up for grabs")
        options.append(discord.SelectOption(
            label=f"#{d['slot'] + 1} {c.name}"[:100], value=str(d["slot"]),
            description=f"{c.rarity} · {state}", emoji=gacha.RARITY_INFO[c.rarity]["emoji"],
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
        result = store.claim_drop(drop["pull_id"], interaction.user.id, now)
        if result in ("ok", "expired"):
            store.set_shown_slot(self.batch_id, self.slot)
            embed, file, view = tenpull_payload(self.batch_id, self.slot, now)
            await interaction.response.edit_message(embed=embed, attachments=[file], view=view)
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
                      f"Type `{config.TRIGGER_PULL}` to pull one!"), None, None

    index = next((i for i, r in enumerate(rows) if r["uid"] == selected_uid), None)
    pages = math.ceil(len(rows) / PAGE_SIZE)
    page = index // PAGE_SIZE if index is not None else max(0, min(page, pages - 1))
    chunk = rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    selected = rows[index] if index is not None else chunk[0]
    card = CARDS_BY_ID[selected["card_id"]]

    by_rarity = {}
    for r in rows:
        rarity = CARDS_BY_ID[r["card_id"]].rarity
        by_rarity[rarity] = by_rarity.get(rarity, 0) + 1
    summary = " · ".join(f"{gacha.RARITY_INFO[k]['emoji']} {by_rarity[k]}"
                         for k in reversed(list(gacha.RANK)) if k in by_rarity)

    embed = discord.Embed(title=card_title(card), color=gacha.RARITY_INFO[card.rarity]["color"],
                          description=f"**{len(rows)}** owned · {summary}")
    embed.set_author(name=f"{owner.display_name}'s Tap Dance Cities", icon_url=owner.display_avatar.url)
    embed.set_image(url=f"attachment://{card.file}")
    embed.add_field(name="Card ID", value=f"`{selected['uid']}`")
    embed.add_field(name="Obtained", value=f"<t:{int(selected['obtained_at'])}:D>")
    embed.add_field(name="Copies", value=f"×{store.count_copies(owner.id, card.id)}")
    footer = f"{config.TRIGGER_TRADE} {selected['uid']} @user to give this one away"
    if pages > 1:
        footer = f"Page {page + 1}/{pages} · " + footer
    embed.set_footer(text=footer)

    options = [
        discord.SelectOption(
            label=CARDS_BY_ID[r["card_id"]].name[:100],
            value=r["uid"],
            description=f"{CARDS_BY_ID[r['card_id']].rarity} · {r['uid']}",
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
            f"This viewer belongs to <@{viewer_id}>. Type `{config.TRIGGER_COLLECTION[0]}` to open your own.",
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
    fmt = dict(to=trade["to_id"], frm=trade["from_id"], name=card.name, uid=trade["uid"])
    offer = "🎁 <@{frm}> wants to give <@{to}> **{name}** (`{uid}`).".format(**fmt)
    if trade["status"] == "pending":
        text = offer + f"\n<@{trade['to_id']}>, accept or decline. The offer expires <t:{int(trade['expires_at'])}:R>."
        color = gacha.RARITY_INFO[card.rarity]["color"]
    else:
        text = offer + "\n" + TRADE_OUTCOMES[trade["status"]].format(**fmt)
        color = 0x3BA55D if trade["status"] == "accepted" else GRAY
    embed = discord.Embed(title=f"Trade offer · {card_title(card)}", description=text, color=color)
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
        elif result == "not_yours":
            who = "the sender" if self.action == "cancel" else f"<@{trade['to_id']}>"
            await interaction.response.send_message(f"Only {who} can do that.", ephemeral=True)
        else:
            await interaction.response.send_message("This offer is already closed.", ephemeral=True)


DYNAMIC_ITEMS = (ClaimButton, PassButton, CollectionSelect, PageButton, TradeButton,
                 TenPullSelect, TenPullClaimButton)
