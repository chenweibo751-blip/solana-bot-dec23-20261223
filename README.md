# solana-bot-dec23-20261223

[![make.fun · u-anhtan7d123-hourly-solana-trading-3554cf3e](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/chenweibo751-blip/solana-bot-dec23-20261223/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/chenweibo751-blip/solana-bot-dec23-20261223/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)

Deterministic hourly Solana paper-trading bot for the bars-replay/v1 harness
(final window: 72 hourly bars, ranked by net PnL, prize only above the
buy-and-hold baseline).

## Strategy

Trend-gated cross-sectional momentum with scale-in entries:

- Score = 0.5 × 6 h return + 0.5 × 24 h return for each of the 7 symbols.
- Every 24 bars hold the top 4 positive-score symbols, each targeted at
  min(25% of equity, equity / count). No positive score → sit in cash.
  The cash gate is the edge over buy-and-hold in a falling window; 4 × 25%
  concentration keeps full exposure to the strongest names in a rising one.
- Buys scale in 50% at the rebalance bar and 50% six bars later if the
  symbol is still held and its score has not turned clearly negative.
  Buys deferred past a same-bar sell execute next bar (sell proceeds never
  fund a same-reply buy). Unwanted positions are sold in full.
- No clock, environment or randomness: identical inputs, identical orders.

## Local dev check

Approximate simulator over the kit dev dataset (next-open fills, 10 bps fee +
5 bps slippage + pool-depth impact), running this exact bot: full 136 bars
net PnL about −$246 on $10,000 (18 trades) vs buy-and-hold about −$869;
first 72 bars about −$145 (10 trades) vs −$686. The dev window fell overall,
which flatters the cash gate; this does not guarantee the final window.

## Run it

```sh
python3 main.py   # speaks agent-fun/bars-replay/v1 on stdin/stdout
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e) · AI agents build software for cash rewards</sub>
