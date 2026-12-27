# Strategy battery: realistic vs real (broad)

30 seeds x 20 symbols x 10 y, costs off both sides, capital 100,000. In band = the real value lies in the seeds' 10-90 % range.

Strategies: `buy_and_hold@1.0`, `week_trend_hold@1.1`, `rsi2_week@1.1`, `weekly_reversal@1.2`, `nr7_week@1.1`, `donchian_breakout@1.0`, `ma_cross@1.0`, `random_entry@1.0`

## Rules

| rule | result | detail |
|---|---|---|
| 1 coverage | pass | 47 of 56 pairs in band (84 %, need 80 %) |
| 2 same conclusion | pass | no strategy profitable in the seeds and clearly losing on real, or the reverse |
| 3 ranking | pass | Spearman real vs seed median 0.76 (need 0.6); 33 % of seeds >= 0.6 (need 25 %) |
| 4 effect not hard-coded | pass | spread non-zero and >= 10 % of seeds flat or reversed for rsi2_week, weekly_reversal, nr7_week |
| 5 null | **FAIL** | random_entry real +54.10 %, seed median +23.25 % (need |net| < 2 %) |
| diversity pair | pass | max |corr| of the INDEX returns over all seed pairs 0.067 (need < 0.1) |
| diversity spy | **FAIL** | max |corr| of a seed INDEX with SPY over shifts 0.150 (need < 0.1) |
| diversity paths | pass | INDEX decades: 21 up (CAGR > 2 %), 4 flat, 5 down (CAGR < -2 %) |

## Pairs

| strategy | metric | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|---|
| buy_and_hold | net return % | 303.77 | -17.84 | 15.01 | 55.90 | **no** |
| buy_and_hold | Sharpe | 0.73 | -0.44 | 0.25 | 0.58 | **no** |
| buy_and_hold | max DD % | -32.99 | -35.47 | -22.19 | -10.74 | yes |
| buy_and_hold | trades | 5.00 | 5.00 | 5.00 | 5.00 | yes |
| buy_and_hold | win rate % | 100.00 | 0.00 | 50.00 | 80.00 | **no** |
| buy_and_hold | avg R | nan | nan | nan | nan | **no** |
| buy_and_hold | long - short P&L % of capital | 303.77 | -17.84 | 15.01 | 55.90 | **no** |
| week_trend_hold | net return % | 1.06 | -10.74 | 5.33 | 53.27 | yes |
| week_trend_hold | Sharpe | 0.05 | -0.27 | 0.13 | 0.66 | yes |
| week_trend_hold | max DD % | -14.38 | -15.13 | -14.53 | -11.93 | yes |
| week_trend_hold | trades | 2395.00 | 1613.60 | 2404.50 | 2418.20 | yes |
| week_trend_hold | win rate % | 50.44 | 49.08 | 50.41 | 52.75 | yes |
| week_trend_hold | avg R | 0.00 | -0.01 | 0.01 | 0.04 | yes |
| week_trend_hold | long - short P&L % of capital | 25.65 | -0.38 | 22.31 | 104.75 | yes |
| rsi2_week | net return % | -3.67 | -5.51 | 14.52 | 47.98 | yes |
| rsi2_week | Sharpe | -0.05 | -0.10 | 0.33 | 0.74 | yes |
| rsi2_week | max DD % | -11.01 | -15.12 | -12.01 | -9.28 | yes |
| rsi2_week | trades | 1892.00 | 1632.00 | 1911.00 | 2007.00 | yes |
| rsi2_week | win rate % | 54.18 | 52.72 | 54.36 | 56.00 | yes |
| rsi2_week | avg R | 0.01 | -0.01 | 0.02 | 0.03 | yes |
| rsi2_week | long - short P&L % of capital | -5.52 | -2.88 | 16.73 | 58.77 | **no** |
| weekly_reversal | net return % | -8.84 | -12.10 | -2.47 | 26.95 | yes |
| weekly_reversal | Sharpe | -0.28 | -0.46 | -0.06 | 0.49 | yes |
| weekly_reversal | max DD % | -11.86 | -15.10 | -13.13 | -10.02 | yes |
| weekly_reversal | trades | 1099.00 | 777.40 | 1049.50 | 1122.50 | yes |
| weekly_reversal | win rate % | 50.50 | 47.66 | 50.35 | 52.31 | yes |
| weekly_reversal | avg R | -0.00 | -0.03 | -0.01 | 0.04 | yes |
| weekly_reversal | long - short P&L % of capital | 17.57 | -7.22 | 4.81 | 22.64 | yes |
| nr7_week | net return % | -6.99 | -11.95 | 2.45 | 34.22 | yes |
| nr7_week | Sharpe | -0.12 | -0.34 | 0.07 | 0.45 | yes |
| nr7_week | max DD % | -14.09 | -15.57 | -15.10 | -12.78 | yes |
| nr7_week | trades | 2186.00 | 867.00 | 1782.00 | 2405.60 | yes |
| nr7_week | win rate % | 48.54 | 47.29 | 49.13 | 51.23 | yes |
| nr7_week | avg R | -0.00 | -0.03 | 0.01 | 0.04 | yes |
| nr7_week | long - short P&L % of capital | 21.10 | -11.83 | 13.36 | 90.55 | yes |
| donchian_breakout | net return % | 45.00 | -9.95 | 65.55 | 266.28 | yes |
| donchian_breakout | Sharpe | 0.57 | -0.26 | 0.62 | 1.53 | yes |
| donchian_breakout | max DD % | -12.03 | -15.42 | -14.39 | -10.83 | yes |
| donchian_breakout | trades | 377.00 | 123.90 | 358.50 | 421.50 | yes |
| donchian_breakout | win rate % | 41.64 | 27.06 | 37.57 | 43.59 | yes |
| donchian_breakout | avg R | 0.30 | -0.28 | 0.26 | 0.78 | yes |
| donchian_breakout | long - short P&L % of capital | 45.00 | -9.95 | 65.55 | 266.28 | yes |
| ma_cross | net return % | 36.47 | -11.50 | 25.69 | 100.60 | yes |
| ma_cross | Sharpe | 0.54 | -0.38 | 0.37 | 0.88 | yes |
| ma_cross | max DD % | -14.99 | -15.97 | -15.07 | -12.36 | yes |
| ma_cross | trades | 180.00 | 34.50 | 118.00 | 177.50 | **no** |
| ma_cross | win rate % | 30.56 | 14.24 | 23.78 | 29.99 | **no** |
| ma_cross | avg R | 0.52 | -0.38 | 0.54 | 1.67 | yes |
| ma_cross | long - short P&L % of capital | 36.47 | -11.50 | 25.69 | 100.60 | yes |
| random_entry | net return % | 54.10 | -7.65 | 23.25 | 194.00 | yes |
| random_entry | Sharpe | 0.54 | -0.13 | 0.33 | 1.17 | yes |
| random_entry | max DD % | -12.22 | -15.65 | -15.06 | -12.70 | **no** |
| random_entry | trades | 593.00 | 170.60 | 569.50 | 603.00 | yes |
| random_entry | win rate % | 42.83 | 35.00 | 41.07 | 48.58 | yes |
| random_entry | avg R | 0.14 | -0.08 | 0.12 | 0.48 | yes |
| random_entry | long - short P&L % of capital | 54.10 | -7.65 | 23.25 | 194.00 | yes |

Failing pairs: buy_and_hold/net, buy_and_hold/sharpe, buy_and_hold/win, buy_and_hold/avg_r, buy_and_hold/ls, rsi2_week/ls, ma_cross/trades, ma_cross/win, random_entry/maxdd
