# Robustness calibration

Written by `scripts/others/robustness_calibration.py` on 2026-12-26: 160 strategy cases, default tests, 50 multiverse markets of 10 stocks over 10 years, Normal profile, 49 min.

Planted drift per day: clear 0.20%, weak 0.07% (see the script's docstring).

## Verdicts

| Group | cases | Robust | Promising | Rejected | Inconclusive |
|---|---|---|---|---|---|
| No edge: random long | 40 | 0 % | 8 % | 92 % | 0 % |
| No edge: random long / short | 40 | 0 % | 0 % | 100 % | 0 % |
| Planted edge: clear | 40 | 80 % | 20 % | 0 % | 0 % |
| Planted edge: weak | 40 | 42 % | 38 % | 20 % | 0 % |

## Limits

- No edge rated Robust: 0.0% (limit 5 %): **met**
- Clear planted edge Rejected: 0.0% (limit 20 %): **met**

## Per test (pass / watch / fail / not run)

| Test | No edge: random long | No edge: random long / short | Planted edge: clear | Planted edge: weak |
|---|---|---|---|---|
| Multiverse | 2 % / 72 % / 25 % / 0 % | 0 % / 0 % / 100 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % |
| Null test | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % |
| Lookahead probe | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % |
| Parameter sweep | 0 % / 18 % / 82 % / 0 % | 0 % / 0 % / 100 % / 0 % | 80 % / 8 % / 12 % / 0 % | 48 % / 18 % / 35 % / 0 % |
| Overfitting probability | 35 % / 35 % / 30 % / 0 % | 38 % / 30 % / 32 % / 0 % | 52 % / 48 % / 0 % / 0 % | 22 % / 68 % / 10 % / 0 % |
| Walk-forward | 30 % / 25 % / 45 % / 0 % | 18 % / 28 % / 55 % / 0 % | 88 % / 12 % / 0 % / 0 % | 60 % / 22 % / 18 % / 0 % |
| Trade Monte Carlo | 0 % / 100 % / 0 % / 0 % | 0 % / 100 % / 0 % / 0 % | 98 % / 2 % / 0 % / 0 % | 92 % / 8 % / 0 % / 0 % |
| Cost sensitivity | 50 % / 2 % / 48 % / 0 % | 35 % / 8 % / 57 % / 0 % | 100 % / 0 % / 0 % / 0 % | 90 % / 2 % / 8 % / 0 % |
| Beats the index | 0 % / 0 % / 100 % / 0 % | 0 % / 0 % / 100 % / 0 % | 100 % / 0 % / 0 % / 0 % | 100 % / 0 % / 0 % / 0 % |
| Deflated Sharpe | 0 % / 22 % / 78 % / 0 % | 0 % / 2 % / 98 % / 0 % | 90 % / 10 % / 0 % / 0 % | 20 % / 57 % / 22 % / 0 % |
| Risk sweep | 0 % / 75 % / 25 % / 0 % | 0 % / 57 % / 42 % / 0 % | 98 % / 2 % / 0 % / 0 % | 92 % / 8 % / 0 % / 0 % |

## Why cases are Rejected or miss Robust

Share of each group's cases where the test failed; a failed null, lookahead or multiverse test rejects on its own, two fails of any kind reject.

- No edge: random long: Beats the index 100%, Parameter sweep 82%, Deflated Sharpe 78%, Cost sensitivity 48%, Walk-forward 45%, Overfitting probability 30%, Multiverse 25%, Risk sweep 25%
- No edge: random long / short: Multiverse 100%, Parameter sweep 100%, Beats the index 100%, Deflated Sharpe 98%, Cost sensitivity 57%, Walk-forward 55%, Risk sweep 42%, Overfitting probability 32%
- Planted edge: clear: Parameter sweep 12%
- Planted edge: weak: Parameter sweep 35%, Deflated Sharpe 22%, Walk-forward 18%, Overfitting probability 10%, Cost sensitivity 8%

## Null test false alarms

400 independent sets of 10 random-walk markets, random entries (no edge).

| Rule | rejects a strategy with no edge |
|---|---|
| before: t > 2 | 0.00% |
| now: t > 2.821 (Student, 9 degrees of freedom, 1 %) | 0.00% |
| watch: t > 1 (unchanged, not a rejection) | 0.25% |

## Rules changed with formulas version 2

Both limits above are measured with the new rules; no limit was tuned to reach them.

| Test | before | now |
|---|---|---|
| Markets | 20 multiverse markets | 50 |
| Multiverse | Fail: median <= 0 and under half profitable; one fail = Promising | Fail: median <= 0; rejects on its own |
| Null test | Fail above t > 2 (about 4 % by chance with no costs) | Fail above the 1 % Student quantile |
| Beats the index, drawdown limit | the tested market only | all multiverse markets |
| Risk sweep | passed if any profile passed | the tested profile decides; another one passing = Watch |
| Deflated Sharpe | trial variance of the sweep, however small | never below 1 / (days - 1) |
| Sweep | losers could form a plateau | best <= 0 = Fail, best Sharpe < 0.1 at most Watch |
| Walk-forward | in-sample <= 0 and out-of-sample > 0 passed | in-sample under 1 %/y: Watch at most |

## Drawdown replay (risk of ruin, trade Monte Carlo, risk sweep)

127 saved runs with 30+ trades. A fair resampling has the real drawdown near its median. The block paths reuse the run's own days, so their tail column says less than their median column.

| Resampling | median of real / resampled median | real above the 95th percentile |
|---|---|---|
| trades one after another (before) | 1.16 | 20 % |
| daily returns in blocks (now) | 1.00 | 0 % |

