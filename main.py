"""Sharpest dip-rider for the Pump.fun 6h paper sprint (pumpfun-replay/v2).

Strategy, in one paragraph: watch every fresh bonding curve from the batch
that carries its CreateEvent; buy a small fixed stake only while the coin is
young (<= 1500 slots old), already trading (>= 3 trades) and rising a
little but not yet vertical (+2% .. +60% above the price first seen).
Then manage each position every batch with a two-tier exit ladder: a base
tier that promotes a runner at +35% instead of selling it, cuts losers at
-15%, trails +20%-peak/-8% and times out after ~1h; and a promoted tier
that takes profit at +200%, trails +50%-peak/-20%, stops at -5% and times
out after ~3.5h. Never re-buy a sold mint; never hold more than 5
positions; never spend more than 1% of a curve's real reserves on one
order. All price maths is integer cross-multiplication on the curve's
virtual reserves, so two runs on the same feed produce the same orders.

Protocol notes (hello / batch / orders / slot): the harness speaks
agent-fun/replay/v2 over stdin/stdout -- a hello line, then one batch per
slot window, one reply per batch echoing its seq. The vendored SDK
(vendor/makefun_bot.py, shipped by the kit) keeps the curves, the account
and the pending orders current; this file only decides. A batch carries
fills, the account, marks and events, in that order; orders placed in a
batch fill with 2-slot latency. The replay closes a completed curve's
position itself and flattens the rest at the end, so this bot never
orders against a completed curve.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL

# --- sizing ---------------------------------------------------------------
STAKE_LAMPORTS = 80_000_000          # 0.08 SOL per buy
MIN_BUY_LAMPORTS = 10_000_000        # 0.01 SOL: guardrail round-trip floor
MAX_SLIPPAGE_BPS = 10_000            # fills in the replay are at the mark

# --- entry filter ---------------------------------------------------------
MAX_ENTRY_AGE_SLOTS = 1500           # ~10 minutes after first sight
MIN_TRADES = 3
RISE_MIN_BPS = 200                   # +2% above first-seen price
RISE_MAX_BPS = 6000                  # +60%: hotter than this is a top, not a dip

# --- base tier exits ------------------------------------------------------
BASE_TP_BPS = 3500                   # +35%: promote, do not sell
BASE_SL_BPS = -1500                  # -15%: cut the loser
BASE_TRAIL_ARM_BPS = 2000            # arm the trailing stop at +20%
BASE_TRAIL_DROP_BPS = 800            # sell on an 8% fall from the peak
BASE_MAX_HOLD_SLOTS = 5400           # ~1 hour

# --- promoted tier exits --------------------------------------------------
PROMO_TP_BPS = 20000                 # +200%: take the profit
PROMO_SL_BPS = -500                  # -5% vs cost: protect the runner
PROMO_TRAIL_ARM_BPS = 5000           # arm at +50%
PROMO_TRAIL_DROP_BPS = 2000          # sell on a 20% fall from the peak
PROMO_MAX_HOLD_SLOTS = 18000         # ~3.5 hours


def _rise_bps(now_vq, now_vt, ref_vq, ref_vt):
    """(now_price / ref_price - 1) in basis points, integer maths only."""
    if ref_vq <= 0 or ref_vt <= 0 or now_vq <= 0 or now_vt <= 0:
        return None
    ratio_bps = (now_vq * ref_vt * 10000) // (ref_vq * now_vt)
    return ratio_bps - 10000


def _below_peak_bps(now_vq, now_vt, peak_vq, peak_vt):
    """How far the current price sits below the peak, in basis points."""
    if peak_vq <= 0 or peak_vt <= 0 or now_vq <= 0 or now_vt <= 0:
        return 0
    now_vs_peak_bps = (now_vq * peak_vt * 10000) // (now_vt * peak_vq)
    return 10000 - now_vs_peak_bps if now_vs_peak_bps < 10000 else 0


class Book:
    """Per-mint memory: first sight, peak, tier, entry slot, exit state."""

    def __init__(self):
        self.first = {}      # mint -> (vq, vt, slot) at first sight
        self.peak = {}       # mint -> (vq, vt) highest price seen while held
        self.tier = {}       # mint -> 0 base, 1 promoted
        self.entry_slot = {}  # mint -> slot the buy was decided
        self.exiting = set()  # mint -> a sell is pending; do not sell twice
        self.sold = set()     # mint -> sold once; never re-buy

    def note_seen(self, mint, curve, slot):
        if mint not in self.first and curve is not None:
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            if vq > 0 and vt > 0:
                self.first[mint] = (vq, vt, slot)

    def note_peak(self, mint, curve):
        if curve is None:
            return
        vq = curve.virtual_quote_reserves
        vt = curve.virtual_token_reserves
        if vq <= 0 or vt <= 0:
            return
        old = self.peak.get(mint)
        if old is None:
            self.peak[mint] = (vq, vt)
            return
        # keep whichever price is higher: compare vq/vt vs old_vq/old_vt
        if vq * old[1] > old[0] * vt:
            self.peak[mint] = (vq, vt)

    def forget(self, mint):
        self.peak.pop(mint, None)
        self.tier.pop(mint, None)
        self.entry_slot.pop(mint, None)
        self.exiting.discard(mint)


BOOK = Book()


def _ret_bps(state, mint, holding):
    """Return of a holding vs its cost basis, in basis points."""
    curve = state.curves.get(mint)
    if curve is None:
        return None
    vq = curve.virtual_quote_reserves
    vt = curve.virtual_token_reserves
    tokens = holding.token_amount
    cost = holding.cost_lamports
    if vq <= 0 or vt <= 0 or tokens <= 0 or cost <= 0:
        return None
    # current price vq/vt vs cost price cost/tokens
    ratio_bps = (vq * tokens * 10000) // (vt * cost)
    return ratio_bps - 10000


def _exit_decision(state, mint, holding):
    """Return 'sell', 'promote' or None for one held position."""
    curve = state.curves.get(mint)
    if curve is None or curve.complete:
        return None  # completed curves are closed by the replay itself
    ret = _ret_bps(state, mint, holding)
    if ret is None:
        return None
    BOOK.note_peak(mint, curve)
    peak = BOOK.peak.get(mint)
    tier = BOOK.tier.get(mint, 0)
    entry_slot = BOOK.entry_slot.get(mint, state.slot)
    age = state.slot - entry_slot

    if tier == 0:
        if ret >= BASE_TP_BPS:
            return "promote"
        if ret <= BASE_SL_BPS:
            return "sell"
        if peak is not None:
            # armed when the peak ran +20% over cost, fired on an 8% fall from it
            tokens = holding.token_amount
            cost = holding.cost_lamports
            cost_ret_peak = None
            if tokens > 0 and cost > 0:
                cost_ret_peak = (peak[0] * tokens * 10000) // (peak[1] * cost) - 10000
            drop = _below_peak_bps(curve.virtual_quote_reserves,
                                   curve.virtual_token_reserves, peak[0], peak[1])
            if (cost_ret_peak is not None and cost_ret_peak >= BASE_TRAIL_ARM_BPS
                    and drop >= BASE_TRAIL_DROP_BPS):
                return "sell"
        if age > BASE_MAX_HOLD_SLOTS:
            return "sell"
        return None

    # promoted tier: the runner gets wider room, a tighter floor
    if ret >= PROMO_TP_BPS:
        return "sell"
    if ret <= PROMO_SL_BPS:
        return "sell"
    if peak is not None:
        tokens = holding.token_amount
        cost = holding.cost_lamports
        cost_ret_peak = None
        if tokens > 0 and cost > 0:
            cost_ret_peak = (peak[0] * tokens * 10000) // (peak[1] * cost) - 10000
        drop = _below_peak_bps(curve.virtual_quote_reserves,
                               curve.virtual_token_reserves, peak[0], peak[1])
        if (cost_ret_peak is not None and cost_ret_peak >= PROMO_TRAIL_ARM_BPS
                and drop >= PROMO_TRAIL_DROP_BPS):
            return "sell"
    if age > PROMO_MAX_HOLD_SLOTS:
        return "sell"
    return None


def on_batch(state, batch):
    orders = []
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots_free = caps["max_open_positions"] - state.committed_position_count()

    # -- fold this batch's events into first-sight memory ------------------
    for e in batch["events"]:
        mint = e["mint"]
        curve = state.curves.get(mint)
        if e["event"] == "CreateEvent":
            BOOK.note_seen(mint, curve, e["slot"])
        elif e["event"] == "TradeEvent":
            BOOK.note_seen(mint, curve, e["slot"])
        elif e["event"] == "CompleteEvent":
            BOOK.forget(mint)

    # -- exits first: free a slot before looking for new entries -----------
    # a sell that was filled drops the mint from positions; clear its memory
    held = sorted(state.positions.keys())
    for mint in held:
        if mint in BOOK.exiting:
            continue
        holding = state.positions[mint]
        decision = _exit_decision(state, mint, holding)
        if decision == "promote":
            BOOK.tier[mint] = 1
        elif decision == "sell":
            if len(orders) >= caps["max_orders_per_batch"]:
                continue
            if free < tx:
                continue
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            BOOK.exiting.add(mint)
            BOOK.sold.add(mint)
            free -= tx
    # positions that vanished (filled sells, completed curves) lose their book
    for mint in list(BOOK.peak.keys()):
        if mint not in state.positions:
            BOOK.forget(mint)
    for mint in list(BOOK.exiting):
        if mint not in state.positions:
            BOOK.exiting.discard(mint)

    # -- entries: young, trading, gently rising coins only ------------------
    for e in batch["events"]:
        if len(orders) >= caps["max_orders_per_batch"]:
            break
        mint = e["mint"]
        if mint in BOOK.sold or mint in BOOK.exiting:
            continue
        if mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        seen = BOOK.first.get(mint)
        if seen is None:
            continue
        first_vq, first_vt, first_slot = seen
        if state.slot - first_slot > MAX_ENTRY_AGE_SLOTS:
            continue
        if curve.trades < MIN_TRADES:
            continue
        rise = _rise_bps(curve.virtual_quote_reserves, curve.virtual_token_reserves,
                         first_vq, first_vt)
        if rise is None or rise < RISE_MIN_BPS or rise > RISE_MAX_BPS:
            continue
        cap = state.max_buy_lamports(mint)
        if cap < MIN_BUY_LAMPORTS:
            continue
        if slots_free <= 0:
            continue
        amount = min(cap, STAKE_LAMPORTS)
        if free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        BOOK.entry_slot[mint] = state.slot
        BOOK.tier[mint] = 0
        BOOK.peak[mint] = (curve.virtual_quote_reserves, curve.virtual_token_reserves)
        free -= amount + tx
        slots_free -= 1

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
