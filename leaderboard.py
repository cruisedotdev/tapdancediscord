"""Leaderboard rankings: completion (with repeat sets), SSR copies and UR copies."""
from collections import defaultdict

from core import CARDS_BY_ID, store

BOARDS = {
    "completion": "Completion",
    "ssr": "SSR copies",
    "ur": "UR copies",
    "cards": "Total cards",
    "carats": "Carats",
}
BOARD_ALIASES = {
    "completion": "completion", "complete": "completion", "comp": "completion", "c": "completion",
    "collection": "completion", "ssr": "ssr", "ssrs": "ssr", "ur": "ur", "urs": "ur",
    "cards": "cards", "card": "cards", "total": "cards", "all": "cards",
    "carats": "carats", "carat": "carats", "money": "carats", "rich": "carats",
}


def _per_user(guild_id: int | None) -> dict[int, dict[str, int]]:
    owned = defaultdict(dict)
    for row in store.ownership_counts(guild_id):
        if row["card_id"] in CARDS_BY_ID:  # ignore cards removed from cards.json
            owned[row["owner_id"]][row["card_id"]] = row["n"]
    return owned


def completion_levels(counts: dict[str, int]) -> tuple[int, ...]:
    """(cards with ≥1 copy, cards with ≥2 copies, ...). Compared left to right, so once two
    players both complete the set, their second set (duplicates) decides, and so on."""
    top = max(counts.values(), default=0)
    return tuple(sum(1 for n in counts.values() if n >= k) for k in range(1, top + 1))


def completion_text(levels: tuple[int, ...]) -> str:
    total = len(CARDS_BY_ID)
    have = levels[0] if levels else 0
    if have < total:
        return f"**{have}/{total}** ({have / total:.0%})"
    sets = sum(1 for n in levels if n == total)
    nxt = levels[sets] if len(levels) > sets else 0
    label = "Complete!" if sets == 1 else f"Complete ×{sets}!"
    return f"✅ **{label}** Set #{sets + 1}: {nxt}/{total}"


def rank(board: str, guild_id: int | None) -> list[tuple[int, int, str]]:
    """[(place, user_id, text)] best first. Equal scores share a place (1, 1, 3, ...)."""
    scored = []
    if board == "carats":
        from config import CARAT_EMOJI
        for row in store.carat_balances(guild_id):
            scored.append(((row["carats"],), row["user_id"], f"{CARAT_EMOJI} **{row['carats']:,}**"))
    for user_id, counts in (_per_user(guild_id).items() if board != "carats" else ()):
        if board == "completion":
            key = completion_levels(counts)
            text = completion_text(key)
        elif board == "cards":
            n = sum(counts.values())
            key, text = (n,), f"**{n:,}** card{'s' if n != 1 else ''} ({len(counts)} unique)"
        else:
            rarity = board.upper()
            n = sum(c for cid, c in counts.items() if CARDS_BY_ID[cid].rarity == rarity)
            key, text = (n,), f"**{n}** {rarity}{'s' if n != 1 else ''}"
        if key and key[0] > 0:
            scored.append((key, user_id, text))
    scored.sort(key=lambda s: s[0], reverse=True)
    out, place = [], 0
    for i, (key, user_id, text) in enumerate(scored):
        if i == 0 or key != scored[i - 1][0]:
            place = i + 1
        out.append((place, user_id, text))
    return out
