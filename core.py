"""Shared state: the card database and the store."""
import config
import gacha
from storage import Store

CARDS = gacha.load_cards()
CARDS_BY_ID = {c.id: c for cards in CARDS.values() for c in cards}
store = Store(config.DB_FILE)
