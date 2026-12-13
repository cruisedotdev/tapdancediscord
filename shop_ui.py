"""Shop screens. The shop itself is public; everything you pick and buy is answered privately
(ephemeral), so nobody sees what you bought or who you targeted."""
import time

import discord

import banners
import config
import effects
import gacha
import pulls
import shop
import ui
from core import CARDS, CARDS_BY_ID, store

SHOP_COLOR = 0x2ECC71
CATEGORIES = ["Cooldowns", "Pulls & luck", "Finishes & cards", "Fun", "Prestige"]


def price_text(key: str, pct: int = 0) -> str:
    item = shop.ITEMS[key]
    if key == "upgrade":
        return " / ".join(str(shop.discounted(p, pct)) for p in shop.UPGRADE_PRICES.values())
    if pct:
        return f"~~{item['price']:,}~~ **{shop.discounted(item['price'], pct):,}**"
    return f"{item['price']:,}"


def shop_payload(viewer_id: int, now: float | None = None):
    now = time.time() if now is None else now
    main = discord.Embed(
        title="🛒 Tap Dance City Shop",
        color=SHOP_COLOR,
        description=(f"Prices in {config.CARAT_EMOJI} Carats. Pick an item from a menu below. "
                     f"Everything after that is **private to you**.\n"
                     f"<@{viewer_id}> has {ui.carats(store.get_carats(viewer_id))}"),
    )
    for cat in CATEGORIES:
        lines = [f"{shop.label(k)} · {price_text(k)}\n-# {shop.ITEMS[k]['desc']}"
                 for k in shop.REGULAR if shop.ITEMS[k]["cat"] == cat]
        if lines:
            main.add_field(name=cat, value="\n".join(lines)[:1024], inline=False)

    day = banners.today(now)
    lines = []
    for e in shop.daily(now):
        item = shop.ITEMS[e["key"]]
        tag = "⭐ **Exclusive** · " if item["daily_only"] else f"**-{e['discount']}%** · "
        sold = " · ✅ bought" if store.bought_daily(viewer_id, day, e["slot"]) else ""
        lines.append(f"{shop.label(e['key'])} · {tag}{price_text(e['key'], e['discount'])}{sold}\n-# {item['desc']}")
    daily = discord.Embed(
        title="🌅 Daily shop",
        color=0xF1C40F,
        description=(f"Restocks <t:{int(banners.next_reset(now))}:R> · one of each per person\n\n"
                     + "\n".join(lines))[:4096],
    )

    view = discord.ui.View(timeout=None)
    view.add_item(ShopSelect("r", [
        discord.SelectOption(label=shop.ITEMS[k]["name"], value=k, emoji=shop.ITEMS[k]["emoji"],
                             description=f"{price_text(k).replace('~', '').replace('*', '')} Carats · "
                                         f"{shop.ITEMS[k]['desc']}"[:100])
        for k in shop.REGULAR
    ]))
    view.add_item(ShopSelect("d", [
        discord.SelectOption(label=shop.ITEMS[e["key"]]["name"], value=f"{e['slot']}:{e['key']}",
                             emoji=shop.ITEMS[e["key"]]["emoji"],
                             description=(f"{shop.discounted(shop.ITEMS[e['key']]['price'], e['discount']):,} Carats"
                                          + (f" (-{e['discount']}%)" if e["discount"] else " · exclusive"))[:100])
        for e in shop.daily(now)
    ]))
    return [main, daily], view


def _src(src: str, value: str) -> tuple[str, str]:
    """Select value -> (src code, item key). Daily values look like '3:clover'."""
    if src == "d":
        slot, key = value.split(":", 1)
        return f"d{slot}", key
    return "r", value


def panel(user_id: int, src: str, key: str, guild_id: int | None, now: float | None = None):
    """The private screen for one item: what it does, the price, and the next step."""
    now = time.time() if now is None else now
    item = shop.ITEMS[key]
    r = shop.resolve(user_id, src, key, now)
    embed = discord.Embed(title=f"{shop.label(key)}", color=SHOP_COLOR, description=item["desc"])
    if isinstance(r, str):
        embed.description += f"\n\n⚠️ {r}"
        embed.color = ui.GRAY
        return embed, None
    _, pct, _ = r
    embed.add_field(name="Price", value=f"{config.CARAT_EMOJI} {price_text(key, pct)}")
    embed.add_field(name="You have", value=ui.carats(store.get_carats(user_id)))
    view = discord.ui.View(timeout=None)
    target = item["target"]
    if target == "user":
        view.add_item(ShopUserSelect(src, key))
    elif target in ("card", "nickname"):
        view.add_item(ShopCardButton(src, key))
    elif target == "ssr":
        view.add_item(ShopChoiceSelect(src, key, [
            discord.SelectOption(label=c.name[:100], value=c.id, emoji=gacha.RARITY_INFO["SSR"]["emoji"])
            for c in CARDS["SSR"]]))
    elif target == "banner":
        view.add_item(ShopChoiceSelect(src, key, [
            discord.SelectOption(label=c.name[:100], value=slot, emoji=gacha.RARITY_INFO["SSR"]["emoji"])
            for slot, c in banners.todays(now).items() if c.rarity == "SSR"]))
    else:
        return confirm(user_id, src, key, "-", guild_id, now)
    return embed, view


def confirm(user_id: int, src: str, key: str, arg: str, guild_id: int | None, now: float | None = None):
    now = time.time() if now is None else now
    q = shop.quote(user_id, src, key, None if arg == "-" else arg, guild_id, now)
    embed = discord.Embed(title=f"{shop.label(key)}", color=SHOP_COLOR)
    if isinstance(q, str):
        embed.description, embed.color = f"⚠️ {q}", ui.GRAY
        return embed, None
    price, what = q
    have = store.get_carats(user_id)
    embed.description = (f"{what}\n\nPrice: {config.CARAT_EMOJI} **{price:,}** · you have **{have:,}**"
                         + ("\n⚠️ You can't afford this yet." if have < price else ""))
    view = discord.ui.View(timeout=None)
    view.add_item(BuyButton(src, key, arg, disabled=have < price))
    return embed, view


async def run_action(interaction: discord.Interaction, result: shop.Result):
    """Post the public part of a purchase (ticket pulls, spotlights, announcements)."""
    if not result.action:
        return
    user, channel, now = interaction.user, interaction.channel, time.time()
    kind = result.action[0]
    if kind == "pull":
        _, drop, toll = result.action
        await pulls.post_single(channel.send, user, drop, now, toll, prefix=f"🎫 {user.mention} used a Pull Ticket!")
    elif kind == "ten":
        _, batch_id, rolls, toll = result.action
        await pulls.post_ten(channel.send, user, batch_id, rolls, now, toll,
                             prefix=f"🎟️ {user.mention} used a Ten Ticket!")
    elif kind == "spotlight":
        owned = store.get_owned(result.action[1])
        card = CARDS_BY_ID[owned["card_id"]]
        embed = discord.Embed(title=ui.card_title(card, owned["modifier"]), color=ui.card_color(card, owned["modifier"]),
                              description=(f"🏷️ **“{owned['nickname']}”**\n" if owned["nickname"] else "")
                              + f"`{owned['uid']}` · obtained <t:{int(owned['obtained_at'])}:D>")
        embed.set_image(url=f"attachment://{card.file}")
        await channel.send(content=f"📣 **{user.mention} wants everyone to look at their Tap Dance City!**",
                           embed=embed, file=ui.card_file(card), allowed_mentions=discord.AllowedMentions.none())
    elif kind == "happyhour":
        await channel.send(f"🎉 **HAPPY HOUR!** {user.mention} bought everyone in this server halved cooldowns "
                           f"until <t:{int(result.action[1])}:t> (<t:{int(result.action[1])}:R>)!",
                           allowed_mentions=discord.AllowedMentions.none())
    elif kind == "castle":
        await channel.send(f"🏰 **{user.mention} now owns Tap Dance City's Castle!** Bow before them.",
                           allowed_mentions=discord.AllowedMentions.none())
    elif kind in ("ransomware", "ddos"):
        tid = result.action[1]
        if kind == "ransomware":
            text = (f"🦠 <@{tid}>, you've been hit by **Air Shakur's Ransomware** from {user.mention}! "
                    f"For the next hour every pull costs you {config.CARAT_EMOJI} {effects.RANSOM_TOLL} (×10 for a 10-pull).")
        else:
            text = (f"📡 <@{tid}>, **Air Shakur's DDoS** from {user.mention} is lagging you out! "
                    f"+2 min on all your cooldowns for the next hour.")
        await channel.send(text, allowed_mentions=discord.AllowedMentions(users=[discord.Object(tid)]))
    if kind in ("card", "pull", "ten"):
        lines = ui.completion_bonuses(user.id)
        if lines:
            await channel.send("\n".join(lines), allowed_mentions=discord.AllowedMentions(users=[user]))


async def finish(interaction: discord.Interaction, result: shop.Result):
    """Show the private receipt, then do any public follow-up."""
    if result.ok:
        text = (f"✅ {result.text}\n\n-# Paid {result.extra.get('price', 0):,} · "
                f"balance {result.extra.get('balance', 0):,} Carats")
        embed = discord.Embed(description=text, color=0x3BA55D)
    else:
        embed = discord.Embed(description=f"⚠️ {result.text}", color=ui.GRAY)
    await interaction.response.edit_message(embed=embed, view=None)
    if result.ok:
        await run_action(interaction, result)


# --- Components -------------------------------------------------------------------------------

class ShopSelect(discord.ui.DynamicItem[discord.ui.Select], template=r"tdc:shop:(?P<src>r|d)"):
    def __init__(self, src: str, options=None):
        super().__init__(discord.ui.Select(
            custom_id=f"tdc:shop:{src}", options=options or [discord.SelectOption(label="…")],
            placeholder="🛒 Buy from the shop…" if src == "r" else "🌅 Buy from today's daily shop…"))
        self.src = src

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["src"])

    async def callback(self, interaction: discord.Interaction):
        value = ((interaction.data or {}).get("values") or [""])[0]
        try:
            src, key = _src(self.src, value)
        except ValueError:
            await interaction.response.send_message("Pick an item.", ephemeral=True)
            return
        if key not in shop.ITEMS:
            await interaction.response.send_message("That item doesn't exist anymore.", ephemeral=True)
            return
        embed, view = panel(interaction.user.id, src, key, interaction.guild_id)
        kwargs = {"view": view} if view else {}
        await interaction.response.send_message(embed=embed, ephemeral=True, **kwargs)


class ShopUserSelect(discord.ui.DynamicItem[discord.ui.UserSelect],
                     template=r"tdc:shopuser:(?P<src>r|d\d+):(?P<key>[a-z_]+)"):
    def __init__(self, src: str, key: str):
        super().__init__(discord.ui.UserSelect(custom_id=f"tdc:shopuser:{src}:{key}", placeholder="Pick a target…"))
        self.src, self.key = src, key

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["src"], match["key"])

    async def callback(self, interaction: discord.Interaction):
        values = (interaction.data or {}).get("values") or []
        if not values:
            await interaction.response.defer()
            return
        target_id = int(values[0])
        resolved = ((interaction.data or {}).get("resolved") or {}).get("users", {})
        if resolved.get(str(target_id), {}).get("bot"):
            await interaction.response.send_message("Bots are immune to Air Shakur. Pick a person.", ephemeral=True)
            return
        embed, view = confirm(interaction.user.id, self.src, self.key, str(target_id), interaction.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class ShopChoiceSelect(discord.ui.DynamicItem[discord.ui.Select],
                       template=r"tdc:shopchoice:(?P<src>r|d\d+):(?P<key>[a-z_]+)"):
    def __init__(self, src: str, key: str, options=None):
        super().__init__(discord.ui.Select(custom_id=f"tdc:shopchoice:{src}:{key}", placeholder="Choose…",
                                           options=options or [discord.SelectOption(label="…")]))
        self.src, self.key = src, key

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["src"], match["key"])

    async def callback(self, interaction: discord.Interaction):
        value = ((interaction.data or {}).get("values") or ["-"])[0]
        embed, view = confirm(interaction.user.id, self.src, self.key, value, interaction.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class CardModal(discord.ui.Modal):
    def __init__(self, src: str, key: str):
        super().__init__(title=shop.ITEMS[key]["name"][:45])
        self.src, self.key = src, key
        self.card = discord.ui.TextInput(label="Card ID", placeholder="TDC-XXXX", max_length=12)
        self.add_item(self.card)
        self.nick = None
        if key == "nickname":
            self.nick = discord.ui.TextInput(label="Nickname", placeholder="Up to 32 characters", max_length=32)
            self.add_item(self.nick)

    async def on_submit(self, interaction: discord.Interaction):
        arg = self.card.value.strip()
        if self.key == "nickname":  # the modal itself is the confirmation
            await finish(interaction, shop.buy(interaction.user.id, self.src, self.key, arg,
                                               interaction.guild_id, nickname=self.nick.value))
            return
        embed, view = confirm(interaction.user.id, self.src, self.key, arg, interaction.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class ShopCardButton(discord.ui.DynamicItem[discord.ui.Button],
                     template=r"tdc:shopcard:(?P<src>r|d\d+):(?P<key>[a-z_]+)"):
    def __init__(self, src: str, key: str):
        super().__init__(discord.ui.Button(label="Enter card ID", emoji="⌨️", style=discord.ButtonStyle.primary,
                                           custom_id=f"tdc:shopcard:{src}:{key}"))
        self.src, self.key = src, key

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["src"], match["key"])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(CardModal(self.src, self.key))


class BuyButton(discord.ui.DynamicItem[discord.ui.Button],
                template=r"tdc:buy:(?P<src>r|d\d+):(?P<key>[a-z_]+):(?P<arg>[A-Za-z0-9_\-]+)"):
    def __init__(self, src: str, key: str, arg: str, disabled: bool = False):
        super().__init__(discord.ui.Button(label="Buy", emoji="🛒", style=discord.ButtonStyle.success,
                                           custom_id=f"tdc:buy:{src}:{key}:{arg}", disabled=disabled))
        self.src, self.key, self.arg = src, key, arg

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["src"], match["key"], match["arg"])

    async def callback(self, interaction: discord.Interaction):
        arg = None if self.arg == "-" else self.arg
        await finish(interaction, shop.buy(interaction.user.id, self.src, self.key, arg, interaction.guild_id))


DYNAMIC_ITEMS = (ShopSelect, ShopUserSelect, ShopChoiceSelect, ShopCardButton, BuyButton)
