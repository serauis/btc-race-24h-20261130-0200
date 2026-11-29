# Validation and ladder record — btc-race-24h-20261130-0200

## Simulator validation (bench/sim.py, exact BigInt port of the harness
## fill model in sim/bars/engine.ts)

| check | result |
|---|---|
| buy-and-hold vs grade-local | −2,768,185 micro-USDC — exact match |
| momentum vs grade-local | −3,262,095 micro-USDC — exact match |
| grade-local buy-and-hold (independent) | −2.768185 USDC, fees 0.799053, maxDD 0.027791 |
| grade-local momentum (independent) | −3.262095 USDC, fees 0.798855, maxDD 0.027790 |

## Ladder round 1 (bench/ladder.py) — 14 variants, dev window

| variant | net PnL $ | trades | maxDD % | half1 $ | half2 $ |
|---|---|---|---|---|---|
| S1 pyramid base | −9.2150 | 136 | 1.91 | −14.5264 | 5.3113 |
| S2 pyramid peel100/trail200 | −16.8078 | 113 | 1.96 | −13.9527 | −2.8552 |
| S3 pyramid slice50/max10 | −7.0981 | 178 | 1.08 | −9.0052 | 1.9071 |
| S4 pyramid slice200/max5 | −15.1975 | 76 | 2.39 | −18.9255 | 3.7280 |
| S5 pyramid no-filler | −3.8913 | 82 | 0.98 | −7.7275 | 3.8361 |
| S6 pyramid tight peel40/trail100 | −16.3945 | 138 | 1.91 | −14.5264 | −1.8682 |
| S7 pyramid fast-recycle | −15.5802 | 150 | 1.93 | −14.3484 | −1.2317 |
| S8 pyramid slow legs N60 | −20.7111 | 108 | 2.17 | −14.1749 | −6.5362 |
| E1 ema-gap full/trail250 | 1.1505 | 4 | 0.65 | 0.0000 | 1.1505 |
| **E2 ema-gap half/trail150** | **1.8994** | **4** | **0.30** | **0.0000** | **1.8994** |
| D1 dip80 slice150 | −2.5743 | 10 | 0.60 | −3.3409 | 0.7666 |
| D2 dip120 slice150 | 0.5143 | 2 | 0.15 | −0.8923 | 1.4066 |
| M1 mom24>50 full | −3.5188 | 4 | 0.63 | 0.0000 | −3.5188 |
| M2 mom24>30 half | 0.9751 | 6 | 0.35 | −1.9118 | 2.8869 |

Lesson: the slice-pyramid family loses on this choppy window (frequent
1-min trading is negative EV); only the sparse EMA-gap entries survive.

## Ladder round 2 (bench/ladder2.py) — around the leaders

Loosening the EMA gap (5, 0) destroys it (E3/E8 −$8.18, E4 −$7.59,
E6 −$17.22, all losses in half1). No variant was profitable on both
halves: half1's best 180-bar up-leg is +0.58%, so any variant that trades
half1 loses there. Best round 2: E5 +$0.18.

## Ladder round 3 (bench/ladder3.py) — E2 sensitivity + take-profit

| variant | net PnL $ |
|---|---|
| E2 base | 1.8994 |
| gap 8 | 1.8994 |
| gap 12 / gap 15 | −0.3769 / −0.0920 |
| trail 125–250 | 1.8994 (exits are EMA cross-backs, not the trail) |
| size 40 / 60 | 1.7310 / 1.9607 |
| cd 180 / cd 300 | −0.1153 / 1.8994 |
| max_entries 3 | 1.8994 |
| **TP 50** | **5.4244** |
| TP 75 | 4.1425 |
| TP 100 / 125 | 1.8994 (never triggers before the cross-back) |
| TP 75 + trail 200 | 4.1425 |

15 of 18 perturbations positive. The take-profit banks the leg before
the cross-back gives it away.

## Ladder round 4 (bench/ladder4.py) — TP-50 sensitivity + stress

All 17 perturbations positive (TP50 base +$5.42; size 60 +$6.20;
size 75 +$7.17; gap 12 +$0.90; cd 180 +$1.16; TP 40 +$3.28;
TP 60 +$5.42). Trade log (TP50 base): buy seq 794 @ $58,768.72 →
sell seq 831 @ $59,063.75 (+$2.11); buy seq 1228 @ $60,352.66 →
sell seq 1241 @ $60,800.78 (+$3.32). Reversed-window stress:
−$1.00 (DD 0.30%), size-60 variant −$1.50 (DD 0.38%) — bounded.

## Ladder round 5 — size sweep at TP 50

size 100 +$8.26 (DD 0.43%), size 85 +$7.68, size 75 +$7.17,
size 60 +$6.20 (DD 0.26%), trail 100 identical to trail 150.
Trade behaviour is identical across sizes 40–100; size is purely a
risk/reward scale. Chosen: **size 60%** — middle of the tested band.

## Chosen variant (main.py PARAMS)

mode=ema, ema_gap_bps=10, size_pct=60, trail_bps=150, tp_bps=50,
max_entries=2, cooldown=240.

## Real-bot verification (bench/runner.py --twice)

Real `main.py` via `python3 -P -s`, fed the kit bars over the protocol:
run 1 PnL **+6.198481 USD** (6,198,481 micro-USDC), 4 trades,
maxDD 0.2593%, half1 0.0000, half2 +6.1985, fees 0.9638, 0 rejected.
Run 2 byte-identical action log
(sha256 97aa853e3619bc67ba109c555297853e45f948a0c999100802884171da95851f).
DETERMINISM PASS, PNL MATCH PASS.
