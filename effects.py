"""Shop boosts and debuffs: effective cooldowns, pull boosts and payout multipliers."""
import time

import config
from core import store

HAPPY_HOUR = "happyhour"


def _now(now):
    return time.time() if now is None else now


def pull_cooldown(user_id: int, guild_id: int | None = None, now: float | None = None) -> float:
    now = _now(now)
    cd = config.COOLDOWN_SECONDS
    if store.get_effect(user_id, "fastpass", now):
        cd /= 2
    if store.guild_effect_until(guild_id, HAPPY_HOUR, now):
        cd /= 2
    if store.get_effect(user_id, "ddos", now):
        cd += DDOS_EXTRA
    return cd


def tenpull_cooldown(user_id: int, guild_id: int | None = None, now: float | None = None) -> float:
    now = _now(now)
    cd = config.TENPULL_COOLDOWN_SECONDS
    if store.get_effect(user_id, "express", now):
        cd = min(cd, EXPRESS_COOLDOWN)
    if store.guild_effect_until(guild_id, HAPPY_HOUR, now):
        cd /= 2
    if store.get_effect(user_id, "ddos", now):
        cd += DDOS_EXTRA
    return cd


def next_pull_at(user_id, guild_id=None, now=None) -> float:
    return store.last_pull_times(user_id)[0] + pull_cooldown(user_id, guild_id, now)


def next_tenpull_at(user_id, guild_id=None, now=None) -> float:
    return store.last_pull_times(user_id)[1] + tenpull_cooldown(user_id, guild_id, now)


def min_tenpull_cooldown() -> float:
    return min(config.TENPULL_COOLDOWN_SECONDS, EXPRESS_COOLDOWN) / 2


def finish_multiplier(user_id: int, now: float | None = None) -> float:
    now = _now(now)
    mult = 1.0
    for kind in ("polish", "luck"):
        if store.get_effect(user_id, kind, now):
            mult *= 2
    return mult


def recycle_multiplier(user_id: int, now: float | None = None) -> float:
    return 2.0 if store.get_effect(user_id, "college", _now(now)) else 1.0


# Tuning for the timed effects (prices are in shop.py).
DDOS_EXTRA = 120          # Air Shakur's DDoS: +2 min on every cooldown
EXPRESS_COOLDOWN = 1800   # Express Pass: 10-pull every 30 min
CLOVER_SR_BONUS = 3.0     # Four-Leaf Clover: +3% SR (from R)
RANSOM_TOLL = 25          # Air Shakur's Ransomware: per single pull (×10 for a 10-pull)


# How each effect is named when it shows up on a pull or in tapcol.
EFFECT_LABELS = {
    "fastpass": "⏱️ Fast Pass", "express": "🚄 Express Pass", "clover": "🍀 Four-Leaf Clover",
    "sr_voucher": "🟡 SR Pity Voucher", "ssr_ticket": "🟣 SSR Ticket", "ur_ticket": "👑 UR Ticket",
    "fatelock": "🎌 Fate Lock", "glass": "🔍 Special Tapifying Glass", "polish": "🧴 Tap Polish",
    "luck": "🌈 Luck Voucher", "college": "🎓 Tap's College Funding", "castle": "🏰 Tap Dance City's Castle",
    "ransom": "🦠 Air Shakur's Ransomware", "ddos": "📡 Air Shakur's DDoS", "trojan": "🐴 Air Shakur's Trojan",
}
