"""Card database + pull logic. No Discord code here, so it is easy to test."""
import json
import random
from dataclasses import dataclass

import config

RANK = {r["key"]: i for i, r in enumerate(config.RARITIES)}
RARITY_INFO = {r["key"]: r for r in config.RARITIES}
LOWEST = config.RARITIES[0]["key"]
MODIFIERS = {m["key"]: m for m in config.MODIFIERS}


@dataclass(frozen=True)
class Card:
    id: str
    name: str
    rarity: str
    file: str

    @property
    def path(self):
        return config.IMAGES_DIR / self.file


def load_cards(path=config.CARDS_FILE) -> dict[str, list[Card]]:
    """Load cards.json and return {rarity: [cards]}. Fails loudly on bad data."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    by_rarity: dict[str, list[Card]] = {r: [] for r in RANK}
    seen_ids = set()
    for entry in raw:
        card = Card(**entry)
        if card.rarity not in RANK:
            raise ValueError(f"Card {card.id!r} has unknown rarity {card.rarity!r}")
        if card.id in seen_ids:
            raise ValueError(f"Duplicate card id {card.id!r}")
        if not card.path.is_file():
            raise FileNotFoundError(f"Card {card.id!r} image missing: {card.path}")
        seen_ids.add(card.id)
        by_rarity[card.rarity].append(card)
    empty = [r for r, cards in by_rarity.items() if not cards]
    if empty:
        raise ValueError(f"Every rarity needs at least one card; empty: {empty}")
    for tier in config.PITY:
        if tier not in RANK:
            raise ValueError(f"PITY references unknown rarity {tier!r}")
    return by_rarity


def rarity_weights(boost_rarity: str | None = None, boost: float = 0.0) -> dict[str, float]:
    """Base pull weights, optionally with a banner boost moved from the lowest rarity."""
    weights = {r["key"]: r["weight"] for r in config.RARITIES}
    if boost_rarity and boost:
        moved = min(boost, weights[LOWEST])
        weights[boost_rarity] += moved
        weights[LOWEST] -= moved
    return weights


def roll_rarity(pity: dict[str, int], rng=random,
                weights: dict[str, float] | None = None) -> tuple[str, str | None, dict[str, int]]:
    """Roll one pull.

    pity: pulls since the user last got each pity tier (or higher), before this pull.
    Returns (rarity, pity tier that forced the result or None, updated pity counters).
    """
    counts = {tier: pity.get(tier, 0) + 1 for tier in config.PITY}

    weights = weights or rarity_weights()
    keys = [r["key"] for r in config.RARITIES]
    rolled = rng.choices(keys, weights=[weights[k] for k in keys])[0]

    # Highest pity tier whose threshold has been reached sets the minimum rarity.
    floor = None
    for tier, threshold in config.PITY.items():
        if counts[tier] >= threshold and (floor is None or RANK[tier] > RANK[floor]):
            floor = tier

    result, forced_by = rolled, None
    if floor is not None and RANK[rolled] < RANK[floor]:
        result, forced_by = floor, floor

    for tier in config.PITY:
        if RANK[result] >= RANK[tier]:
            counts[tier] = 0
    return result, forced_by, counts


def pick_card(by_rarity: dict[str, list[Card]], rarity: str, rng=random) -> Card:
    return rng.choice(by_rarity[rarity])


def pick_with_banner(by_rarity: dict[str, list[Card]], rarity: str, featured: Card | None,
                     rng=random) -> tuple[Card, str | None]:
    """Pick a card of `rarity`. If `featured` has that rarity, it's a coin flip:
    'won' -> the featured card, 'lost' -> any OTHER card of that rarity.
    Returns (card, 'won' | 'lost' | None)."""
    if featured is None or featured.rarity != rarity:
        return pick_card(by_rarity, rarity, rng), None
    others = [c for c in by_rarity[rarity] if c.id != featured.id]
    if not others or rng.random() < config.BANNER_FEATURED_CHANCE:
        return featured, "won"
    return rng.choice(others), "lost"


def roll_modifier(rng=random) -> str | None:
    """Shiny/Gold/Silver/Copper or None, using the percentages in config.MODIFIERS."""
    roll = rng.random() * 100
    for mod in config.MODIFIERS:
        if roll < mod["chance"]:
            return mod["key"]
        roll -= mod["chance"]
    return None
