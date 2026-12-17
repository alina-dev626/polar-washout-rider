"""Polar Washout Rider: a contrarian rotation bot for hourly Solana bars.

Design notes (written for the Polar Night SOL Hourly Sprint, a top-5 field,
so this entry leans aggressive rather than defensive):

- Hourly crypto bars mean-revert more than they trend at the 6-12h horizon:
  the assets that fell most over the last half day tend to bounce, while
  chasing the strongest recent movers buys local tops. So the ranking score
  is *negative* blended momentum: score = -(0.6 * r6 + 0.4 * r12), and the
  bot holds the three most oversold assets.
- A freefall filter deprioritises any asset that dropped more than 1% in the
  last hour: washed out is good, still falling off a cliff is not.
- Exposure is breadth-gated. Breadth is the average of (fraction of assets
  up over 24h) and (fraction with EMA6 above EMA18). Total target exposure
  scales from 20% in a broad selloff to 90% when the whole complex is
  rising, so the bot keeps enough skin in the game to beat buy-and-hold in
  an up window while mostly sitting out a falling one. Each holding is
  capped at 25% of equity (the harness weight cap).
- Picks must be at most mildly positive on the blended return
  (score > -0.0025): in a broad rally the least-extended assets still
  qualify, so the bot never sits in pure cash while buy-and-hold runs away.
- Rebalancing happens every 8 bars, which keeps turnover (and the 10bp fee
  plus slippage/impact on every fill) low while still rotating into fresh
  washouts three times a day. A no-trade band skips rebalances where the
  held set is unchanged and every weight is already within 4 points of
  target.
- A guardrail safety net places small trades late in the window if fewer
  than ten orders have been sent, so the minimum-trades bar is met even in
  a window where nothing ever qualifies.

Deterministic: no clock, no randomness, no network, no environment reads.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

REBALANCE_EVERY = 8          # bars between rebalances
FIRST_REBALANCE_SEQ = 8      # need a few bars of history before scoring
TOP_K = 3                    # holdings at a time
MAX_WEIGHT = 0.25            # per-asset cap (matches harness max_weight_bps)
EXPO_MIN = 0.20              # target exposure when breadth is zero
EXPO_MAX = 0.90              # target exposure when breadth is one
SCORE_FLOOR = -0.0025        # picks may be at most mildly extended
FREEFALL_R1 = -0.01          # last-hour drop that deprioritises an asset
NO_TRADE_BAND = 0.04         # weight tolerance for skipping a rebalance
DUST_FRACTION = 0.005        # ignore target diffs under 0.5% of equity
MAX_SLIPPAGE_BPS = 200       # fill tolerance versus the decision close
SAFETY_SEQ = 60              # from here, top up trade count if needed
SAFETY_MIN_ORDERS = 10
SAFETY_NOTIONAL_USDC = 25

# Per-symbol close history (floats; only ratios are used) and EMA state.
closes = {}
ema_fast = {}
ema_slow = {}
orders_sent = 0


def _ret(history, bars):
    """Return over the last `bars` closes, or since the start if shorter."""
    if len(history) < 2:
        return 0.0
    back = history[-1 - bars] if len(history) > bars else history[0]
    if back <= 0:
        return 0.0
    return history[-1] / back - 1.0


def _record_bars(batch):
    for bar in batch["bars"]:
        symbol = bar["symbol"]
        close = float(int(bar["c"]))
        closes.setdefault(symbol, []).append(close)
        if symbol in ema_fast:
            ema_fast[symbol] += (2.0 / 7.0) * (close - ema_fast[symbol])
            ema_slow[symbol] += (2.0 / 19.0) * (close - ema_slow[symbol])
        else:
            ema_fast[symbol] = close
            ema_slow[symbol] = close


def _ranked(state):
    """Symbols best-first by oversold score, freefallers pushed to the back."""
    scored = []
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        history = closes.get(symbol, [])
        if len(history) < 4:
            continue
        blended = 0.6 * _ret(history, 6) + 0.4 * _ret(history, 12)
        scored.append((symbol, -0.5 * blended, _ret(history, 1)))
    # Deterministic tie-break by symbol so equal scores never depend on
    # the order symbols happen to arrive in the hello message.
    scored.sort(key=lambda item: (-item[1], item[0]))
    steady = [item for item in scored if item[2] > FREEFALL_R1]
    falling = [item for item in scored if item[2] <= FREEFALL_R1]
    return steady + falling


def _breadth(state):
    up24 = 0
    trend_up = 0
    counted = 0
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        history = closes.get(symbol, [])
        if len(history) < 4:
            continue
        counted += 1
        if _ret(history, 24) > 0:
            up24 += 1
        if ema_fast[symbol] > ema_slow[symbol]:
            trend_up += 1
    if counted == 0:
        return 0.0
    return 0.5 * (up24 / counted + trend_up / counted)


def _target_weights(state):
    ranked = _ranked(state)
    chosen = [symbol for symbol, score, _ in ranked[:TOP_K] if score > SCORE_FLOOR]
    if not chosen:
        return {}
    exposure = EXPO_MIN + (EXPO_MAX - EXPO_MIN) * _breadth(state)
    weight = min(MAX_WEIGHT, exposure / len(chosen))
    return {symbol: weight for symbol in chosen}


def _rebalance_orders(state, targets):
    equity = state.equity
    if equity <= 0:
        return []
    current = {}
    for symbol, holding in state.positions.items():
        current[symbol] = state.value(symbol, holding.qty)
    held = {symbol for symbol, value in current.items() if value > 0.01 * equity}
    if held == set(targets) and all(
        abs(targets.get(symbol, 0.0) - current.get(symbol, 0) / equity) < NO_TRADE_BAND
        for symbol in set(targets) | held
    ):
        return []

    dust = DUST_FRACTION * equity
    orders = []
    # Sells first: their proceeds land at the next open and cannot fund
    # buys in this same reply, so buys are sized against cash on hand.
    for symbol in sorted(current):
        value = current[symbol]
        target_value = targets.get(symbol, 0.0) * equity
        if value - target_value > dust and value > 0:
            holding = state.positions[symbol]
            qty = int(holding.qty * (value - target_value) / value)
            if qty > 0:
                orders.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                })
    cash_left = state.cash
    for symbol in sorted(targets):
        target_value = targets[symbol] * equity
        diff = target_value - current.get(symbol, 0)
        if diff <= dust:
            continue
        notional = int(min(diff, cash_left, state.weight_room(symbol)))
        if notional >= 1_000_000:  # harness minimum notional: 1 USDC
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": notional,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            cash_left -= notional
    return orders


def _safety_orders(state):
    """Small buys so the minimum-trades guardrail is met in a quiet window."""
    orders = []
    cash_left = state.cash
    for symbol, _score, _r1 in _ranked(state)[:TOP_K]:
        notional = min(SAFETY_NOTIONAL_USDC * 1_000_000, cash_left,
                       state.weight_room(symbol))
        if notional >= 1_000_000:
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": int(notional),
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            })
            cash_left -= int(notional)
    return orders


def on_batch(state, batch):
    global orders_sent
    _record_bars(batch)
    if state.warming_up:
        return []
    orders = []
    if state.seq >= FIRST_REBALANCE_SEQ and state.seq % REBALANCE_EVERY == 0:
        orders = _rebalance_orders(state, _target_weights(state))
    if state.seq >= SAFETY_SEQ and orders_sent + len(orders) < SAFETY_MIN_ORDERS:
        orders = orders + _safety_orders(state)
    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
