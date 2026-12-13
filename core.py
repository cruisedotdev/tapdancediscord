"""Shared state: the card database and the store."""
import config
import gacha
from storage import Store

CARDS = gacha.load_cards()
CARDS_BY_ID = {c.id: c for cards in CARDS.values() for c in cards}
store = Store(config.DB_FILE)
store.rarity_of = lambda card_id: CARDS_BY_ID[card_id].rarity if card_id in CARDS_BY_ID else None
store.claim_reward = lambda rarity, snipe: round(
    config.CLAIM_REWARDS.get(rarity, 0) * (config.SNIPE_REWARD_MULTIPLIER if snipe else 1))
