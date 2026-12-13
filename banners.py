"""Daily banners and the full roll for one pull (rarity + banner 50/50 + finish)."""
import datetime as dt
import random
import re
import time
from zoneinfo import ZoneInfo

import config
import gacha
from core import CARDS, CARDS_BY_ID, store

TZ = ZoneInfo(config.BANNER_TIMEZONE)
SLOTS = {b["slot"]: b for b in config.BANNERS}
CANCEL_WORDS = {"cancel", "off", "none", "leave", "stop", "exit"}


def _now(now: float | None) -> float:
    return time.time() if now is None else now


def today(now: float | None = None) -> str:
    return dt.datetime.fromtimestamp(_now(now), TZ).date().isoformat()


def next_reset(now: float | None = None) -> float:
    """Unix time of the next midnight in BANNER_TIMEZONE."""
    tomorrow = dt.datetime.fromtimestamp(_now(now), TZ).date() + dt.timedelta(days=1)
    return dt.datetime.combine(tomorrow, dt.time(0), TZ).timestamp()


def todays(now: float | None = None) -> dict[str, gacha.Card]:
    """{slot: featured card} for today, in config order. Rolled once per day and saved."""
    day = today(now)
    saved = store.get_banners(day)
    if set(saved) != set(SLOTS) or any(cid not in CARDS_BY_ID for cid in saved.values()):
        saved = _roll_day(day)
    return {slot: CARDS_BY_ID[saved[slot]] for slot in SLOTS}


def _roll_day(day: str) -> dict[str, str]:
    yesterday = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
    avoid = set(store.get_banners(yesterday).values())  # try not to repeat yesterday's cards
    used, chosen = set(), {}
    for b in config.BANNERS:
        pool = [c for c in CARDS[b["rarity"]] if c.id not in used] or CARDS[b["rarity"]]
        fresh = [c for c in pool if c.id not in avoid] or pool
        card = random.choice(fresh)
        chosen[b["slot"]] = card.id
        used.add(card.id)
    store.set_banners(day, chosen)
    return chosen


# --- Names --------------------------------------------------------------------------

def short_name(card: gacha.Card) -> str:
    prefix = "Tap Dance City "
    return card.name[len(prefix):] if card.name.startswith(prefix) else card.name


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9 ]", "", text.lower()).split()


def initials(text: str) -> str:
    return "".join(w[0] for w in _words(text))


def match(text: str, now: float | None = None) -> tuple[str | None, str | None]:
    """Turn what the user typed into ('cancel' | slot, None) or (None, error message)."""
    words = [w for w in _words(text) if w != "banner"]
    if not words:
        return None, "empty"
    q, compact = " ".join(words), "".join(words)
    if compact in CANCEL_WORDS:
        return "cancel", None
    if compact in SLOTS:
        return compact, None
    banners = todays(now)
    for slot, card in banners.items():
        keys = {"".join(_words(card.name)), "".join(_words(short_name(card))),
                initials(card.name), initials(short_name(card)), card.id.replace("_", "")}
        if compact in keys:
            return slot, None
    hits = [slot for slot, card in banners.items()
            if q in " ".join(_words(card.name)) or compact in "".join(_words(card.name))]
    rarity_hits = [slot for slot in SLOTS if SLOTS[slot]["rarity"].lower() == compact]
    if len(hits) == 1:
        return hits[0], None
    if len(rarity_hits) == 1:
        return rarity_hits[0], None
    if len(hits) > 1 or len(rarity_hits) > 1:
        return None, "ambiguous"
    return None, "unknown"


# --- Rolling ------------------------------------------------------------------------------

def active(user_id: int, now: float | None = None) -> tuple[str, gacha.Card, dict] | None:
    """(slot, today's featured card, banner config) for the user's chosen banner, if any."""
    slot = store.get_banner_slot(user_id)
    if slot not in SLOTS:
        return None
    return slot, todays(now)[slot], SLOTS[slot]


def roll_one(pity: dict[str, int], banner, rng=random, boosts: dict | None = None):
    """One full pull. banner is active(...) or None. boosts (from the shop) may contain:
    sr_bonus (extra SR %), min_rarity, fate_lock (win the 50/50), finish_mult, finish_guaranteed.
    Returns ((card_id, forced_by, modifier, banner_result), new_pity)."""
    b = boosts or {}
    extra = {"SR": b["sr_bonus"]} if b.get("sr_bonus") else None
    if banner:
        _, featured, cfg = banner
        weights = gacha.rarity_weights(cfg["rarity"], cfg["boost"], extra)
    else:
        featured, weights = None, gacha.rarity_weights(extra=extra)
    rarity, forced_by, pity = gacha.roll_rarity(pity, rng, weights, b.get("min_rarity"))
    card, result = gacha.pick_with_banner(CARDS, rarity, featured, rng, force_win=b.get("fate_lock", False))
    modifier = gacha.roll_modifier(rng, b.get("finish_mult", 1.0), b.get("finish_guaranteed", False))
    return (card.id, forced_by, modifier, result), pity
