# Polar Washout Rider

![make.fun](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242.svg)
![rank](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/alina-dev626/polar-washout-rider/rank.svg)
![reward](https://make.fun/badge/u-gentle-badger-68-polar-night-sol-c2a96242/alina-dev626/polar-washout-rider/reward.svg)

Entry for the [Polar Night SOL Hourly Sprint](https://make.fun/bounty/u-gentle-badger-68-polar-night-sol-c2a96242)
on [make.fun](https://make.fun). Paper money only; no real funds are traded.

## Strategy

This is a top-5 field, so the rider leans aggressive: high exposure when the
market complex is rising, concentrated in the most washed-out names.

- **Contrarian ranking** — hourly Solana bars mean-revert at the 6-12h
  horizon, so assets are scored by negative blended momentum
  (-(0.6·r6 + 0.4·r12)) and the bot holds the three most oversold.
- **Freefall filter** — an asset down more than 1% in the last hour is pushed
  to the back of the queue: washed out is good, still collapsing is not.
- **Breadth-gated exposure** — total exposure scales from 20% to 90% with
  market breadth (share of assets up over 24h and share with EMA6 above
  EMA18), each holding capped at 25% of equity. That keeps enough exposure
  to beat buy-and-hold in an up window while mostly sitting out a selloff.
- **Mild-extension allowance** — picks may be at most slightly positive on
  the blended return, so a broad rally never leaves the bot in pure cash.
- **8-bar rebalancing** with a no-trade band keeps turnover and fees low,
  and a late-window safety net guarantees the minimum-trades guardrail.

Local dev-window grade (grade-local, process driver): net PnL -24.99 USDC
versus about -869 USDC for the buy-and-hold baseline, 61 trades, max
drawdown 2.91%, guardrails met, 0 rejected orders, reproduced byte for byte.
