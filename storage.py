"""SQLite persistence: cooldowns, pity, pulls waiting to be claimed, owned cards, trades.

Every method is synchronous and quick, and the bot never awaits in the middle of
a check-then-write. On a single asyncio loop each operation is effectively atomic,
so a card can't be claimed or traded twice.
"""
import json
import secrets
import sqlite3
from pathlib import Path

# No 0/O or 1/I, so IDs are easy to read and type.
ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ID_PREFIX = "TDC-"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    last_pull   REAL    NOT NULL DEFAULT 0,
    total_pulls INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pity (
    user_id INTEGER NOT NULL,
    rarity  TEXT    NOT NULL,
    count   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, rarity)
);
-- Every pull. Its pull_id becomes the card's ID once claimed.
CREATE TABLE IF NOT EXISTS drops (
    pull_id        TEXT    PRIMARY KEY,
    puller_id      INTEGER NOT NULL,
    card_id        TEXT    NOT NULL,
    created_at     REAL    NOT NULL,
    open_at        REAL    NOT NULL,   -- anyone may claim from here on
    expires_at     REAL    NOT NULL,   -- nobody may claim from here on
    status         TEXT    NOT NULL,   -- pending | claimed | expired
    claimed_by     INTEGER,
    forced_by      TEXT,               -- pity tier that forced this pull, if any
    pity_json      TEXT    NOT NULL DEFAULT '{}',
    announced_open INTEGER NOT NULL DEFAULT 0,
    channel_id     INTEGER,
    message_id     INTEGER
);
CREATE INDEX IF NOT EXISTS drops_pending ON drops (status) WHERE status = 'pending';
-- Cards people actually own.
CREATE TABLE IF NOT EXISTS owned (
    uid         TEXT    PRIMARY KEY,
    card_id     TEXT    NOT NULL,
    owner_id    INTEGER NOT NULL,
    obtained_at REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS owned_owner ON owned (owner_id);
-- A 10-pull: its cards are drops with this batch_id (slot 0-9).
CREATE TABLE IF NOT EXISTS tenpulls (
    batch_id   TEXT    PRIMARY KEY,
    puller_id  INTEGER NOT NULL,
    created_at REAL    NOT NULL,
    pity_json  TEXT    NOT NULL DEFAULT '{}',
    shown_slot INTEGER NOT NULL DEFAULT 0,  -- the card currently in the image window
    channel_id INTEGER,
    message_id INTEGER
);
-- Today's featured banner cards (one row per day and slot).
CREATE TABLE IF NOT EXISTS banners (
    day     TEXT NOT NULL,  -- YYYY-MM-DD in config.BANNER_TIMEZONE
    slot    TEXT NOT NULL,
    card_id TEXT NOT NULL,
    PRIMARY KEY (day, slot)
);
-- Which servers each player has used the bot in (for per-server leaderboards).
CREATE TABLE IF NOT EXISTS seen (
    user_id  INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, guild_id)
);
CREATE TABLE IF NOT EXISTS trades (
    trade_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    uid        TEXT    NOT NULL,
    card_id    TEXT    NOT NULL,
    from_id    INTEGER NOT NULL,
    to_id      INTEGER NOT NULL,
    created_at REAL    NOT NULL,
    expires_at REAL    NOT NULL,
    status     TEXT    NOT NULL,   -- pending | accepted | declined | cancelled | void | expired
    channel_id INTEGER,
    message_id INTEGER
);
"""


def normalize_uid(text: str) -> str | None:
    """'tdc-7f3k', 'TDC7F3K' or '7f3k' -> 'TDC-7F3K'; None if it isn't a card ID."""
    t = text.strip().strip("`").upper()
    for prefix in ("TDC-", "TDC"):
        if t.startswith(prefix):
            t = t[len(prefix):]
            break
    if len(t) == 4 and all(c in ID_ALPHABET for c in t):
        return ID_PREFIX + t
    return None


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._add_column("users", "last_tenpull", "REAL NOT NULL DEFAULT 0")
        self._add_column("users", "remind_tenpull", "INTEGER NOT NULL DEFAULT 0")  # tapreminder on/off
        self._add_column("users", "remind_channel_id", "INTEGER")                 # where to ping
        self._add_column("users", "tenpull_reminded", "INTEGER NOT NULL DEFAULT 0")  # pinged this cycle?
        self._add_column("users", "banner_slot", "TEXT")          # chosen banner slot, or NULL
        self._add_column("drops", "modifier", "TEXT")             # shiny/gold/silver/copper or NULL
        self._add_column("drops", "banner_result", "TEXT")        # won/lost the 50/50, or NULL
        self._add_column("owned", "modifier", "TEXT")
        self._add_column("drops", "batch_id", "TEXT")
        self._add_column("drops", "slot", "INTEGER")
        self.conn.execute("CREATE INDEX IF NOT EXISTS drops_batch ON drops (batch_id)")
        self.conn.commit()
        self._migrate_v1_collection()

    # --- helpers ---------------------------------------------------------------

    def _one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()

    def _add_column(self, table: str, column: str, decl: str):
        """Upgrade databases created by older versions of the bot."""
        cols = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    def _new_uid(self) -> str:
        while True:
            uid = ID_PREFIX + "".join(secrets.choice(ID_ALPHABET) for _ in range(4))
            if not self._one("SELECT 1 FROM drops WHERE pull_id = ?", uid):
                return uid

    def _migrate_v1_collection(self):
        """The first version stored counts per card; turn those into individual owned cards."""
        if not self._one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection'"):
            return
        with self.conn:
            for row in self.conn.execute("SELECT * FROM collection").fetchall():
                for _ in range(row["count"]):
                    uid = self._new_uid()
                    t = row["first_pulled"]
                    self.conn.execute(
                        """INSERT INTO drops (pull_id, puller_id, card_id, created_at, open_at,
                               expires_at, status, claimed_by) VALUES (?, ?, ?, ?, ?, ?, 'claimed', ?)""",
                        (uid, row["user_id"], row["card_id"], t, t, t, row["user_id"]),
                    )
                    self.conn.execute(
                        "INSERT INTO owned (uid, card_id, owner_id, obtained_at) VALUES (?, ?, ?, ?)",
                        (uid, row["card_id"], row["user_id"], t),
                    )
            self.conn.execute("DROP TABLE collection")

    # --- cooldown / pity ----------------------------------------------------------

    def next_pull_at(self, user_id: int, cooldown: float) -> float:
        row = self._one("SELECT last_pull FROM users WHERE user_id = ?", user_id)
        return (row["last_pull"] if row else 0) + cooldown

    def get_pity(self, user_id: int) -> dict[str, int]:
        rows = self.conn.execute("SELECT rarity, count FROM pity WHERE user_id = ?", (user_id,))
        return {r["rarity"]: r["count"] for r in rows}

    def total_pulls(self, user_id: int) -> int:
        row = self._one("SELECT total_pulls FROM users WHERE user_id = ?", user_id)
        return row["total_pulls"] if row else 0

    # --- pulls ------------------------------------------------------------------------

    def create_drop(self, user_id: int, card_id: str, pity: dict[str, int], forced_by: str | None,
                    now: float, exclusive_for: float, expire_after: float,
                    modifier: str | None = None, banner_result: str | None = None) -> sqlite3.Row:
        """Record a pull: starts the cooldown, saves pity, and creates an unclaimed drop."""
        uid = self._new_uid()
        with self.conn:
            self.conn.execute(
                """INSERT INTO users (user_id, last_pull, total_pulls) VALUES (?, ?, 1)
                   ON CONFLICT(user_id) DO UPDATE SET
                       last_pull = excluded.last_pull, total_pulls = total_pulls + 1""",
                (user_id, now),
            )
            self.conn.executemany(
                """INSERT INTO pity (user_id, rarity, count) VALUES (?, ?, ?)
                   ON CONFLICT(user_id, rarity) DO UPDATE SET count = excluded.count""",
                [(user_id, tier, n) for tier, n in pity.items()],
            )
            self.conn.execute(
                """INSERT INTO drops (pull_id, puller_id, card_id, created_at, open_at, expires_at,
                       status, forced_by, pity_json, modifier, banner_result)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)""",
                (uid, user_id, card_id, now, now + exclusive_for, now + expire_after,
                 forced_by, json.dumps(pity), modifier, banner_result),
            )
        return self.get_drop(uid)

    def next_tenpull_at(self, user_id: int, cooldown: float) -> float:
        row = self._one("SELECT last_tenpull FROM users WHERE user_id = ?", user_id)
        return (row["last_tenpull"] if row else 0) + cooldown

    def create_tenpull(self, user_id: int, rolls: list[tuple], pity: dict[str, int],
                       now: float, exclusive_for: float, expire_after: float, shown_slot: int = 0) -> str:
        """rolls: [(card_id, forced_by, modifier, banner_result), ...] (the last two are optional).
        Starts the 10-pull cooldown and returns the batch id."""
        rolls = [tuple(r) + (None,) * (4 - len(r)) for r in rolls]
        while True:
            batch_id = "".join(secrets.choice(ID_ALPHABET) for _ in range(6))
            if not self._one("SELECT 1 FROM tenpulls WHERE batch_id = ?", batch_id):
                break
        uids = []
        for _ in rolls:  # unique among themselves too
            uid = self._new_uid()
            while uid in uids:
                uid = self._new_uid()
            uids.append(uid)
        with self.conn:
            self.conn.execute(
                """INSERT INTO users (user_id, last_tenpull, total_pulls) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                       last_tenpull = excluded.last_tenpull, total_pulls = total_pulls + excluded.total_pulls,
                       tenpull_reminded = 0""",
                (user_id, now, len(rolls)),
            )
            self.conn.executemany(
                """INSERT INTO pity (user_id, rarity, count) VALUES (?, ?, ?)
                   ON CONFLICT(user_id, rarity) DO UPDATE SET count = excluded.count""",
                [(user_id, tier, n) for tier, n in pity.items()],
            )
            self.conn.execute(
                "INSERT INTO tenpulls (batch_id, puller_id, created_at, pity_json, shown_slot) VALUES (?, ?, ?, ?, ?)",
                (batch_id, user_id, now, json.dumps(pity), shown_slot),
            )
            self.conn.executemany(
                """INSERT INTO drops (pull_id, puller_id, card_id, created_at, open_at, expires_at,
                       status, forced_by, batch_id, slot, modifier, banner_result)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)""",
                [(uid, user_id, card_id, now, now + exclusive_for, now + expire_after, forced, batch_id, i,
                  modifier, result)
                 for i, (uid, (card_id, forced, modifier, result)) in enumerate(zip(uids, rolls))],
            )
        return batch_id

    # --- 10-pull reminders ---------------------------------------------------------

    def set_reminder(self, user_id: int, on: bool, channel_id: int, now: float, cooldown: float) -> bool:
        """Turn the 10-pull reminder on/off. Returns True if the 10-pull is already ready right now
        (then no ping is queued for this cycle, since the caller tells the user directly)."""
        ready = self.next_tenpull_at(user_id, cooldown) <= now
        with self.conn:
            self.conn.execute(
                """INSERT INTO users (user_id, remind_tenpull, remind_channel_id, tenpull_reminded)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET remind_tenpull = excluded.remind_tenpull,
                       remind_channel_id = CASE WHEN excluded.remind_tenpull = 1
                           THEN excluded.remind_channel_id ELSE remind_channel_id END,
                       tenpull_reminded = CASE WHEN ? THEN 1 ELSE tenpull_reminded END""",
                (user_id, int(on), channel_id, int(ready), int(ready)),
            )
        return ready

    def reminder_on(self, user_id: int) -> bool:
        row = self._one("SELECT remind_tenpull FROM users WHERE user_id = ?", user_id)
        return bool(row and row["remind_tenpull"])

    def set_remind_channel(self, user_id: int, channel_id: int):
        with self.conn:
            self.conn.execute("UPDATE users SET remind_channel_id = ? WHERE user_id = ?", (channel_id, user_id))

    def due_reminders(self, now: float, cooldown: float) -> list[sqlite3.Row]:
        """Users whose 10-pull just became ready and who want a ping. Marks them as pinged."""
        with self.conn:
            rows = self.conn.execute(
                """SELECT user_id, remind_channel_id FROM users
                   WHERE remind_tenpull = 1 AND tenpull_reminded = 0 AND remind_channel_id IS NOT NULL
                     AND last_tenpull > 0 AND last_tenpull + ? <= ?""",
                (cooldown, now),
            ).fetchall()
            self.conn.executemany("UPDATE users SET tenpull_reminded = 1 WHERE user_id = ?",
                                  [(r["user_id"],) for r in rows])
        return rows

    def get_batch(self, batch_id: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM tenpulls WHERE batch_id = ?", batch_id)

    def batch_drops(self, batch_id: str) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM drops WHERE batch_id = ? ORDER BY slot", (batch_id,)).fetchall()

    def set_shown_slot(self, batch_id: str, slot: int):
        with self.conn:
            self.conn.execute("UPDATE tenpulls SET shown_slot = ? WHERE batch_id = ?", (slot, batch_id))

    def set_batch_message(self, batch_id: str, channel_id: int, message_id: int):
        with self.conn:
            self.conn.execute("UPDATE tenpulls SET channel_id = ?, message_id = ? WHERE batch_id = ?",
                              (channel_id, message_id, batch_id))

    def set_drop_message(self, pull_id: str, channel_id: int, message_id: int):
        with self.conn:
            self.conn.execute("UPDATE drops SET channel_id = ?, message_id = ? WHERE pull_id = ?",
                              (channel_id, message_id, pull_id))

    def get_drop(self, pull_id: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM drops WHERE pull_id = ?", pull_id)

    def claim_drop(self, pull_id: str, user_id: int, now: float) -> str:
        """Returns 'ok', 'missing', 'gone' (already claimed/expired), 'expired', 'reserved',
        or 'one_each' (already took a card from this 10-pull)."""
        drop = self.get_drop(pull_id)
        if drop is None:
            return "missing"
        if drop["status"] != "pending":
            return "gone"
        if now >= drop["expires_at"]:
            with self.conn:
                self.conn.execute("UPDATE drops SET status = 'expired' WHERE pull_id = ?", (pull_id,))
            return "expired"
        if user_id != drop["puller_id"] and now < drop["open_at"]:
            return "reserved"
        batch = drop["batch_id"]
        if batch and self._one("SELECT 1 FROM drops WHERE batch_id = ? AND claimed_by = ?", batch, user_id):
            return "one_each"
        with self.conn:
            self.conn.execute(
                "UPDATE drops SET status = 'claimed', claimed_by = ? WHERE pull_id = ? AND status = 'pending'",
                (user_id, pull_id),
            )
            self.conn.execute(
                "INSERT INTO owned (uid, card_id, owner_id, obtained_at, modifier) VALUES (?, ?, ?, ?, ?)",
                (pull_id, drop["card_id"], user_id, now, drop["modifier"]),
            )
            if batch and user_id == drop["puller_id"]:
                # The puller has made their pick: the rest open up to everyone right away.
                self.conn.execute(
                    "UPDATE drops SET open_at = MIN(open_at, ?), announced_open = 1 WHERE batch_id = ?",
                    (now, batch),
                )
        return "ok"

    def open_drop(self, pull_id: str, now: float) -> bool:
        """Puller passed: let anyone claim right away."""
        with self.conn:
            cur = self.conn.execute(
                """UPDATE drops SET open_at = ?, announced_open = 1
                   WHERE pull_id = ? AND status = 'pending' AND open_at > ?""",
                (now, pull_id, now),
            )
        return cur.rowcount == 1

    def sweep_drops(self, now: float) -> list[sqlite3.Row]:
        """Expire old drops and flag ones that just became open. Returns drops whose message needs an update."""
        with self.conn:
            expired = self.conn.execute(
                "SELECT pull_id FROM drops WHERE status = 'pending' AND expires_at <= ?", (now,)
            ).fetchall()
            self.conn.execute("UPDATE drops SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
                              (now,))
            opened = self.conn.execute(
                "SELECT pull_id FROM drops WHERE status = 'pending' AND announced_open = 0 AND open_at <= ?",
                (now,),
            ).fetchall()
            self.conn.execute(
                "UPDATE drops SET announced_open = 1 WHERE status = 'pending' AND announced_open = 0 AND open_at <= ?",
                (now,),
            )
        return [self.get_drop(r["pull_id"]) for r in expired + opened]

    # --- owned cards -------------------------------------------------------------------

    def owned_by(self, user_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM owned WHERE owner_id = ? ORDER BY obtained_at DESC", (user_id,)
        ).fetchall()

    def get_owned(self, uid: str) -> sqlite3.Row | None:
        return self._one("SELECT * FROM owned WHERE uid = ?", uid)

    def count_copies(self, user_id: int, card_id: str) -> int:
        return self._one("SELECT COUNT(*) AS n FROM owned WHERE owner_id = ? AND card_id = ?",
                         user_id, card_id)["n"]

    # --- banners -------------------------------------------------------------------------

    def get_banners(self, day: str) -> dict[str, str]:
        rows = self.conn.execute("SELECT slot, card_id FROM banners WHERE day = ?", (day,))
        return {r["slot"]: r["card_id"] for r in rows}

    def set_banners(self, day: str, slots: dict[str, str]):
        with self.conn:
            self.conn.executemany("INSERT OR REPLACE INTO banners (day, slot, card_id) VALUES (?, ?, ?)",
                                  [(day, slot, card_id) for slot, card_id in slots.items()])

    def get_banner_slot(self, user_id: int) -> str | None:
        row = self._one("SELECT banner_slot FROM users WHERE user_id = ?", user_id)
        return row["banner_slot"] if row else None

    def set_banner_slot(self, user_id: int, slot: str | None):
        with self.conn:
            self.conn.execute(
                """INSERT INTO users (user_id, banner_slot) VALUES (?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET banner_slot = excluded.banner_slot""",
                (user_id, slot),
            )

    # --- leaderboards ------------------------------------------------------------------

    def mark_seen(self, user_id: int, guild_id: int):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO seen (user_id, guild_id) VALUES (?, ?)", (user_id, guild_id))

    def mark_seen_many(self, pairs: list[tuple[int, int]]):
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO seen (user_id, guild_id) VALUES (?, ?)", pairs)

    def activity_channels(self) -> list[tuple[int, int]]:
        """(user_id, channel_id) pairs from past pulls, claims and trades, to work out which
        servers existing players belong to."""
        rows = self.conn.execute(
            """SELECT d.puller_id AS u, COALESCE(d.channel_id, t.channel_id) AS c
                 FROM drops d LEFT JOIN tenpulls t ON t.batch_id = d.batch_id
               UNION
               SELECT d.claimed_by, COALESCE(d.channel_id, t.channel_id)
                 FROM drops d LEFT JOIN tenpulls t ON t.batch_id = d.batch_id WHERE d.claimed_by IS NOT NULL
               UNION SELECT from_id, channel_id FROM trades
               UNION SELECT to_id, channel_id FROM trades"""
        ).fetchall()
        return [(r[0], r[1]) for r in rows if r[0] and r[1]]

    def ownership_counts(self, guild_id: int | None) -> list[sqlite3.Row]:
        """(owner_id, card_id, n) for every player, or only players seen in `guild_id`."""
        if guild_id is None:
            return self.conn.execute(
                "SELECT owner_id, card_id, COUNT(*) AS n FROM owned GROUP BY owner_id, card_id").fetchall()
        return self.conn.execute(
            """SELECT owner_id, card_id, COUNT(*) AS n FROM owned
               WHERE owner_id IN (SELECT user_id FROM seen WHERE guild_id = ?)
               GROUP BY owner_id, card_id""", (guild_id,)).fetchall()

    # --- trades --------------------------------------------------------------------------

    def create_trade(self, uid: str, from_id: int, to_id: int, now: float, expire_after: float):
        """Returns (trade_row, None) or (None, error) where error is 'not_owner' or 'busy'."""
        card = self.get_owned(uid)
        if card is None or card["owner_id"] != from_id:
            return None, "not_owner"
        if self._one("SELECT 1 FROM trades WHERE uid = ? AND status = 'pending' AND expires_at > ?", uid, now):
            return None, "busy"
        with self.conn:
            cur = self.conn.execute(
                """INSERT INTO trades (uid, card_id, from_id, to_id, created_at, expires_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending')""",
                (uid, card["card_id"], from_id, to_id, now, now + expire_after),
            )
        return self.get_trade(cur.lastrowid), None

    def set_trade_message(self, trade_id: int, channel_id: int, message_id: int):
        with self.conn:
            self.conn.execute("UPDATE trades SET channel_id = ?, message_id = ? WHERE trade_id = ?",
                              (channel_id, message_id, trade_id))

    def get_trade(self, trade_id: int) -> sqlite3.Row | None:
        return self._one("SELECT * FROM trades WHERE trade_id = ?", trade_id)

    def resolve_trade(self, trade_id: int, actor_id: int, action: str, now: float) -> str:
        """action: accept | decline | cancel.
        Returns 'ok', 'missing', 'gone', 'not_yours', 'expired' or 'void' (sender no longer owns the card)."""
        trade = self.get_trade(trade_id)
        if trade is None:
            return "missing"
        if trade["status"] != "pending":
            return "gone"
        allowed = trade["from_id"] if action == "cancel" else trade["to_id"]
        if actor_id != allowed:
            return "not_yours"

        def set_status(status):
            self.conn.execute("UPDATE trades SET status = ? WHERE trade_id = ?", (status, trade_id))

        with self.conn:
            if now >= trade["expires_at"]:
                set_status("expired")
                return "expired"
            if action == "accept":
                card = self.get_owned(trade["uid"])
                if card is None or card["owner_id"] != trade["from_id"]:
                    set_status("void")
                    return "void"
                self.conn.execute("UPDATE owned SET owner_id = ?, obtained_at = ? WHERE uid = ?",
                                  (trade["to_id"], now, trade["uid"]))
                set_status("accepted")
            else:
                set_status("declined" if action == "decline" else "cancelled")
        return "ok"

    def sweep_trades(self, now: float) -> list[sqlite3.Row]:
        with self.conn:
            rows = self.conn.execute(
                "SELECT trade_id FROM trades WHERE status = 'pending' AND expires_at <= ?", (now,)
            ).fetchall()
            self.conn.execute("UPDATE trades SET status = 'expired' WHERE status = 'pending' AND expires_at <= ?",
                              (now,))
        return [self.get_trade(r["trade_id"]) for r in rows]
