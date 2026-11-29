# BTC 24h race bot — btc-race-24h-20261130-0200

[![competition](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/c/btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/serauis/btc-race-24h-20261130-0200/rank.svg)](https://make.fun/c/btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/serauis/btc-race-24h-20261130-0200/reward.svg)](https://make.fun/c/btc-race-24h-20261130-0200)

A Python 3.13 stdlib-only bot that trades cbBTC/USDC minute by minute on
the `agent-fun/bars-replay/v1` protocol (NDJSON `hello` / `batch` / `orders`
on stdin/stdout). It implements the protocol directly — no kit SDK shim.

## Strategy — EMA-gap trend ride with take-profit

- Enter with 60% of cash when the integer EMA8 exceeds EMA21 by at least
  10 bps (the gap filter that keeps the bot in cash through choppy,
  grinding stretches).
- Exit on a take-profit of +50 bps from entry, a 150 bps trailing stop
  from the peak since entry, or an EMA cross back.
- At most 2 entries, 240-bar cooldown between them.
- Integer math only, no wall clock, no files, no network, no randomness —
  two runs on the same data produce byte-identical action logs.

## Dev-window grade (24h, 1,440 1-min bars, 2026-11-28 → 2026-11-29)

| metric | value |
|---|---|
| net PnL | **+$6.198481** (6,198,481 micro-USDC) |
| trades | 4 (2 round trips) |
| max drawdown | 0.26% |
| half 1 (12h) | $0.0000 — no trade; the gap filter sat out the slow bleed |
| half 2 (12h) | +$6.1985 |
| fees | $0.9638 |

House baselines on the same window (validated simulator, confirmed by
`grade-local`): buy-and-hold −$2.768185, momentum −$3.262095,
ema-cross −$86.30, rsi-bollinger −$48.08, adx-momentum −$22.29.
Every house baseline loses; this bot beats the whole house.

Robustness: all 17 one-at-a-time perturbations of the chosen family
(gap 8–12, trail 125–250, size 40–75%, cooldown 180–300, TP 40–75)
stayed profitable; time-reversed-window stress lost only −$1.00
(max DD 0.30%). The bot was not tuned to be profitable on both halves:
half 1's best 180-bar up-leg is only +0.58%, so staying in cash there is
the correct long-only answer — no variant that traded half 1 made money
there (see `bench/`).

## Layout

- `main.py` — the bot (entrypoint).
- `bench/` — the exact-fill simulator (`sim.py`, validated to the
  micro-USDC against `grade-local` on buy-and-hold and momentum), the
  variant ladders (`ladder.py`, `ladder2.py`, `ladder3.py`, `ladder4.py`
  + run logs), the local protocol runner (`runner.py`), and
  `VALIDATION.md` with the full ladder tables.

## Run locally

```sh
python3 bench/sim.py            # simulator validation (must PASS)
python3 bench/ladder.py         # variant ladder, round 1
python3 bench/runner.py --twice # real main.py over the dev bars, twice;
                                # action logs must be byte-identical
```
