"""Doing a pull: checks, shop boosts, rolling and posting. Used by commands and shop tickets."""
import logging

import discord

import banners
import config
import effects
import gacha
import ui
from core import CARDS_BY_ID, store

log = logging.getLogger("tapgg")
FLOOR_TICKETS = (("ur_ticket", "UR"), ("ssr_ticket", "SSR"), ("sr_voucher", "SR"))


def blocked(user_id: int, pulls: int, now: float) -> str | None:
    """Why this user can't pull right now (admin lockout, or Ransomware they can't pay), else None."""
    if locked := ui.lockout_text(user_id, now):
        return locked
    ransom = store.get_effect(user_id, "ransom", now)
    if ransom:
        toll = effects.RANSOM_TOLL * pulls
        if store.get_carats(user_id) < toll:
            return (f"🦠 **Air Shakur's Ransomware** demands {config.CARAT_EMOJI} **{toll}** Carats per "
                    f"{'10-pull' if pulls > 1 else 'pull'}, and you can't pay. "
                    f"It wears off <t:{int(ransom['until'])}:R>.")
    return None


def pay_toll(user_id: int, pulls: int, now: float) -> str | None:
    """Pay the Ransomware toll if there is one. Call right after blocked() said OK."""
    ransom = store.get_effect(user_id, "ransom", now)
    if not ransom:
        return None
    toll = effects.RANSOM_TOLL * pulls
    store.transfer_carats(user_id, ransom["other_id"], toll)
    return (f"🦠 Air Shakur's Ransomware took {config.CARAT_EMOJI} **{toll}** from <@{user_id}>, "
            f"paid to <@{ransom['other_id']}>.")


def _take_boosts(user_id: int, now: float, banner) -> tuple[dict, list[str]]:
    boosts, used = {}, []
    for kind, rarity in FLOOR_TICKETS:  # only the best one is used per pull
        if store.use_charge(user_id, kind):
            boosts["min_rarity"] = rarity
            used.append(kind)
            break
    if store.use_charge(user_id, "clover"):
        boosts["sr_bonus"] = effects.CLOVER_SR_BONUS
        used.append("clover")
    if store.use_charge(user_id, "glass"):
        boosts["finish_guaranteed"] = True
        used.append("glass")
    mult = effects.finish_multiplier(user_id, now)
    if mult > 1:
        boosts["finish_mult"] = mult
        used += [k for k in ("polish", "luck") if store.get_effect(user_id, k, now)]
    if banner and store.get_effect(user_id, "fatelock", now):
        boosts["fate_lock"] = True
    return boosts, used


def _roll(user_id: int, pity: dict, now: float, banner):
    boosts, used = _take_boosts(user_id, now, banner)
    (card_id, forced_by, modifier, result), pity = banners.roll_one(pity, banner, boosts=boosts)
    if boosts.get("fate_lock") and result is not None:  # only spent when the 50/50 actually happened
        store.use_charge(user_id, "fatelock")
        used.append("fatelock")
    return (card_id, forced_by, modifier, result, ",".join(used) or None), pity


def single(user_id: int, guild_id: int | None, now: float, touch_cooldown: bool = True):
    """Roll and save one pull. No awaits inside, so it's atomic. Returns the drop row."""
    banner = banners.active(user_id, now)
    roll, pity = _roll(user_id, store.get_pity(user_id), now, banner)
    card_id, forced_by, modifier, result, used = roll
    next_at = (now + effects.pull_cooldown(user_id, guild_id, now) if touch_cooldown
               else effects.next_pull_at(user_id, guild_id, now))
    drop = store.create_drop(user_id, card_id, pity, forced_by, now,
                             config.CLAIM_EXCLUSIVE_SECONDS, config.CLAIM_EXPIRE_SECONDS,
                             modifier=modifier, banner_result=result, touch_cooldown=touch_cooldown,
                             next_at=next_at, used_items=used)
    log.info("%s pulled %s %s%s%s%s%s", user_id, drop["pull_id"], card_id,
             f" via {forced_by} pity" if forced_by else "", f" {modifier}" if modifier else "",
             f" banner:{result}" if result else "", f" items:{used}" if used else "")
    return drop


def ten(user_id: int, guild_id: int | None, now: float, touch_cooldown: bool = True):
    """Roll and save a 10-pull. Returns (batch_id, rolls)."""
    pity = store.get_pity(user_id)
    banner = banners.active(user_id, now)
    rolls = []
    for _ in range(config.TENPULL_SIZE):
        roll, pity = _roll(user_id, pity, now, banner)
        rolls.append(roll)
    # Open the viewer on the best card (rarity first, then finish).
    best = max(range(len(rolls)), key=lambda i: (gacha.RANK[CARDS_BY_ID[rolls[i][0]].rarity],
                                                  gacha.FINISH_ORDER.index(rolls[i][2])))
    next_at = (now + effects.tenpull_cooldown(user_id, guild_id, now) if touch_cooldown
               else effects.next_tenpull_at(user_id, guild_id, now))
    batch_id = store.create_tenpull(user_id, rolls, pity, now, config.CLAIM_EXCLUSIVE_SECONDS,
                                    config.CLAIM_EXPIRE_SECONDS, shown_slot=best,
                                    touch_cooldown=touch_cooldown, next_at=next_at)
    log.info("%s 10-pulled %s: %s", user_id, batch_id, [r[0] for r in rolls])
    return batch_id, rolls


def hype_line(user, pulled: list[tuple[str, str | None]], ten: bool = False) -> str | None:
    """Big shout-out text above the embed for URs and Shiny finishes."""
    who = f"{user.mention}'s 10-pull has" if ten else f"{user.mention} PULLED"
    if any(rarity == "UR" for rarity, _ in pulled):
        return f"👑 **{who} A UR!!** 👑"
    if any(mod == "shiny" for _, mod in pulled):
        return f"✨ **{who} A SHINY!!** ✨"
    return None


def _content(*parts):
    return "\n".join(p for p in parts if p) or None


async def post_single(send, user, drop, now: float, toll: str | None = None, prefix: str | None = None):
    """send: message.reply or channel.send."""
    card = CARDS_BY_ID[drop["card_id"]]
    sent = await send(
        content=_content(prefix, hype_line(user, [(card.rarity, drop["modifier"])]), toll),
        embed=ui.pull_embed(drop, now),
        file=ui.card_file(card),
        view=ui.pull_view(drop, now),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    store.set_drop_message(drop["pull_id"], sent.channel.id, sent.id)
    return sent


async def post_ten(send, user, batch_id: str, rolls, now: float, toll: str | None = None,
                   prefix: str | None = None):
    embed, file, view = ui.tenpull_payload(batch_id, now=now)
    sent = await send(
        content=_content(prefix, hype_line(user, [(CARDS_BY_ID[r[0]].rarity, r[2]) for r in rolls], ten=True), toll),
        embed=embed, file=file, view=view,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    store.set_batch_message(batch_id, sent.channel.id, sent.id)
    return sent
