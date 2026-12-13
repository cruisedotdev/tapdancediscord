"""The Carat shop: item catalog, the daily shop, and buying (all synchronous, so purchases are atomic).

To change a price, edit "price" below. Daily-only items appear only in the daily shop, picked by
"daily_weight" (higher = more common; regular items have weight 1 unless set).
"""
import datetime as dt
import random
import re
import time
from dataclasses import dataclass, field

import banners
import config
import effects
import gacha
import pulls
from core import CARDS, CARDS_BY_ID, store

HOUR = 3600
UPGRADE_PRICES = {None: 250, "copper": 500, "silver": 1000}  # Tap Upgrade Kit: current finish -> price
UPGRADE_NEXT = {None: "copper", "copper": "silver", "silver": "gold"}
FUSION_COST = 5         # copies of the same card
SSR_PITY_VOUCHER = 15   # SSR pity counter +15
TROJAN_HOURS = 4

# target: None | "user" (pick a person) | "card" (type a card ID) | "nickname" (card ID + name)
#         | "ssr" (pick any SSR) | "banner" (pick one of today's SSR banners)
ITEMS = {
    # --- Cooldowns
    "coffee":     dict(name="Coffee Break", emoji="☕", price=75, cat="Cooldowns",
                       desc="Your single-pull cooldown is ready right now."),
    "energy":     dict(name="Energy Drink", emoji="🥤", price=500, cat="Cooldowns",
                       desc="Your 10-pull cooldown is ready right now."),
    "fastpass":   dict(name="Fast Pass", emoji="⏱️", price=450, cat="Cooldowns",
                       desc="Single-pull cooldown halved for 1 hour."),
    "express":    dict(name="Express Pass", emoji="🚄", price=1600, cat="Cooldowns",
                       desc="10-pull cooldown is 30 min for 24 hours."),
    # --- Pulls & luck
    "pullticket": dict(name="Pull Ticket", emoji="🎫", price=110, cat="Pulls & luck",
                       desc="An extra pull right now. Doesn't touch your cooldown."),
    "tenticket":  dict(name="Ten Ticket", emoji="🎟️", price=1000, cat="Pulls & luck",
                       desc="An extra 10-pull right now. Doesn't touch your cooldown."),
    "clover":     dict(name="Four-Leaf Clover", emoji="🍀", price=200, cat="Pulls & luck",
                       desc="Your next 5 pulls get +3% SR."),
    "sr_voucher": dict(name="SR Pity Voucher", emoji="🟡", price=275, cat="Pulls & luck",
                       desc="Your next pull is SR or better."),
    "ssr_voucher": dict(name="SSR Pity Voucher", emoji="🟣", price=500, cat="Pulls & luck",
                        desc=f"+{SSR_PITY_VOUCHER} to your SSR pity counter."),
    "ssr_ticket": dict(name="SSR Ticket", emoji="💜", price=2750, cat="Pulls & luck",
                       desc="Your next pull is a guaranteed SSR."),
    "fatelock":   dict(name="Fate Lock", emoji="🎌", price=700, cat="Pulls & luck",
                       desc="Your next pull of your banner's rarity wins the 50/50."),
    # --- Finishes & cards
    "glass":      dict(name="Special Tapifying Glass", emoji="🔍", price=175, cat="Finishes & cards",
                       desc="Your next pull is guaranteed a finish (Copper or better)."),
    "polish":     dict(name="Tap Polish", emoji="🧴", price=600, cat="Finishes & cards",
                       desc="Finish chances doubled for 1 hour."),
    "upgrade":    dict(name="Tap Upgrade Kit", emoji="⬆️", price=250, cat="Finishes & cards", target="card",
                       desc="Raises one copy's finish a tier: none→Copper 250 · →Silver 500 · →Gold 1,000."),
    "fusion":     dict(name="Fusion Voucher", emoji="🧬", price=175, cat="Finishes & cards", target="card",
                       desc=f"Fuse {FUSION_COST} copies of one card into a random card one rarity higher."),
    "nickname":   dict(name="Nickname Tag", emoji="🏷️", price=75, cat="Finishes & cards", target="nickname",
                       desc="Give one copy a custom nickname.", daily_weight=0.5),
    # --- Fun
    "mystery":    dict(name="Mystery Bag", emoji="👜", price=175, cat="Fun",
                       desc="Carats, a card, a cooldown reset... or Tap Dance City steals it."),
    "spotlight":  dict(name="Spotlight", emoji="📣", price=50, cat="Fun",
                       desc="The bot shows off your best card to the channel.", daily_weight=0.5),
    "happyhour":  dict(name="Happy Hour", emoji="🎉", price=4000, cat="Fun",
                       desc="EVERYONE in this server gets halved cooldowns for 15 minutes."),
    "ransomware": dict(name="Air Shakur's Ransomware", emoji="🦠", price=1100, cat="Fun", target="user",
                       desc=f"For 1 hour, they pay you {effects.RANSOM_TOLL} Carats every pull (×10 for a "
                            f"10-pull). Broke = can't pull."),
    "castle":     dict(name="Tap Dance City's Castle", emoji="🏰", price=75000, cat="Prestige",
                       desc="A 🏰 next to your name on leaderboards and tapcol. Forever.", daily_weight=0),
    # --- Daily shop only
    "ur_ticket":  dict(name="UR Ticket", emoji="👑", price=12500, daily_only=True, daily_weight=0.25,
                       desc="Your next pull is a guaranteed UR."),
    "ssr_choice": dict(name="SSR Choice Voucher", emoji="🎰", price=5500, daily_only=True, daily_weight=0.5,
                       target="ssr", desc="Pick ANY SSR you want."),
    "banner_voucher": dict(name="Banner Voucher", emoji="📦", price=3500, daily_only=True, daily_weight=1,
                           target="banner", desc="Get one of today's SSR banner cards outright."),
    "college":    dict(name="Tap's College Funding", emoji="🎓", price=700, daily_only=True, daily_weight=1.5,
                       desc="Recycle payouts ×2 for 1 hour."),
    "luck":       dict(name="Luck Voucher", emoji="🌈", price=1400, daily_only=True, daily_weight=1.5,
                       desc="Finish chances doubled until midnight (Pacific)."),
    "ddos":       dict(name="Air Shakur's DDoS", emoji="📡", price=900, daily_only=True, daily_weight=1,
                       target="user", desc=f"+{effects.DDOS_EXTRA // 60} min on all their cooldowns for 1 hour."),
    "trojan":     dict(name="Air Shakur's Trojan", emoji="🐴", price=17500, daily_only=True, daily_weight=0.35,
                       target="user", desc=f"Secretly steals the next SSR or UR they claim within "
                                           f"{TROJAN_HOURS}h. They are NOT told."),
}
for _key, _item in ITEMS.items():
    _item.setdefault("target", None)
    _item.setdefault("daily_only", False)
    _item.setdefault("daily_weight", 1)
    _item.setdefault("cat", "Daily specials")
    _item["key"] = _key
REGULAR = [k for k, i in ITEMS.items() if not i["daily_only"]]


def label(key: str) -> str:
    return f"{ITEMS[key]['emoji']} {ITEMS[key]['name']}"


# --- Daily shop -------------------------------------------------------------------------------

def daily(now: float | None = None) -> list[dict]:
    """Today's daily shop: [{slot, key, discount}]. Rolled once per day and saved."""
    day = banners.today(now)
    rows = store.get_daily_shop(day)
    if len(rows) != config.DAILY_SHOP_SLOTS or any(r["item"] not in ITEMS for r in rows):
        _roll_daily(day)
        rows = store.get_daily_shop(day)
    return [{"slot": r["slot"], "key": r["item"], "discount": r["discount"]} for r in rows]


def _roll_daily(day: str):
    pool = {k: i["daily_weight"] for k, i in ITEMS.items() if i["daily_weight"] > 0}
    picked = []
    while pool and len(picked) < config.DAILY_SHOP_SLOTS:
        key = random.choices(list(pool), weights=list(pool.values()))[0]
        del pool[key]
        lo, hi = config.DAILY_SHOP_DISCOUNT
        picked.append((key, 0 if ITEMS[key]["daily_only"] else random.randint(lo, hi)))
    # Exclusives first, then by price, so the list reads nicely.
    picked.sort(key=lambda p: (not ITEMS[p[0]]["daily_only"], ITEMS[p[0]]["price"]))
    store.set_daily_shop(day, picked)


def discounted(price: int, pct: int) -> int:
    return max(1, round(price * (100 - pct) / 100))


# --- Buying -----------------------------------------------------------------------------------

@dataclass
class Result:
    ok: bool
    text: str
    action: tuple | None = None          # something the UI must post publicly afterwards
    extra: dict = field(default_factory=dict)


def resolve(user_id: int, src: str, key: str, now: float):
    """Check where it's bought from. Returns (item, percent off, daily slot | None) or an error string."""
    item = ITEMS.get(key)
    if item is None:
        return "That item doesn't exist anymore."
    if src == "r":
        if item["daily_only"]:
            return "That item is only sold in the daily shop."
        return item, 0, None
    slot = int(src[1:])
    today = daily(now)
    entry = next((e for e in today if e["slot"] == slot), None)
    if entry is None or entry["key"] != key:
        return f"The daily shop has reset since then. Open `{config.name(config.TRIGGER_SHOP)}` again."
    if store.bought_daily(user_id, banners.today(now), slot):
        return "You already bought that from today's daily shop. It restocks at midnight (Pacific)."
    return item, entry["discount"], slot


def _owned_copy(user_id: int, arg: str | None):
    from storage import normalize_uid
    uid = normalize_uid(arg or "")
    owned = store.get_owned(uid) if uid else None
    if owned is None or owned["owner_id"] != user_id:
        return None, f"You don't own `{arg}`. Check your card IDs with `{config.name(config.TRIGGER_COLLECTION)}`."
    return owned, None


def _fusion_copies(user_id: int, card_id: str, now: float):
    """The copies a fusion would use: unfinished, un-nicknamed ones first, never ones in a trade."""
    copies = [c for c in store.copies_of(user_id, card_id) if not store.in_pending_trade(c["uid"], now)]
    copies.sort(key=lambda c: (c["nickname"] is not None, gacha.FINISH_ORDER.index(c["modifier"]), -c["obtained_at"]))
    return copies[:FUSION_COST], len(copies)


def quote(user_id: int, src: str, key: str, arg: str | None, guild_id: int | None, now: float):
    """Validate a purchase without doing it. Returns (price, description of what you get) or an error string."""
    r = resolve(user_id, src, key, now)
    if isinstance(r, str):
        return r
    item, pct, _ = r
    price = item["price"]
    what = item["desc"]
    target = item["target"]

    if key == "coffee" and effects.next_pull_at(user_id, guild_id, now) <= now:
        return "Your pull is already ready. Go pull!"
    if key == "energy" and effects.next_tenpull_at(user_id, guild_id, now) <= now:
        return "Your 10-pull is already ready. Go pull!"
    if key in ("pullticket", "tenticket"):
        n = config.TENPULL_SIZE if key == "tenticket" else 1
        if why := pulls.blocked(user_id, n, now):
            return why
        ransom = store.get_effect(user_id, "ransom", now)
        if ransom and store.get_carats(user_id) < discounted(price, pct) + effects.RANSOM_TOLL * n:
            return "You can't afford the ticket *and* the Ransomware toll."
    if key == "happyhour" and not guild_id:
        return "Happy Hour only works in a server."
    if key == "spotlight" and not store.owned_by(user_id):
        return "You don't have any cards to show off yet."
    if key == "castle" and store.get_effect(user_id, "castle", now):
        return "You already own the Castle. 🏰"

    if target == "user":
        if not arg or not arg.isdigit():
            return "Pick someone first."
        tid = int(arg)
        if tid == user_id:
            return "You can't use that on yourself."
        kind = {"ransomware": "ransom"}.get(key, key)
        if store.get_effect(tid, kind, now):
            return f"<@{tid}> already has an active {item['name']}. Try again after it wears off."
        what = f"{item['desc']}\nTarget: <@{tid}>"
    elif target in ("card", "nickname"):
        owned, err = _owned_copy(user_id, arg)
        if err:
            return err
        card = CARDS_BY_ID[owned["card_id"]]
        if key == "upgrade":
            if owned["modifier"] not in UPGRADE_PRICES:
                return f"`{owned['uid']}` is already {gacha.MODIFIERS[owned['modifier']]['label']}. It can't go higher."
            price = UPGRADE_PRICES[owned["modifier"]]
            nxt = gacha.MODIFIERS[UPGRADE_NEXT[owned["modifier"]]]
            what = f"`{owned['uid']}` {card.name} → {nxt['emoji']} **{nxt['label']}**"
        elif key == "fusion":
            if card.rarity == gacha.RARITY_KEYS[-1]:
                return f"{card.rarity}s are already the top rarity. They can't be fused."
            use, have = _fusion_copies(user_id, card.id, now)
            if have < FUSION_COST:
                return f"You need {FUSION_COST} copies of **{card.name}** (not in trades). You have {have}."
            up = gacha.RARITY_KEYS[gacha.RARITY_KEYS.index(card.rarity) + 1]
            ids = ", ".join("`" + c["uid"] + "`" for c in use)
            what = f"Fuse {FUSION_COST}× **{card.name}** ({ids}) into a random **{up}**."
        elif key == "nickname":
            what = f"Nickname `{owned['uid']}` {card.name}"
    elif target == "ssr":
        if arg not in CARDS_BY_ID or CARDS_BY_ID[arg].rarity != "SSR":
            return "Pick an SSR first."
        what = f"Get **{CARDS_BY_ID[arg].name}**"
    elif target == "banner":
        todays = banners.todays(now)
        if arg not in todays or todays[arg].rarity != "SSR":
            return "Pick one of today's SSR banners first."
        what = f"Get today's banner card **{todays[arg].name}**"

    return discounted(price, pct), what


NICK_BAD = re.compile(r"[`*_~|<>@#:\\]")


def clean_nickname(text: str) -> str:
    return " ".join(NICK_BAD.sub("", text).split())[:32]


def buy(user_id: int, src: str, key: str, arg: str | None, guild_id: int | None,
        now: float | None = None, nickname: str | None = None) -> Result:
    now = time.time() if now is None else now
    q = quote(user_id, src, key, arg, guild_id, now)
    if isinstance(q, str):
        return Result(False, q)
    price, _ = q
    if key == "nickname":
        nickname = clean_nickname(nickname or "")
        if not nickname:
            return Result(False, "That nickname is empty after removing symbols. Try letters and numbers.")
    balance = store.get_carats(user_id)
    if not store.spend_carats(user_id, price):
        return Result(False, f"That costs {config.CARAT_EMOJI} **{price:,}**, but you only have **{balance:,}**.")
    if src != "r":
        store.mark_bought_daily(user_id, banners.today(now), int(src[1:]))
    result = _apply(user_id, key, arg, guild_id, now, nickname)
    result.extra["price"] = price
    result.extra["balance"] = store.get_carats(user_id)
    return result


def _grant(user_id: int, card_id: str, now: float, source: str) -> tuple[str, str | None]:
    modifier = gacha.roll_modifier(multiplier=effects.finish_multiplier(user_id, now))
    return store.grant_card(user_id, card_id, now, modifier, source), modifier


def _card_text(uid: str, card_id: str, modifier: str | None) -> str:
    card = CARDS_BY_ID[card_id]
    mod = f"{gacha.MODIFIERS[modifier]['emoji']} {gacha.MODIFIERS[modifier]['label']} " if modifier else ""
    return f"{gacha.RARITY_INFO[card.rarity]['emoji']} {mod}**{card.name}** (`{uid}`)"


def _apply(user_id: int, key: str, arg: str | None, guild_id: int | None, now: float,
           nickname: str | None) -> Result:
    name = label(key)
    timed = {"fastpass": HOUR, "express": 24 * HOUR, "polish": HOUR, "college": HOUR}
    charges = {"clover": 5, "sr_voucher": 1, "ssr_ticket": 1, "ur_ticket": 1, "fatelock": 1, "glass": 1}

    if key in timed:
        store.add_effect(user_id, key, now, duration=timed[key])
        until = store.get_effect(user_id, key, now)["until"]
        return Result(True, f"{name} is active until <t:{int(until)}:t> (<t:{int(until)}:R>).")
    if key in charges:
        store.add_effect(user_id, key, now, charges=charges[key])
        n = store.get_effect(user_id, key, now)["charges"]
        return Result(True, f"{name} is ready. It applies to your next pull{'s' if n > 1 else ''} (×{n} stocked).")
    if key == "luck":
        store.add_effect(user_id, key, now, until=banners.next_reset(now))
        return Result(True, f"{name}: your finish chances are doubled until midnight (<t:{int(banners.next_reset(now))}:R>).")
    if key == "coffee":
        store.reset_pull_cooldown(user_id)
        return Result(True, f"{name}: your pull is ready! Type `{config.name(config.TRIGGER_PULL)}`.")
    if key == "energy":
        store.reset_tenpull_cooldown(user_id)
        return Result(True, f"{name}: your 10-pull is ready! Type `{config.name(config.TRIGGER_TENPULL)}`.")
    if key == "pullticket":
        toll = pulls.pay_toll(user_id, 1, now)
        drop = pulls.single(user_id, guild_id, now, touch_cooldown=False)
        return Result(True, f"{name} used! Your pull is in the channel.", ("pull", drop, toll))
    if key == "tenticket":
        toll = pulls.pay_toll(user_id, config.TENPULL_SIZE, now)
        batch_id, rolls = pulls.ten(user_id, guild_id, now, touch_cooldown=False)
        return Result(True, f"{name} used! Your 10-pull is in the channel.", ("ten", batch_id, rolls, toll))
    if key == "ssr_voucher":
        pity = store.get_pity(user_id)
        cap = config.PITY["SSR"] - 1  # at most "the very next pull is guaranteed"
        pity["SSR"] = min(cap, pity.get("SSR", 0) + SSR_PITY_VOUCHER)
        store.set_pity(user_id, pity)
        return Result(True, f"{name}: your SSR pity is now **{pity['SSR']}/{config.PITY['SSR']}**.")
    if key == "upgrade":
        owned, _ = _owned_copy(user_id, arg)
        new = UPGRADE_NEXT[owned["modifier"]]
        store.set_modifier(owned["uid"], new)
        return Result(True, f"{name}: {_card_text(owned['uid'], owned['card_id'], new)} is now "
                            f"**{gacha.MODIFIERS[new]['label']}**!")
    if key == "fusion":
        owned, _ = _owned_copy(user_id, arg)
        card = CARDS_BY_ID[owned["card_id"]]
        use, _ = _fusion_copies(user_id, card.id, now)
        store.delete_owned([c["uid"] for c in use])
        up = gacha.RARITY_KEYS[gacha.RARITY_KEYS.index(card.rarity) + 1]
        uid, mod = _grant(user_id, random.choice(CARDS[up]).id, now, "fusion")
        return Result(True, f"{name}: {FUSION_COST}× {card.name} fused into "
                            f"{_card_text(uid, store.get_owned(uid)['card_id'], mod)}!",
                      ("card", uid))
    if key == "nickname":
        owned, _ = _owned_copy(user_id, arg)
        store.set_nickname(owned["uid"], nickname)
        return Result(True, f"{name}: `{owned['uid']}` is now known as **“{nickname}”**.")
    if key == "mystery":
        return _mystery(user_id, guild_id, now)
    if key == "spotlight":
        best = max(store.owned_by(user_id), key=lambda r: (gacha.RANK[CARDS_BY_ID[r["card_id"]].rarity],
                                                            gacha.FINISH_ORDER.index(r["modifier"])))
        return Result(True, f"{name}: showing off `{best['uid']}`!", ("spotlight", best["uid"]))
    if key == "happyhour":
        until = store.add_guild_effect(guild_id, effects.HAPPY_HOUR, now, 15 * 60)
        return Result(True, f"{name} started!", ("happyhour", until))
    if key == "castle":
        store.add_effect(user_id, "castle", now)
        return Result(True, f"{name} is yours. 🏰", ("castle",))
    if key in ("ransomware", "ddos"):
        kind = "ransom" if key == "ransomware" else "ddos"
        tid = int(arg)
        store.add_effect(tid, kind, now, duration=HOUR, other_id=user_id)
        return Result(True, f"{name} deployed on <@{tid}> for 1 hour.", (key, tid))
    if key == "trojan":
        tid = int(arg)
        store.add_effect(tid, "trojan", now, until=now + TROJAN_HOURS * HOUR, charges=1, other_id=user_id)
        return Result(True, f"{name} planted on <@{tid}>. 🤫 The next SSR or UR they claim in the next "
                            f"{TROJAN_HOURS} hours comes to you instead. They haven't been told.")
    if key == "ssr_choice":
        uid, mod = _grant(user_id, arg, now, "ssr_choice")
        return Result(True, f"{name}: {_card_text(uid, arg, mod)} is in your collection!", ("card", uid))
    if key == "banner_voucher":
        card = banners.todays(now)[arg]
        uid, mod = _grant(user_id, card.id, now, "banner_voucher")
        return Result(True, f"{name}: {_card_text(uid, card.id, mod)} is in your collection!", ("card", uid))
    return Result(False, "Unknown item.")


MYSTERY = [  # (weight, outcome)
    (30, "carats"), (10, "jackpot"), (20, "card"), (15, "coffee"), (25, "stolen"),
]


def _mystery(user_id: int, guild_id: int | None, now: float) -> Result:
    outcome = random.choices([o for _, o in MYSTERY], weights=[w for w, _ in MYSTERY])[0]
    name = label("mystery")
    if outcome in ("carats", "jackpot"):
        amount = 750 if outcome == "jackpot" else random.choice([0, 75, 150, 225, 300, 450])
        store.add_carats(user_id, amount)
        if amount == 0:
            return Result(True, f"{name}: ...it's full of packing peanuts. 0 Carats.")
        hype = "💰 **JACKPOT!** " if outcome == "jackpot" else ""
        return Result(True, f"{name}: {hype}**+{amount:,}** {config.CARAT_EMOJI}")
    if outcome == "card":
        rarity, _, _ = gacha.roll_rarity({}, random)
        uid, mod = _grant(user_id, random.choice(CARDS[rarity]).id, now, "mystery")
        return Result(True, f"{name}: a card fell out! {_card_text(uid, store.get_owned(uid)['card_id'], mod)}",
                      ("card", uid))
    if outcome == "coffee":
        store.reset_pull_cooldown(user_id)
        return Result(True, f"{name}: a free ☕ Coffee Break! Your pull is ready.")
    return Result(True, f"{name}: Tap Dance City snatched the bag and tap-danced away with it. Nothing!")


def yesterday(now: float | None = None) -> str:
    return (dt.date.fromisoformat(banners.today(now)) - dt.timedelta(days=1)).isoformat()
