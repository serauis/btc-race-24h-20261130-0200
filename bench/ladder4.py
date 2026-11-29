"""Ladder round 4: sensitivity around the TP-50 leader, its trade log, and
the reversed-window stress test (losses must stay bounded, DD small).
"""

import sys

sys.path.insert(0, "bench")
from ladder import grade, BASE  # noqa: E402
from sim import Engine, load_bars  # noqa: E402
import importlib.util

spec = importlib.util.spec_from_file_location("bot_main", "main.py")
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)


def variant(name, **over):
    p = dict(BASE)
    p.update(mode="ema", ema_gap_bps=10, size_pct=50, trail_bps=150,
             max_entries=2, cooldown=240, tp_bps=50)
    p.update(over)
    return name, p


ROUND4 = [
    variant("TP50 base"),
    variant("TP50 gap 8", ema_gap_bps=8),
    variant("TP50 gap 12", ema_gap_bps=12),
    variant("TP50 trail 125", trail_bps=125),
    variant("TP50 trail 200", trail_bps=200),
    variant("TP50 trail 250", trail_bps=250),
    variant("TP50 size 40", size_pct=40),
    variant("TP50 size 60", size_pct=60),
    variant("TP50 size 75", size_pct=75),
    variant("TP50 cd 300", cooldown=300),
    variant("TP50 cd 180", cooldown=180),
    variant("TP50 max_entries 3", max_entries=3),
    variant("TP 40", tp_bps=40),
    variant("TP 60", tp_bps=60),
    variant("TP 75", tp_bps=75),
    variant("TP 50 + size 60", size_pct=60),
    variant("TP 50 + gap 8 + size 60", ema_gap_bps=8, size_pct=60),
]


def trade_log(params, bars):
    strat = bot.Strategy(params)
    eng = Engine(bars)
    cash = [1000.0]

    def dec(state):
        orders = strat.decide(state)
        for f in state["fills"]:
            if f["status"] == "filled":
                print("  fill seq %4d %-4s qty %8s price %10s notional %10s "
                      "fee %6s cash %.4f" % (
                          state["seq"], f["side"], f["qty"], f["price"],
                          f["notional_quote_units"], f["fee_quote_units"],
                          state["cash"] / 1e6))
        return orders

    r = eng.run(dec)
    print("  => pnl %.4f trades %d maxDD %.2f%% half1 %.4f half2 %.4f" % (
        r["pnl_usd"], r["trades"], r["max_dd"] * 100,
        r["half1_usd"], r["half2_usd"]))
    return r


def main():
    bars = load_bars()
    print("%-30s %10s %7s %8s %9s %9s" % (
        "variant", "net PnL $", "trades", "maxDD %", "half1 $", "half2 $"))
    results = []
    for name, params in ROUND4:
        r = grade(params, bars)
        results.append((name, r))
        print("%-30s %10.4f %7d %8.2f %9.4f %9.4f" % (
            name, r["pnl_usd"], r["trades"], r["max_dd"] * 100,
            r["half1_usd"], r["half2_usd"]))
    pos = [n for n, r in results if r["pnl_usd"] > 0]
    print("positive variants: %d of %d" % (len(pos), len(results)))
    print()
    print("== trade log: TP50 base ==")
    trade_log(dict(BASE, mode="ema", ema_gap_bps=10, size_pct=50,
                   trail_bps=150, max_entries=2, cooldown=240, tp_bps=50),
              bars)
    print()
    print("== reversed-window stress (bars time-reversed, o/c swapped) ==")
    rev = []
    n = len(bars)
    for i, b in enumerate(reversed(bars)):
        rev.append({"t": bars[0]["t"] + i * 60000,
                    "o": b["c"], "h": b["h"], "l": b["l"], "c": b["o"],
                    "o_depth": b["c_depth"], "c_depth": b["o_depth"]})
    for name, params in [ROUND4[0], variant("TP50 size 60", size_pct=60)]:
        r = grade(params, rev)
        print("%-22s reversed pnl %9.4f trades %d maxDD %.2f%%" % (
            name, r["pnl_usd"], r["trades"], r["max_dd"] * 100))


if __name__ == "__main__":
    main()
