"""Strategy ladder for btc-race-24h-20261130-0200.

Grades 8-15 variants of main.py's Strategy on the dev window with the
validated exact-fill simulator (bench/sim.py), reporting net PnL, trades,
max drawdown and the two 12h halves for each. Run: python3 bench/ladder.py
"""

import importlib.util
import sys

sys.path.insert(0, "bench")
from sim import Engine, load_bars  # noqa: E402

spec = importlib.util.spec_from_file_location("bot_main", "main.py")
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)

# Pinned round-1 base parameters (the original pyramid defaults), kept
# independent of main.py's shipped PARAMS so every ladder round stays
# reproducible exactly as logged.
BASE = {
    "mode": "pyramid",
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
    "ema_gap_bps": 10,
    "max_entries": 2,
    "cooldown": 240,
    "size_pct": 100,
    "tp_bps": 0,
    "dip_bps": 80,
    "bounce_bps": 15,
    "mom_bps": 50,
}


def variant(name, **over):
    p = dict(BASE)
    p.update(over)
    return name, p


VARIANTS = [
    variant("S1 pyramid base", mode="pyramid"),
    variant("S2 pyramid peel100/trail200", mode="pyramid",
            peel_bps=100, trail_bps=200),
    variant("S3 pyramid slice50/max10", mode="pyramid",
            slice_usdc=50, max_slices=10),
    variant("S4 pyramid slice200/max5", mode="pyramid",
            slice_usdc=200, max_slices=5),
    variant("S5 pyramid no-filler", mode="pyramid", filler=False),
    variant("S6 pyramid tight peel40/trail100", mode="pyramid",
            peel_bps=40, trail_bps=100),
    variant("S7 pyramid fast-recycle", mode="pyramid",
            recycle_age=60, recycle_gain_bps=10),
    variant("S8 pyramid slow legs N60", mode="pyramid",
            high_n=60, low_n=60),
    variant("E1 ema-gap full/trail250", mode="ema",
            ema_gap_bps=10, size_pct=100, trail_bps=250,
            max_entries=2, cooldown=240),
    variant("E2 ema-gap half/trail150", mode="ema",
            ema_gap_bps=10, size_pct=50, trail_bps=150,
            max_entries=2, cooldown=240),
    variant("D1 dip80 slice150", mode="dip",
            dip_bps=80, bounce_bps=15, slice_usdc=150, max_slices=4,
            peel_bps=80, trail_bps=120, buy_cooldown=5),
    variant("D2 dip120 slice150", mode="dip",
            dip_bps=120, bounce_bps=30, slice_usdc=150, max_slices=4,
            peel_bps=120, trail_bps=150, buy_cooldown=5),
    variant("M1 mom24>50 full", mode="mom",
            mom_bps=50, size_pct=100, trail_bps=200, cooldown=240),
    variant("M2 mom24>30 half", mode="mom",
            mom_bps=30, size_pct=50, trail_bps=150, cooldown=240),
]


def grade(params, bars):
    strat = bot.Strategy(params)
    return Engine(bars).run(lambda state: strat.decide(state))


def main():
    bars = load_bars()
    print("%-32s %10s %7s %8s %9s %9s %9s" % (
        "variant", "net PnL $", "trades", "maxDD %",
        "half1 $", "half2 $", "fees $"))
    results = []
    for name, params in VARIANTS:
        r = grade(params, bars)
        results.append((name, r))
        print("%-32s %10.4f %7d %8.2f %9.4f %9.4f %9.4f" % (
            name, r["pnl_usd"], r["trades"], r["max_dd"] * 100,
            r["half1_usd"], r["half2_usd"], r["fees_usd"]))
        if r["rejected"]:
            print("   rejected:", r["rejected"][:5])
    print()
    print("house baselines (validated simulator): "
          "buy-and-hold -2.7682, momentum -3.2621, hold-cash 0.0000")
    best = max(results, key=lambda x: x[1]["pnl_usd"])
    print("best:", best[0], "%.4f" % best[1]["pnl_usd"])


if __name__ == "__main__":
    main()
