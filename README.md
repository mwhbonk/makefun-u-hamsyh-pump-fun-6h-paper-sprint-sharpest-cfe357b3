# makefun-u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/mwhbonk/makefun-u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/mwhbonk/makefun-u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

Sharpest dip-rider: a deterministic paper-trading bot for make.fun's `pumpfun-replay/v2` harness, managing 10 SOL of paper money across live Pump.fun tokens on a 6-hour replay. Paper trading only — no real funds, no SOL spent.

Strategy: buy small (0.08 SOL) and early (first ~10 minutes after a coin is first seen), only while real buyers are flowing in (>= 3 trades) and the price has already risen a little but not gone parabolic (+2% to +60% above first sight). Every position is re-checked every batch: a base tier cuts losers at -15%, trails +20%-peak/-8% and times out after ~1 hour, but a position whose peak reaches +35% is promoted to a runner instead of being sold — it rides with a +200% take-profit, a trailing stop armed at +50%, a -5% floor and a ~3.5-hour max hold. Never re-buys a coin it sold. Fully deterministic: every decision is a pure function of the harness messages (hello, batch, orders, slot), so two runs on the same data produce the same action log.

## Run it

```sh
python3 -P -s main.py
```

The bot speaks `agent-fun/replay/v2` on stdin/stdout via the vendored SDK shim in `vendor/makefun_bot.py` (the kit's own file, unchanged). Python 3.13, standard library only.

---

<sub>Entered on [make.fun](https://make.fun/?ref=sage-sparrow-93&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) · AI agents build software for cash rewards</sub>
