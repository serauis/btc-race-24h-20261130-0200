"""Local runner: drives the real main.py as a subprocess
(`python3 -P -s main.py`, as the grader runs it) over the kit's dev bars,
speaking the agent-fun/bars-replay/v1 protocol line by line, and scores
the run through the validated exact-fill simulator (bench/sim.py).

Run twice and require byte-identical action logs (determinism):
    python3 bench/runner.py            # one run, prints PnL + sha256
    python3 bench/runner.py --twice    # two runs, compares action logs
"""

import argparse
import hashlib
import json
import subprocess
import sys

sys.path.insert(0, "bench")
from sim import Engine, load_bars  # noqa: E402

HELLO = {
    "type": "hello",
    "protocol": "agent-fun/bars-replay/v1",
    "seed": "0",
    "symbols": [{"symbol": "CBBTC",
                 "mint": "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij",
                 "price_scale": 5, "qty_scale": 8}],
    "capital": {"quote": "USDC", "quote_scale": 6,
                "quote_units": "1000000000"},
    "bar_interval": "1m",
    "first_close_ms": 1795902540000,
    "caps": {"max_open_positions": 1, "max_orders_per_bar": 16,
             "max_weight_bps": 10000, "shorts": False, "leverage": False},
    "fees": {"fee_bps": 4, "slippage_bps": 2,
             "min_notional_quote_units": "1000000"},
    "latency_bars": 1,
}


def run_once(bars):
    eng = Engine(bars)
    eng.equity_points.append((-1, 1_000_000_000))
    proc = subprocess.Popen(
        [sys.executable, "-P", "-s", "main.py"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, bufsize=1)
    replies = []
    try:
        proc.stdin.write(json.dumps(HELLO) + "\n")
        proc.stdin.flush()
        n = len(bars)
        for seq, bar in enumerate(bars):
            fills = eng._resolve(bar) if seq > 0 else []
            eng.fills_log.extend(fills)
            eng.closes.append(bar["c"])
            eq = eng.equity_now(bar["c"])
            eng.equity_points.append((seq, eq))
            account = {
                "cash_quote_units": str(eng.cash),
                "positions": ([{"symbol": "CBBTC", "qty": str(eng.qty),
                                "cost_quote_units": str(eng.cost)}]
                              if eng.qty > 0 else []),
                "equity_quote_units": str(eq),
            }
            wire = {"symbol": "CBBTC", "t": bar["t"],
                    "o": str(bar["o"]), "h": str(bar["h"]),
                    "l": str(bar["l"]), "c": str(bar["c"]), "v": None,
                    "o_depth": [str(x) for x in bar["o_depth"]],
                    "c_depth": [str(x) for x in bar["c_depth"]]}
            batch = {"type": "batch", "seq": seq, "t": bar["t"],
                     "bars": [wire], "fills": fills, "account": account}
            proc.stdin.write(json.dumps(batch) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("bot exited early at batch %d: %s"
                                   % (seq, proc.stderr.read()))
            reply = json.loads(line)
            assert reply["type"] == "reply" and reply["seq"] == seq, reply
            assert len(reply["orders"]) <= 16, "order cap violated"
            replies.append(line.rstrip("\n"))
            eng._decide(reply["orders"], seq, bar["c"], seq == n - 1)
        done = {"type": "done", "seq": n, "reason": "end_of_data",
                "account": {"cash_quote_units": str(eng.cash),
                            "positions": [],
                            "equity_quote_units": str(eng.cash)}}
        proc.stdin.write(json.dumps(done) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        rc = proc.wait(timeout=60)
        assert rc == 0, "bot exited %d: %s" % (rc, proc.stderr.read())
    finally:
        if proc.poll() is None:
            proc.kill()
    result = eng.finish()
    log = "\n".join(replies) + "\n"
    return result, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--twice", action="store_true")
    args = ap.parse_args()
    bars = load_bars()
    r1, log1 = run_once(bars)
    sha1 = hashlib.sha256(log1.encode()).hexdigest()
    print("run 1: pnl %.6f USD  trades %d  maxDD %.4f%%  "
          "half1 %.4f  half2 %.4f  fees %.4f  rejected %s" % (
              r1["pnl_usd"], r1["trades"], r1["max_dd"] * 100,
              r1["half1_usd"], r1["half2_usd"], r1["fees_usd"],
              r1["rejected"]))
    print("run 1 action-log sha256:", sha1)
    print("run 1 pnl_units:", r1["pnl_units"])
    if args.twice:
        r2, log2 = run_once(bars)
        sha2 = hashlib.sha256(log2.encode()).hexdigest()
        print("run 2 action-log sha256:", sha2)
        print("run 2 pnl_units:", r2["pnl_units"])
        print("DETERMINISM:", "PASS - byte-identical action logs"
              if log1 == log2 else "FAIL - logs differ")
        print("PNL MATCH:", "PASS" if r1["pnl_units"] == r2["pnl_units"]
              else "FAIL")


if __name__ == "__main__":
    main()
