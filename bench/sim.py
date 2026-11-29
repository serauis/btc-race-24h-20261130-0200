"""Exact-fill simulator of the agent-fun/bars-replay/v1 replay for
btc-race-24h-20261130-0200.

A faithful Python port of the fill model in the kit's harness source
(sim/bars/engine.ts): constant-product pool impact against the bar's open
depth, 4 bps fee, 2 bps modelled slippage, integer truncation everywhere
(Python ints are arbitrary precision, matching BigInt).

The engine drives a `decide(state) -> orders` callback, one batch per bar,
exactly like the lockstep replay: orders decided on batch k fill at bar
k+1's open, in reply order, walking one pool per open. At the end of the
window the position is flattened at the last close against its depth.

Validation targets (from `grade-local --driver process`, confirmed
independently in this repo's bench/grade-baselines.log):
  buy-and-hold  -2.768185 USDC
  momentum      -3.262095 USDC
"""

import gzip
import json
import math

BPS = 10000
FEE_BPS = 4
SLIP_BPS = 2
QUOTE_SCALE = 6
PRICE_SCALE = 5
QTY_SCALE = 8
CAPITAL = 1_000_000_000          # 1,000 USDC in quote units
MIN_NOTIONAL = 1_000_000         # 1 USDC
MAX_WEIGHT_BPS = 10000
MAX_ORDERS = 16
UNIT = 10 ** 6                   # USDC_DECIMALS: pool amounts are scaled by 1e6

KIT_BARS = (
    "/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-kit/"
    "btc-race-24h-20261130-0200-kit/dataset/bars/CBBTC.ndjson.gz"
)


def load_bars(path=KIT_BARS):
    bars = []
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            bars.append({
                "t": r["t"],
                "o": int(r["o"]), "h": int(r["h"]),
                "l": int(r["l"]), "c": int(r["c"]),
                "o_depth": [int(x) for x in r["o_depth"]],
                "c_depth": [int(x) for x in r["c_depth"]],
            })
    return bars


def bars_value(qty, price):
    """Quote units qty is worth at price (the protocol's value())."""
    return qty * price * 10 ** QUOTE_SCALE // 10 ** (QTY_SCALE + PRICE_SCALE)


class BarsPool:
    """One symbol's pool at one open: constant-product hops in series.

    Direct port of sim/bars/engine.ts BarsPool. State is the quote side y
    (yn/yd, reduced) against invariant x*y = D^2 (kn/kd).
    """

    def __init__(self, yn, yd, kn, kd, unit):
        g = math.gcd(yn, yd)
        self.yn, self.yd = yn // g, yd // g
        self.kn, self.kd = kn, kd
        self.unit = unit

    @staticmethod
    def of(depth, quote_scale=QUOTE_SCALE):
        d = [x * 10 ** quote_scale for x in depth]
        prod = 1
        for x in d:
            prod *= x
        total = 0
        for i in range(len(d)):
            p = 1
            for j, x in enumerate(d):
                if j != i:
                    p *= x
            total += p
        g = math.gcd(prod, total)
        return BarsPool(prod // g, total // g,
                        (prod // g) ** 2, (total // g) ** 2, UNIT)

    def buy(self, spend):
        yn2 = self.yn + spend * self.unit * self.yd
        num = self.yn * yn2 * self.kd
        den = self.yd * self.yd * self.kn
        return num, den, BarsPool(yn2, self.yd, self.kn, self.kd, self.unit)

    def sell(self, value):
        t = self.kn * self.yd + value * self.unit * self.yn * self.kd
        num = t * self.yd
        den = self.kd * self.yn * self.yn
        return num, den, BarsPool(self.kn * self.yn, t, self.kn, self.kd, self.unit)


def buy_fill(notional, open_price, pool):
    spend = notional * (BPS - FEE_BPS) // BPS
    num, den, after = pool.buy(spend)
    price = open_price * (BPS + SLIP_BPS) * num // (BPS * den)
    qty = spend * 10 ** (QTY_SCALE + PRICE_SCALE) // (price * 10 ** QUOTE_SCALE)
    return {"price": price, "spend": spend, "fee": notional - spend,
            "qty": qty, "after": after}


def sell_fill(qty, open_price, pool):
    num, den, after = pool.sell(bars_value(qty, open_price))
    slipped = open_price * (BPS - SLIP_BPS) * den // (BPS * num)
    price = slipped if slipped >= 1 else 1
    gross = bars_value(qty, price)
    proceeds = gross * (BPS - FEE_BPS) // BPS
    return {"price": price, "gross": gross, "fee": gross - proceeds,
            "proceeds": proceeds, "after": after}


class Engine:
    """The lockstep replay. `decide` is called once per batch with a state
    dict and must return a list of order dicts:
      buy:  {"side","client_id","symbol","notional_quote_units","max_slippage_bps"}
      sell: {"side","client_id","symbol","qty","max_slippage_bps"}
    Amounts are ints (quote units for buys, base units for sells).
    """

    def __init__(self, bars):
        self.bars = bars
        self.cash = CAPITAL
        self.qty = 0
        self.cost = 0
        self.used_ids = set()
        self.pending = []
        self.equity_points = []   # (seq, equity_units)
        self.trades = 0
        self.fees = 0
        self.rejected = []
        self.closes = []
        self.fills_log = []

    def equity_now(self, close):
        e = self.cash
        if self.qty > 0:
            e += bars_value(self.qty, close)
        return e

    def _decide(self, orders, seq, close, is_last):
        """The decision checks of engine.ts decide(), in order."""
        equity = self.equity_now(close)
        buys = 0
        bought = 0
        sold = 0
        held_value = bars_value(self.qty, close) if self.qty > 0 else 0
        for index, order in enumerate(orders):
            amount = int(order["notional_quote_units"] if order["side"] == "buy" else order["qty"])
            reject = None
            if index >= MAX_ORDERS:
                reject = "max_orders_per_bar"
            elif order["client_id"] in self.used_ids:
                reject = "duplicate_client_id"
            elif order["symbol"] != "CBBTC":
                reject = "not_in_universe"
            elif amount == 0:
                reject = "zero_amount"
            elif is_last:
                reject = "after_end"
            elif close is None:
                reject = "no_bar"
            elif order["side"] == "buy":
                cash_left = self.cash - buys
                if amount < MIN_NOTIONAL:
                    reject = "below_min_notional"
                elif amount > cash_left:
                    reject = "insufficient_cash"
                elif self.qty == 0 and bought == 0 and False:
                    reject = "max_open_positions"  # unreachable, one symbol
                elif (held_value + bought + amount) * BPS > MAX_WEIGHT_BPS * equity:
                    reject = "max_weight"
                if reject is None:
                    buys += amount
                    bought += amount
            else:  # sell
                available = self.qty - sold
                if amount == 0 or amount > available:
                    reject = "insufficient_position"
                elif amount != available and bars_value(amount, close) < MIN_NOTIONAL:
                    reject = "below_min_notional"
                if reject is None:
                    sold += amount
            self.used_ids.add(order["client_id"])
            self.pending.append({"order": order, "seq": seq, "index": index,
                                 "decided_bar": self.bars[seq]["t"],
                                 "fill_bar": self.bars[seq]["t"] + 60000,
                                 "reject": reject, "amount": amount,
                                 "close": close})

    def _resolve(self, bar):
        """Resolve pending orders at `bar`'s open (bar None -> no_bar)."""
        pools = {}
        fills = []
        for p in self.pending:
            order = p["order"]
            if p["reject"] is not None:
                self.rejected.append((p["seq"], p["index"], p["reject"]))
                fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                              "side": order["side"], "status": "rejected",
                              "reason": p["reject"], "decided_bar": p["decided_bar"],
                              "fill_bar": p["fill_bar"], "price": "0", "qty": "0",
                              "notional_quote_units": "0", "fee_quote_units": "0"})
                continue
            if bar is None:
                self.rejected.append((p["seq"], p["index"], "no_bar"))
                fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                              "side": order["side"], "status": "rejected",
                              "reason": "no_bar", "decided_bar": p["decided_bar"],
                              "fill_bar": p["fill_bar"], "price": "0", "qty": "0",
                              "notional_quote_units": "0", "fee_quote_units": "0"})
                continue
            pool = pools.get("CBBTC")
            if pool is None:
                pool = BarsPool.of(bar["o_depth"])
            close = p["close"]
            max_slip = order["max_slippage_bps"]
            if order["side"] == "buy":
                f = buy_fill(p["amount"], bar["o"], pool)
                if f["price"] * BPS > close * (BPS + max_slip):
                    self.rejected.append((p["seq"], p["index"], "max_slippage"))
                    fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                                  "side": "buy", "status": "rejected",
                                  "reason": "max_slippage", "decided_bar": p["decided_bar"],
                                  "fill_bar": p["fill_bar"], "price": "0", "qty": "0",
                                  "notional_quote_units": "0", "fee_quote_units": "0"})
                    continue
                if f["qty"] == 0:
                    self.rejected.append((p["seq"], p["index"], "zero_amount"))
                    fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                                  "side": "buy", "status": "rejected",
                                  "reason": "zero_amount", "decided_bar": p["decided_bar"],
                                  "fill_bar": p["fill_bar"], "price": "0", "qty": "0",
                                  "notional_quote_units": "0", "fee_quote_units": "0"})
                    continue
                pools["CBBTC"] = f["after"]
                self.cash -= p["amount"]
                assert self.cash >= 0
                self.qty += f["qty"]
                self.cost += p["amount"]
                self.trades += 1
                self.fees += f["fee"]
                fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                              "side": "buy", "status": "filled", "reason": None,
                              "decided_bar": p["decided_bar"], "fill_bar": p["fill_bar"],
                              "price": str(f["price"]), "qty": str(f["qty"]),
                              "notional_quote_units": str(p["amount"]),
                              "fee_quote_units": str(f["fee"])})
            else:
                f = sell_fill(p["amount"], bar["o"], pool)
                if f["price"] * BPS < close * (BPS - max_slip):
                    self.rejected.append((p["seq"], p["index"], "max_slippage"))
                    fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                                  "side": "sell", "status": "rejected",
                                  "reason": "max_slippage", "decided_bar": p["decided_bar"],
                                  "fill_bar": p["fill_bar"], "price": "0", "qty": "0",
                                  "notional_quote_units": "0", "fee_quote_units": "0"})
                    continue
                pools["CBBTC"] = f["after"]
                self.cash += f["proceeds"]
                self.cost = self.cost * (self.qty - p["amount"]) // self.qty
                self.qty -= p["amount"]
                self.trades += 1
                self.fees += f["fee"]
                fills.append({"client_id": order["client_id"], "symbol": "CBBTC",
                              "side": "sell", "status": "filled", "reason": None,
                              "decided_bar": p["decided_bar"], "fill_bar": p["fill_bar"],
                              "price": str(f["price"]), "qty": str(p["amount"]),
                              "notional_quote_units": str(f["proceeds"]),
                              "fee_quote_units": str(f["fee"])})
        self.pending = []
        return fills

    def run(self, decide):
        """Run the whole window. Returns a result dict."""
        n = len(self.bars)
        self.equity_points.append((-1, CAPITAL))
        for seq, bar in enumerate(self.bars):
            fills = self._resolve(bar) if seq > 0 else []
            self.fills_log.extend(fills)
            self.closes.append(bar["c"])
            eq = self.equity_now(bar["c"])
            self.equity_points.append((seq, eq))
            state = {"seq": seq, "t": bar["t"], "bar": bar,
                     "closes": list(self.closes),
                     "cash": self.cash, "qty": self.qty, "cost": self.cost,
                     "equity": eq, "fills": fills, "n_bars": n}
            orders = decide(state) or []
            self._decide(orders, seq, bar["c"], seq == n - 1)
        return self.finish()

    def finish(self):
        """Flatten at the last close and compute the result metrics."""
        last = self.bars[-1]
        n = len(self.bars)
        if self.qty > 0:
            f = sell_fill(self.qty, last["c"], BarsPool.of(last["c_depth"]))
            self.cash += f["proceeds"]
            self.fees += f["fee"]
            self.qty = 0
            self.cost = 0
        self.equity_points.append((n, self.cash))
        # max drawdown over start, per-bar closes, final cash
        peak = CAPITAL
        max_dd = 0.0
        for _, eq in self.equity_points:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak
            if dd > max_dd:
                max_dd = dd
        half = n // 2
        eq_half = self.equity_points[half + 1][1]  # after batch `half`
        return {
            "pnl_units": self.cash - CAPITAL,
            "pnl_usd": (self.cash - CAPITAL) / 1e6,
            "final_cash_usd": self.cash / 1e6,
            "trades": self.trades,
            "fees_usd": self.fees / 1e6,
            "max_dd": max_dd,
            "half1_usd": (eq_half - CAPITAL) / 1e6,
            "half2_usd": (self.cash - eq_half) / 1e6,
            "rejected": list(self.rejected),
            "equity_points": self.equity_points,
        }


def validate():
    bars = load_bars()
    assert len(bars) == 1440, len(bars)

    def bnh(state):
        if state["seq"] == 0:
            return [{"side": "buy", "client_id": "bnh-0", "symbol": "CBBTC",
                     "notional_quote_units": 1_000_000_000, "max_slippage_bps": 10000}]
        return []

    def momentum(state):
        if state["seq"] == 24:
            return [{"side": "buy", "client_id": "mom-24", "symbol": "CBBTC",
                     "notional_quote_units": 1_000_000_000, "max_slippage_bps": 10000}]
        return []

    r1 = Engine(bars).run(bnh)
    r2 = Engine(bars).run(momentum)
    print("buy-and-hold pnl_units:", r1["pnl_units"], "target -2768185",
          "OK" if r1["pnl_units"] == -2768185 else "MISMATCH")
    print("momentum     pnl_units:", r2["pnl_units"], "target -3262095",
          "OK" if r2["pnl_units"] == -3262095 else "MISMATCH")
    print("bnh trades", r1["trades"], "fees", r1["fees_usd"], "maxDD %.6f" % r1["max_dd"])
    print("mom trades", r2["trades"], "fees", r2["fees_usd"], "maxDD %.6f" % r2["max_dd"])
    return r1["pnl_units"] == -2768185 and r2["pnl_units"] == -3262095


if __name__ == "__main__":
    ok = validate()
    print("VALIDATION", "PASS" if ok else "FAIL")
