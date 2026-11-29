"""Ladder round 2: refined variants around the round-1 leaders (E2, D2, M2)
and up-leg-only pyramid filters. The dev window's half1 is a slow bleed
(best 180-bar up-leg only +0.58%), so the question is whether any variant
can bank anything in half1 while keeping half2's gains.
"""

import sys

sys.path.insert(0, "bench")
from ladder import VARIANTS, grade, BASE  # noqa: E402
from sim import load_bars  # noqa: E402


def variant(name, **over):
    p = dict(BASE)
    p.update(over)
    return name, p


ROUND2 = [
    variant("E3 ema gap5 half/trail150 x4/cd120", mode="ema",
            ema_gap_bps=5, size_pct=50, trail_bps=150,
            max_entries=4, cooldown=120),
    variant("E4 ema gap0 half/trail120 x6/cd60", mode="ema",
            ema_gap_bps=0, size_pct=50, trail_bps=120,
            max_entries=6, cooldown=60),
    variant("E5 ema gap10 half/trail100 x4/cd120", mode="ema",
            ema_gap_bps=10, size_pct=50, trail_bps=100,
            max_entries=4, cooldown=120),
    variant("E6 ema gap5 full/trail200 x3/cd120", mode="ema",
            ema_gap_bps=5, size_pct=100, trail_bps=200,
            max_entries=3, cooldown=120),
    variant("E7 ema gap10 75pct/trail150 x3/cd120", mode="ema",
            ema_gap_bps=10, size_pct=75, trail_bps=150,
            max_entries=3, cooldown=120),
    variant("E8 ema gap5 half/trail100 x4/cd60", mode="ema",
            ema_gap_bps=5, size_pct=50, trail_bps=100,
            max_entries=4, cooldown=60),
    variant("P9 pyramid filter+30", mode="pyramid", filter60_bps=30),
    variant("P10 pyramid filter+50 peel80", mode="pyramid",
            filter60_bps=50, peel_bps=80, trail_bps=120),
    variant("D3 dip60 slice100", mode="dip",
            dip_bps=60, bounce_bps=10, slice_usdc=100, max_slices=4,
            peel_bps=60, trail_bps=100, buy_cooldown=5),
    variant("D4 dip100 slice100 x6", mode="dip",
            dip_bps=100, bounce_bps=20, slice_usdc=100, max_slices=6,
            peel_bps=80, trail_bps=120, buy_cooldown=5,
            recycle_age=60, recycle_gain_bps=10),
    variant("M3 mom30 full/trail120 cd60", mode="mom",
            mom_bps=30, size_pct=100, trail_bps=120, cooldown=60),
    variant("M4 mom20 half/trail100 cd60", mode="mom",
            mom_bps=20, size_pct=50, trail_bps=100, cooldown=60),
]


def main():
    bars = load_bars()
    print("%-36s %10s %7s %8s %9s %9s %9s" % (
        "variant", "net PnL $", "trades", "maxDD %",
        "half1 $", "half2 $", "fees $"))
    results = []
    for name, params in ROUND2:
        r = grade(params, bars)
        results.append((name, r))
        print("%-36s %10.4f %7d %8.2f %9.4f %9.4f %9.4f" % (
            name, r["pnl_usd"], r["trades"], r["max_dd"] * 100,
            r["half1_usd"], r["half2_usd"], r["fees_usd"]))
        if r["rejected"]:
            print("   rejected:", r["rejected"][:5])
    both = [(n, r) for n, r in results if r["half1_usd"] > 0 and r["half2_usd"] > 0]
    print()
    print("profitable on BOTH halves:",
          ", ".join("%s (%.4f/%.4f)" % (n, r["half1_usd"], r["half2_usd"])
                    for n, r in both) or "none")
    best = max(results, key=lambda x: x[1]["pnl_usd"])
    print("best:", best[0], "%.4f" % best[1]["pnl_usd"])


if __name__ == "__main__":
    main()
