"""Ladder round 3: sensitivity of the E2 leader (one parameter at a time)
plus take-profit variants. A variant earns the race slot only if small
perturbations do not flip its sign.
"""

import sys

sys.path.insert(0, "bench")
from ladder import grade, BASE  # noqa: E402
from sim import load_bars  # noqa: E402


def variant(name, **over):
    p = dict(BASE)
    p.update(mode="ema", ema_gap_bps=10, size_pct=50, trail_bps=150,
             max_entries=2, cooldown=240, tp_bps=0)
    p.update(over)
    return name, p


E2 = variant("E2 base (gap10/half/trail150/x2/cd240)")
ROUND3 = [
    E2,
    variant("gap 8", ema_gap_bps=8),
    variant("gap 12", ema_gap_bps=12),
    variant("gap 15", ema_gap_bps=15),
    variant("trail 125", trail_bps=125),
    variant("trail 175", trail_bps=175),
    variant("trail 200", trail_bps=200),
    variant("trail 250", trail_bps=250),
    variant("size 40", size_pct=40),
    variant("size 60", size_pct=60),
    variant("cd 180", cooldown=180),
    variant("cd 300", cooldown=300),
    variant("max_entries 3", max_entries=3),
    variant("TP 50", tp_bps=50),
    variant("TP 75", tp_bps=75),
    variant("TP 100", tp_bps=100),
    variant("TP 125", tp_bps=125),
    variant("TP 75 + trail 200", tp_bps=75, trail_bps=200),
]


def main():
    bars = load_bars()
    print("%-28s %10s %7s %8s %9s %9s %9s" % (
        "variant", "net PnL $", "trades", "maxDD %",
        "half1 $", "half2 $", "fees $"))
    results = []
    for name, params in ROUND3:
        r = grade(params, bars)
        results.append((name, r))
        print("%-28s %10.4f %7d %8.2f %9.4f %9.4f %9.4f" % (
            name, r["pnl_usd"], r["trades"], r["max_dd"] * 100,
            r["half1_usd"], r["half2_usd"], r["fees_usd"]))
        if r["rejected"]:
            print("   rejected:", r["rejected"][:5])
    pos = [n for n, r in results if r["pnl_usd"] > 0]
    print()
    print("positive variants: %d of %d" % (len(pos), len(results)))
    best = max(results, key=lambda x: x[1]["pnl_usd"])
    print("best:", best[0], "%.4f" % best[1]["pnl_usd"])


if __name__ == "__main__":
    main()
