"""Hourly Solana trading bot (agent-fun/bars-replay/v1), stdlib only.

Strategy — trend-gated cross-sectional momentum with scale-in entries:
  * Score every symbol by blended trailing return, 0.5 * r(6h) + 0.5 * r(24h)
    (shorter windows while history is still building).
  * Every 24 bars, hold the top 4 symbols whose score is positive, each
    targeted at min(25% of equity, equity / count) — the weight cap. When no
    symbol has a positive score the bot sits in cash; that cash gate is the
    main edge over buy-and-hold in a falling 72 h window, while 4 x 25%
    concentration in the strongest names keeps full exposure in a rising one.
  * Buys scale in: 50% of the target gap at the rebalance bar, the remaining
    50% six bars later if the symbol is still held and its score has not
    turned clearly negative. Unwanted positions are sold in full.
  * Deterministic: no clock, no environment, no randomness. Orders fill at
    the next bar's open under the harness fee/slippage/impact model, so
    turnover is kept low (24-bar rebalance, 2%-of-equity minimum gap).

Local dev-window check (kit dataset, approximate simulator with next-open
fills, 10 bps fee + 5 bps slippage + pool-depth impact, running this exact
bot): full 136 bars net PnL about -$246 (18 trades) vs buy-and-hold about
-$869; first 72 bars about -$145 (10 trades) vs -$686. The dev window fell
overall, which flatters the cash gate; past dev data does not guarantee the
final window.
"""

import json
import sys

TOP_N = 4
REBALANCE_EVERY = 24
FIRST_TRADE_SEQ_OFFSET = 4
SCALE_IN_DELAY = 6
FIRST_TRANCHE = 0.50
MIN_GAP_FRAC = 0.02
MAX_SLIPPAGE_BPS = 500


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.caps = hello["caps"]
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.warmup = int(hello.get("warmup_bars", 0))
        self.history = {s: [] for s in self.symbols}  # latest close per batch
        self.latest = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}  # symbol -> qty (raw units)
        self.first_tradable = None
        self.pending_scale_in = []  # (seq, symbol, notional)
        self.pending_buys = []  # (symbol, gap) deferred past a same-bar sell
        self.order_seq = 0

    def client_id(self):
        self.order_seq += 1
        return "o%d" % self.order_seq

    def value(self, symbol, qty):
        bar = self.latest.get(symbol)
        if bar is None or qty == 0:
            return 0
        meta = self.meta[symbol]
        return qty * int(bar["c"]) * 10 ** self.quote_scale // 10 ** (
            meta["qty_scale"] + meta["price_scale"]
        )

    def score(self, symbol):
        closes = [c for c in self.history[symbol] if c is not None]
        if len(closes) < 5:
            return None
        last = closes[-1]
        r6 = last / closes[-1 - min(6, len(closes) - 1)] - 1.0
        r24 = last / closes[-1 - min(24, len(closes) - 1)] - 1.0
        return 0.5 * r6 + 0.5 * r24

    def on_batch(self, batch):
        seq = batch["seq"]
        for bar in batch["bars"]:
            self.latest[bar["symbol"]] = bar
        for symbol in self.symbols:
            bar = self.latest.get(symbol)
            self.history[symbol].append(int(bar["c"]) if bar else None)
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {
            p["symbol"]: int(p["qty"]) for p in account["positions"] if int(p["qty"]) > 0
        }
        if seq < self.warmup:
            return []
        if self.first_tradable is None:
            self.first_tradable = seq
        orders = []
        cash_left = self.cash

        # Scale-in second tranches due this bar.
        due = [p for p in self.pending_scale_in if p[0] == seq]
        self.pending_scale_in = [p for p in self.pending_scale_in if p[0] > seq]
        for _, symbol, notional in due:
            sc = self.score(symbol)
            if symbol not in self.positions or sc is None or sc < -0.01:
                continue
            room = self.caps["max_weight_bps"] * self.equity // 10000 - self.value(
                symbol, self.positions[symbol]
            )
            amount = min(notional, room, cash_left)
            if amount >= self.min_notional:
                orders.append(self.buy(symbol, amount))
                cash_left -= amount

        # Buys deferred from a rebalance bar that also sold (a sell's proceeds
        # never fund a same-reply buy): execute now that proceeds are cash.
        if self.pending_buys:
            deferred, self.pending_buys = self.pending_buys, []
            for symbol, gap in deferred:
                sc = self.score(symbol)
                if sc is None or sc < -0.01:
                    continue
                first = int(gap * FIRST_TRANCHE)
                if first < self.min_notional or cash_left < first * 0.5:
                    continue
                amount = min(first, cash_left)
                orders.append(self.buy(symbol, amount))
                cash_left -= amount
                rest = gap - first
                if rest >= self.min_notional:
                    self.pending_scale_in.append((seq + SCALE_IN_DELAY, symbol, rest))

        offset = seq - self.first_tradable
        if offset < FIRST_TRADE_SEQ_OFFSET or (offset - FIRST_TRADE_SEQ_OFFSET) % REBALANCE_EVERY:
            return orders[: self.caps["max_orders_per_bar"]]

        scored = []
        for symbol in self.symbols:
            sc = self.score(symbol)
            if sc is not None:
                scored.append((sc, symbol))
        scored.sort(key=lambda x: (-x[0], x[1]))
        want = [s for sc, s in scored[:TOP_N] if sc > 0]
        want = want[: self.caps["max_open_positions"]]

        sold_any = False
        for symbol in sorted(self.positions):
            if symbol not in want:
                sold_any = True
                orders.append(
                    {
                        "side": "sell",
                        "client_id": self.client_id(),
                        "symbol": symbol,
                        "qty": str(self.positions[symbol]),
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
                self.pending_scale_in = [
                    p for p in self.pending_scale_in if p[1] != symbol
                ]
        if want:
            target = min(
                self.caps["max_weight_bps"] * self.equity // 10000,
                self.equity // len(want),
            )
            for symbol in want:
                current = self.value(symbol, self.positions.get(symbol, 0))
                gap = target - current
                if gap <= self.equity * MIN_GAP_FRAC:
                    continue
                if sold_any:
                    self.pending_buys.append((symbol, gap))
                    continue
                first = int(gap * FIRST_TRANCHE)
                if first < self.min_notional or cash_left < first * 0.5:
                    continue
                amount = min(first, cash_left)
                orders.append(self.buy(symbol, amount))
                cash_left -= amount
                rest = gap - first
                if rest >= self.min_notional:
                    self.pending_scale_in.append((seq + SCALE_IN_DELAY, symbol, rest))
        return orders[: self.caps["max_orders_per_bar"]]

    def buy(self, symbol, amount):
        return {
            "side": "buy",
            "client_id": self.client_id(),
            "symbol": symbol,
            "notional_quote_units": str(int(amount)),
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            orders = bot.on_batch(msg) if bot else []
            out.write(json.dumps({"type": "reply", "seq": msg["seq"], "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
