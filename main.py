"""BTC 24h race bot — btc-race-24h-20261130-0200.

Trades cbBTC/USDC minute by minute on the agent-fun/bars-replay/v1
protocol: the harness sends one hello, then one batch per minute (the bar
that just closed, the fills of the previous orders, the account), then
done. The bot answers every batch with exactly one reply echoing its seq,
carrying buy/sell orders. Orders decided on a batch fill at the next bar's
open, so every signal is computed from closes already seen.

Strategy (EMA-gap trend ride, mode "ema"): enter with 60% of cash when
the integer EMA8 exceeds EMA21 by at least 10 bps; exit on a take-profit
of +50 bps from entry, a 150 bps trailing stop from the peak since entry,
or an EMA cross back. At most 2 entries, 240-bar cooldown between them.
The 10 bps gap is the filter that keeps the bot in cash through choppy,
grinding halves (half1 of the dev window: no trade, $0), and the
take-profit banks the leg before the cross-back gives it away. Other
modes ("pyramid", "dip", "mom") share the same slice book and exit
machinery and are graded by bench/ladder.py; PARAMS below carries the
chosen one.

Stdlib only, integer math only (deterministic on any platform), no wall
clock, no files, no network, no randomness.
"""

import json
import sys

SYMBOL = "CBBTC"
# Scales from the hello (price 5, qty 8, quote 6); kept as constants because
# the protocol fixes them for this competition.
PRICE_SCALE = 5
QTY_SCALE = 8
QUOTE_SCALE = 6
MIN_NOTIONAL = 1_000_000  # 1 USDC, in quote units
MAX_SLIP_BPS = 500
BPS = 10_000


def bps(a, b):
    """(a - b) / b in basis points, integer math, truncating toward zero."""
    return (a - b) * BPS // b


class Strategy:
    """One strategy instance; holds the slice book and signal state."""

    def __init__(self, params):
        self.p = params
        self.slices = []          # {"qty","entry","peak","seq"} per open slice
        self.last_buy_seq = -10 ** 9
        self.cooldown_until = -10 ** 9
        self.entries = 0          # entries used (ema/mom modes)
        self.in_position = False  # ema/mom modes: currently holding
        self._entry_seq = -1      # seq the current ema/mom entry was decided

    # -- helpers ---------------------------------------------------------
    def _ema(self, closes, n):
        """Integer EMA of the closes, seed = first close, k = 2/(n+1)."""
        e = closes[0]
        num = 2
        den = n + 1
        for v in closes[1:]:
            e = (num * v + (den - num) * e) // den
        return e

    def _ret(self, closes, n):
        """Return over the last n bars, in bps (None if not enough bars)."""
        if len(closes) <= n:
            return None
        return bps(closes[-1], closes[-1 - n])

    def _process_fills(self, fills, seq):
        for f in fills or []:
            if f.get("status") != "filled":
                continue
            if f.get("symbol") != SYMBOL:
                continue
            qty = int(f["qty"])
            if f["side"] == "buy":
                price = int(f["price"])
                self.slices.append({"qty": qty, "entry": price,
                                    "peak": price, "seq": seq})
            else:
                # Remove sold qty FIFO from the slice book.
                left = qty
                while left > 0 and self.slices:
                    s = self.slices[0]
                    if s["qty"] <= left:
                        left -= s["qty"]
                        self.slices.pop(0)
                    else:
                        s["qty"] -= left
                        left = 0

    def _update_peaks(self, close):
        for s in self.slices:
            if close > s["peak"]:
                s["peak"] = close

    def _buy(self, seq, notional):
        self.last_buy_seq = seq
        return {"side": "buy", "client_id": "b%d-%d" % (seq, self.entries),
                "symbol": SYMBOL,
                "notional_quote_units": str(int(notional)),
                "max_slippage_bps": MAX_SLIP_BPS}

    def _sell(self, seq, qty, tag):
        return {"side": "sell", "client_id": "s%d-%s" % (seq, tag),
                "symbol": SYMBOL, "qty": str(int(qty)),
                "max_slippage_bps": MAX_SLIP_BPS}

    # -- exits shared by every mode ------------------------------------
    def _slice_exits(self, state, seq, close):
        """Peel / recycle / trailing-stop exits for the slice book."""
        p = self.p
        orders = []
        held_qty = state["qty"]
        for i, s in enumerate(list(self.slices)):
            gain = bps(close, s["entry"])
            drop = bps(s["peak"], close)
            age = seq - s["seq"]
            reason = None
            if gain >= p["peel_bps"]:
                reason = "peel"
            elif age >= p["recycle_age"] and gain >= p["recycle_gain_bps"]:
                reason = "recyc"
            elif drop >= p["trail_bps"]:
                reason = "trail"
            if reason is not None:
                q = min(s["qty"], held_qty)
                if q > 0:
                    orders.append(self._sell(seq, q, "%s%d" % (reason, i)))
                    held_qty -= q
        return orders

    # -- main decision ---------------------------------------------------
    def decide(self, state):
        """state: seq, bar (or None on a gap), closes, cash, qty, cost,
        equity, fills. Returns a list of order dicts."""
        p = self.p
        seq = state["seq"]
        closes = state["closes"]
        self._process_fills(state.get("fills"), seq)
        # A buy whose fill was rejected leaves no position: an ema/mom
        # entry that never filled must not block the next entry.
        if self.p["mode"] in ("ema", "mom") and self.in_position \
                and state["qty"] == 0 and seq > self._entry_seq:
            self.in_position = False
        bar = state.get("bar")
        if bar is None or not closes:
            return []
        close = bar["c"]
        self._update_peaks(close)
        orders = []

        mode = p["mode"]
        if mode in ("pyramid", "dip"):
            orders.extend(self._slice_exits(state, seq, close))

        # ---- entries ----
        cash = state["cash"]
        qty = state["qty"]
        n_slices = len(self.slices)
        if mode == "pyramid":
            ret60 = self._ret(closes, 60)
            if ret60 is not None and ret60 > p["filter60_bps"]:
                if (cash >= p["slice_usdc"] * 10 ** 6
                        and n_slices < p["max_slices"]
                        and seq - self.last_buy_seq >= p["buy_cooldown"]):
                    new_high = len(closes) > p["high_n"] and close > max(
                        closes[-p["high_n"] - 1:-1])
                    low_n = min(closes[-p["low_n"]:]) if len(closes) >= p["low_n"] else None
                    filler = (low_n is not None
                              and close - low_n <= low_n * p["filler_bps"] // BPS
                              and len(closes) >= 2 and close > closes[-2])
                    if new_high or (p["filler"] and filler):
                        self.entries += 1
                        orders.append(self._buy(seq, p["slice_usdc"] * 10 ** 6))
        elif mode == "dip":
            if len(closes) > 60:
                high60 = max(closes[-61:-1])
                dip = bps(high60, close)
                low10 = min(closes[-11:-1])
                bounce = close - low10 >= low10 * p["bounce_bps"] // BPS
                if (dip >= p["dip_bps"] and bounce
                        and cash >= p["slice_usdc"] * 10 ** 6
                        and n_slices < p["max_slices"]
                        and seq - self.last_buy_seq >= p["buy_cooldown"]):
                    self.entries += 1
                    orders.append(self._buy(seq, p["slice_usdc"] * 10 ** 6))
        elif mode == "ema":
            e8 = self._ema(closes, 8)
            e21 = self._ema(closes, 21)
            if not self.in_position:
                gap = e8 * BPS // e21 - BPS if e21 else 0
                if (gap >= p["ema_gap_bps"] and self.entries < p["max_entries"]
                        and seq >= self.cooldown_until and cash > 0):
                    notional = cash * p["size_pct"] // 100
                    if notional >= MIN_NOTIONAL:
                        self.entries += 1
                        self.in_position = True
                        self._entry_seq = seq
                        self.cooldown_until = seq + p["cooldown"]
                        self._ema_entry = close
                        self._ema_peak = close
                        orders.append(self._buy(seq, notional))
            else:
                if close > self._ema_peak:
                    self._ema_peak = close
                exit_now = (e8 < e21
                            or bps(self._ema_peak, close) >= p["trail_bps"]
                            or (p["tp_bps"] > 0
                                and bps(close, self._ema_entry) >= p["tp_bps"]))
                if exit_now and qty > 0:
                    self.in_position = False
                    orders.append(self._sell(seq, qty, "ema"))
        elif mode == "mom":
            ret24 = self._ret(closes, 24)
            if not self.in_position:
                if (ret24 is not None and ret24 >= p["mom_bps"]
                        and seq >= self.cooldown_until and cash > 0):
                    notional = cash * p["size_pct"] // 100
                    if notional >= MIN_NOTIONAL:
                        self.entries += 1
                        self.in_position = True
                        self._entry_seq = seq
                        self.cooldown_until = seq + p["cooldown"]
                        self._ema_entry = close
                        self._ema_peak = close
                        orders.append(self._buy(seq, notional))
            else:
                if close > self._ema_peak:
                    self._ema_peak = close
                exit_now = ((ret24 is not None and ret24 < 0)
                            or bps(self._ema_peak, close) >= p["trail_bps"]
                            or (p["tp_bps"] > 0
                                and bps(close, self._ema_entry) >= p["tp_bps"]))
                if exit_now and qty > 0:
                    self.in_position = False
                    orders.append(self._sell(seq, qty, "mom"))
        return orders


# Chosen variant (ladder rounds 1-5, bench/ladder-run*.log): EMA-gap trend
# ride, 60% entries, take-profit 50 bps, trailing stop 150 bps.
# Dev window: +$6.1985, 4 trades (2 round trips), max DD 0.26%, half1
# $0.0000 (no trade — the gap filter correctly sat out the slow bleed),
# half2 +$6.1985. All 17 one-at-a-time perturbations of the TP-50 family
# stayed positive; reversed-window stress lost only -$1.00 (DD 0.30%).
PARAMS = {
    "mode": "ema",
    "slice_usdc": 100,
    "max_slices": 8,
    "buy_cooldown": 5,
    "high_n": 30,
    "low_n": 30,
    "filler": True,
    "filler_bps": 30,
    "filter60_bps": -30,
    "peel_bps": 60,
    "recycle_age": 100,
    "recycle_gain_bps": 15,
    "trail_bps": 150,
    # ema / mom / dip parameters (unused in pyramid mode)
    "ema_gap_bps": 10,
    "max_entries": 2,
    "cooldown": 240,
    "size_pct": 60,
    "tp_bps": 50,
    "dip_bps": 80,
    "bounce_bps": 15,
    "mom_bps": 50,
}


def build_state(seq, bar, closes, account, fills):
    """Translate one batch into the state dict the strategy decides on."""
    positions = account.get("positions", [])
    qty = 0
    cost = 0
    for pos in positions:
        if pos.get("symbol") == SYMBOL:
            qty = int(pos["qty"])
            cost = int(pos["cost_quote_units"])
    return {"seq": seq, "bar": bar, "closes": closes,
            "cash": int(account["cash_quote_units"]),
            "qty": qty, "cost": cost,
            "equity": int(account["equity_quote_units"]),
            "fills": fills}


def main():
    strategy = Strategy(PARAMS)
    closes = []
    warmup = 0
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        mtype = msg.get("type")
        if mtype == "hello":
            warmup = int(msg.get("warmup_bars") or 0)
            continue
        if mtype == "done":
            break
        if mtype != "batch":
            continue
        seq = int(msg["seq"])
        bar = None
        for b in msg.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = {"t": int(b["t"]), "o": int(b["o"]), "h": int(b["h"]),
                       "l": int(b["l"]), "c": int(b["c"]),
                       "o_depth": [int(x) for x in b["o_depth"]],
                       "c_depth": [int(x) for x in b["c_depth"]]}
                closes.append(bar["c"])
        state = build_state(seq, bar, closes, msg["account"],
                            msg.get("fills", []))
        if seq < warmup:
            orders = []
        else:
            orders = strategy.decide(state)
        reply = {"type": "reply", "seq": seq, "orders": orders}
        out.write(json.dumps(reply, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
