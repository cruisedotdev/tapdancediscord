"""All the knobs for the bot live here."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CARDS_FILE = BASE_DIR / "cards.json"
IMAGES_DIR = BASE_DIR / "assets" / "images"
DB_FILE = BASE_DIR / "data" / "tapgg.sqlite3"

# --- Triggers (whole message, case-insensitive) -----------------------------
# Each can be one name ("tapgg") or several aliases (("taptenpull", "tapten")).
# With aliases, the first one is the name shown in help text.
TRIGGER_PULL = "tapgg"
TRIGGER_COLLECTION = ("tapcollection", "tapcol")  # optionally followed by an @mention
TRIGGER_TENPULL = ("taptenpull", "tapten")
TRIGGER_TRADE = "taptrade"  # taptrade <card ID> @user
TRIGGER_REMINDER = "tapreminder"  # tapreminder [on|off]
TRIGGER_BANNER = "tapbanner"  # tapbanner [name | cancel]
TRIGGER_LEADERBOARD = ("tapleaderboard", "tapleader", "taplb")  # [completion | ssr | ur]
TRIGGER_RATES = "taprates"
TRIGGER_HELP = "taphelp"

# --- Claiming --------------------------------------------------------------------
# A pull isn't yours until you press Claim. Only the puller can claim at first;
# after CLAIM_EXCLUSIVE_SECONDS anyone can snipe it; after CLAIM_EXPIRE_SECONDS it's gone.
CLAIM_EXCLUSIVE_SECONDS = 60
CLAIM_EXPIRE_SECONDS = 5 * 60

# --- 10-pull ---------------------------------------------------------------------
# Separate cooldown from tapgg. The puller picks one card first (or waits out
# CLAIM_EXCLUSIVE_SECONDS); then anyone can take ONE card each until CLAIM_EXPIRE_SECONDS.
TENPULL_SIZE = 10
TENPULL_COOLDOWN_SECONDS = 60 * 60

# --- Trading -----------------------------------------------------------------------
TRADE_EXPIRE_SECONDS = 10 * 60

# How often the bot checks for pulls/trades that opened up or expired.
SWEEP_INTERVAL_SECONDS = 10

# --- Cooldown ----------------------------------------------------------------
COOLDOWN_SECONDS = 5 * 60
# The "you're on cooldown" reply deletes itself after this many seconds (None = keep it).
COOLDOWN_MSG_DELETE_AFTER = None
# User IDs that ignore the cooldown, from the .env file.
COOLDOWN_BYPASS_IDS = {
    int(x) for x in os.getenv("COOLDOWN_BYPASS_IDS", "").split(",") if x.strip()
}

# --- Rarities, ordered lowest -> highest ----------------------------------------
# weight: relative pull chance (they don't have to add to 100, but these do).
RARITIES = [
    {"key": "R",   "weight": 78.5, "color": 0x9AA5B1, "stars": "★",       "emoji": "⚪"},
    {"key": "SR",  "weight": 18.0, "color": 0xF2B93B, "stars": "★★",      "emoji": "🟡"},
    {"key": "SSR", "weight": 3.0,  "color": 0xC76BFF, "stars": "★★★",     "emoji": "🟣"},
    {"key": "UR",  "weight": 0.5,  "color": 0xFF3B5C, "stars": "★★★★",    "emoji": "👑"},
]

# --- Daily banners ------------------------------------------------------------
# Every day at midnight (BANNER_TIMEZONE) a random featured card is picked for each slot.
# While you're on a banner: the banner's rarity gets +boost percentage points (taken
# from the lowest rarity), and every pull of that rarity has BANNER_FEATURED_CHANCE to
# be the featured card; otherwise it's one of the OTHER cards of that rarity.
BANNER_TIMEZONE = "America/Los_Angeles"
BANNER_FEATURED_CHANCE = 0.5
BANNERS = [
    {"slot": "ssr1", "rarity": "SSR", "boost": 0.25},
    {"slot": "ssr2", "rarity": "SSR", "boost": 0.25},
    {"slot": "ur",   "rarity": "UR",  "boost": 0.10},
]

# --- Finishes (cosmetic modifiers) -----------------------------------------------
# Rolled once per pulled copy, rarest first. chance is a percentage; they can't stack.
MODIFIERS = [
    {"key": "shiny",  "label": "Shiny",  "emoji": "✨", "chance": 1.0, "color": 0xF8F4FF},
    {"key": "gold",   "label": "Gold",   "emoji": "🥇", "chance": 3.0, "color": 0xFFD700},
    {"key": "silver", "label": "Silver", "emoji": "🥈", "chance": 5.0, "color": 0xC0C0C0},
    {"key": "copper", "label": "Copper", "emoji": "🥉", "chance": 7.5, "color": 0xB87333},
]

# --- Pity ----------------------------------------------------------------------
# After this many pulls in a row without getting <rarity> OR HIGHER, the next pull
# is guaranteed to be at least <rarity>. Higher rarities reset lower counters.
PITY = {
    "SR": 10,
    "SSR": 100,
    "UR": 500,
}


def aliases(trigger) -> tuple[str, ...]:
    """All names a command answers to, whether it's written as "name" or ("name", "alias")."""
    return (trigger,) if isinstance(trigger, str) else tuple(trigger)


def name(trigger) -> str:
    """The main name of a command, for help text."""
    return aliases(trigger)[0]
