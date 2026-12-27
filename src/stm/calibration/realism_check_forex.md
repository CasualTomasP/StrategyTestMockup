# Realism checks: forex (preset `fx_majors`)

**FAIL**, 100 seeds, checks 9,10,11,12. Real data = the held-out part (stm/generator/realism.py). Reproduce: `scripts\others\realism_check.py forex`.

Checks 9 and 11 use ordinary markets only (no random shocks, no crash regime; real crash stretches and shock gaps left out, `realism.ordinary`); 10, 12 and the INDEX growth use the full generator.

The first look at this held-out part (prices 2012, 2014 and 2016, ticks of March, June, September and December 2024 and 2025, downloaded after the split was fixed); the parts checked before belong to the fit part.

Misses: 1Day gap (ATR), 1Day lower wick, 1Hour close near an end, 1Hour narrow range, 1Hour outside, 1Hour overnight var share, 1Hour range / ATR, 15Min close near an end, 15Min range / ATR, 5Min ac r lag1 (bar), 1Min abs(r) last30/midday, 1Min ac abs(r) lag1 (bar), 1Min ac abs(r) lag1 (bar, deseasonalised), 1Min overnight var share, 1Min volume ~ range, NZDUSD seed vs real history, any shift, rsi2 mae (R), inside_bar trades

## 9. Realistic

**pass** forex daily: 29 of 31 measures pass (94%, need 90 %); inside the band 94%; spread over 3x real: 0

For information, full generator (shocks and crashes) against all real data: 29 of 31 pass (94%).

**FAIL** forex intraday: 106 of 119 measures pass (89%, need 90 %); inside the band 96%; spread over 3x real: 9

For information, full generator (shocks and crashes) against all real data: 106 of 119 pass (89%).

| measure | real (held out) | seeds 2.5 % | seeds 97.5 % | seed / real spread | result |
|---|---|---|---|---|---|
| 1Day ac abs(r) lag1 | 0.002265 | -0.03122 | 0.1533 | 0.68 | pass |
| 1Day ac abs(r) lag20 | 0.04204 | -0.06233 | 0.07717 | 0.91 | pass |
| 1Day ac abs(r) lag5 | 0.1072 | -0.03102 | 0.1245 | 0.63 | pass |
| 1Day ac abs(r) lag60 | 0.01125 | -0.05099 | 0.05227 | 0.98 | pass |
| 1Day ac r lag1 | 0.02137 | -0.09797 | 0.08059 | 0.75 | pass |
| 1Day ac r lag2 | -0.005558 | -0.1007 | 0.09604 | 0.78 | pass |
| 1Day ac r lag5 | 0.0198 | -0.09369 | 0.09398 | 1.35 | pass |
| 1Day body / range | 0.4491 | 0.4365 | 0.4764 | 1.32 | pass |
| 1Day close near an end | 0.4202 | 0.416 | 0.498 | 0.93 | pass |
| 1Day close position | 0.4897 | 0.4688 | 0.5067 | 0.51 | pass |
| 1Day corr(range_t, abs(r_t+1)) | 0.06569 | -0.005934 | 0.1917 | 0.51 | pass |
| 1Day drift (CAGR) | -0.01346 | -0.1011 | 0.08291 | 1.19 | pass |
| 1Day gap (ATR) | 0.004518 | 0.004893 | 0.01511 | 0.84 | **outside** |
| 1Day gap fill | 0.7407 | 0.5882 | 1 | 1.87 | pass |
| 1Day inside | 0.1387 | 0.107 | 0.1513 | 1.17 | pass |
| 1Day kurtosis | 3.876 | 2.84 | 4.491 | 0.39 | pass |
| 1Day leverage corr(r_t, r2_t+1) | 0.01409 | -0.08713 | 0.07469 | 0.99 | pass |
| 1Day lower wick | 0.2758 | 0.2356 | 0.2714 | 0.58 | **outside** |
| 1Day narrow range | 0.1387 | 0.08183 | 0.1513 | 1.17 | pass |
| 1Day outside | 0.1176 | 0.1028 | 0.1429 | 1.42 | pass |
| 1Day overnight var share | 0.02954 | 0.001333 | 0.04414 | 1.55 | pass |
| 1Day pair correlation | 0.4309 | 0.2353 | 0.6903 | 1.57 | pass |
| 1Day range % | 0.7374 | 0.468 | 1.472 | 2.12 | pass |
| 1Day range / ATR | 0.9106 | 0.8935 | 0.9569 | 0.92 | pass |
| 1Day range autocorr lag1 | 0.2184 | 0.02818 | 0.3525 | 0.55 | pass |
| 1Day skew | 0.04991 | -0.1941 | 0.1868 | 0.71 | pass |
| 1Day upper wick | 0.2784 | 0.2744 | 0.3032 | 0.52 | pass |
| 1Day vol | 0.08071 | 0.05058 | 0.1537 | 1.74 | pass |
| 1Day weekly ac lag1 | -0.102 | -0.1946 | 0.1562 | 1.12 | pass |
| 1Day wide range | 0.08403 | 0.07563 | 0.1176 | 0.85 | pass |
| 1Day zero-return | 0 | 0 | 0 | 0.00 | pass |
| 1Hour abs(r) last30/midday | 1.27 | 0.793 | 1.41 | 0.77 | pass |
| 1Hour ac abs(r) lag1 (bar) | 0.1363 | 0.02535 | 0.1839 | 0.76 | pass |
| 1Hour ac abs(r) lag1 (bar, deseasonalised) | 0.04843 | -0.02243 | 0.1794 | 0.91 | pass |
| 1Hour ac r lag1 (bar) | -0.007764 | -0.07169 | 0.07895 | 1.09 | pass |
| 1Hour body / range | 0.4414 | 0.4126 | 0.483 | 2.20 | pass |
| 1Hour close near an end | 0.4227 | 0.4345 | 0.5204 | 1.26 | **outside** |
| 1Hour close position | 0.5004 | 0.4828 | 0.5122 | 0.88 | pass |
| 1Hour gap (ATR) | 0.006464 | 0.004244 | 0.01619 | 0.77 | pass |
| 1Hour gap fill | 0.9167 | 0.3937 | 1 | 1.82 | pass |
| 1Hour inside | 0.1717 | 0.1148 | 0.2491 | 1.79 | pass |
| 1Hour lower wick | 0.2776 | 0.2526 | 0.289 | 1.33 | pass |
| 1Hour narrow range | 0.2489 | 0.1963 | 0.5034 | 3.06 | **too wide** |
| 1Hour outside | 0.1041 | 0.1052 | 0.2276 | 3.04 | **outside** |
| 1Hour overnight var share | 0.01027 | 0.0008963 | 0.1012 | 3.31 | **too wide** |
| 1Hour range % | 0.14 | 0.0651 | 0.2531 | 1.69 | pass |
| 1Hour range / ATR | 0.8475 | 0.5956 | 0.9153 | 3.78 | **too wide** |
| 1Hour upper wick | 0.2787 | 0.2592 | 0.2967 | 1.63 | pass |
| 1Hour vol (annual) | 0.09258 | 0.05132 | 0.1747 | 1.50 | pass |
| 1Hour volume first 30 min | 0.01345 | 0.006896 | 0.02168 | 0.84 | pass |
| 1Hour volume last 30 min | 0.02099 | 0.01406 | 0.0341 | 1.11 | pass |
| 1Hour volume midday | 0.364 | 0.3431 | 0.4169 | 1.33 | pass |
| 1Hour volume open30/midday | 0.412 | 0.2025 | 0.5744 | 0.67 | pass |
| 1Hour volume persistence | 0.5827 | 0.4518 | 0.7712 | 1.11 | pass |
| 1Hour volume spread | 0.3989 | 0.3898 | 0.7197 | 1.72 | pass |
| 1Hour volume ~ range | 0.5782 | 0.5342 | 0.8633 | 1.23 | pass |
| 1Hour volume ~ return | 0.3325 | 0.1747 | 0.5083 | 1.54 | pass |
| 1Hour wide range | 0.1513 | 0.1481 | 0.2157 | 1.39 | pass |
| 1Hour zero-return | 0.004292 | 0.002146 | 0.02146 | 0.27 | pass |
| 1Hour zero-return share | 0.004348 | 0.002174 | 0.02071 | 0.25 | pass |
| 15Min abs(r) last30/midday | 1.369 | 0.9252 | 1.499 | 0.74 | pass |
| 15Min abs(r) open30/midday | 0.6673 | 0.5804 | 1.333 | 1.46 | pass |
| 15Min ac abs(r) lag1 (bar) | 0.2101 | 0.07235 | 0.3509 | 1.68 | pass |
| 15Min ac abs(r) lag1 (bar, deseasonalised) | 0.1398 | 0.003675 | 0.3855 | 2.02 | pass |
| 15Min ac r lag1 (bar) | -0.0141 | -0.03788 | 0.03306 | 0.79 | pass |
| 15Min body / range | 0.4679 | 0.4356 | 0.4789 | 2.01 | pass |
| 15Min close near an end | 0.4551 | 0.4674 | 0.5221 | 1.20 | **outside** |
| 15Min close position | 0.5008 | 0.4905 | 0.5048 | 0.64 | pass |
| 15Min gap (ATR) | 0.006464 | 0.005435 | 0.01752 | 0.77 | pass |
| 15Min gap fill | 0.9167 | 0.3333 | 1 | 2.00 | pass |
| 15Min inside | 0.1729 | 0.1125 | 0.1729 | 0.67 | pass |
| 15Min lower wick | 0.2644 | 0.2585 | 0.2833 | 1.57 | pass |
| 15Min narrow range | 0.2303 | 0.1534 | 0.4148 | 2.98 | pass |
| 15Min outside | 0.09942 | 0.08364 | 0.1244 | 2.57 | pass |
| 15Min overnight var share | 0.01027 | 0.007451 | 0.08511 | 2.56 | pass |
| 15Min range % | 0.0684 | 0.03122 | 0.1181 | 1.57 | pass |
| 15Min range / ATR | 0.8706 | 0.7378 | 0.9127 | 3.41 | **too wide** |
| 15Min upper wick | 0.2691 | 0.2618 | 0.2823 | 1.26 | pass |
| 15Min vol (annual) | 0.0969 | 0.05152 | 0.1621 | 1.36 | pass |
| 15Min volume first 30 min | 0.00431 | 0.002544 | 0.00856 | 1.06 | pass |
| 15Min volume last 30 min | 0.01126 | 0.007669 | 0.01837 | 1.03 | pass |
| 15Min volume midday | 0.3554 | 0.3486 | 0.4062 | 1.16 | pass |
| 15Min volume open30/midday | 0.2866 | 0.1534 | 0.4845 | 0.91 | pass |
| 15Min volume persistence | 0.6685 | 0.6015 | 0.7992 | 0.93 | pass |
| 15Min volume spread | 0.4636 | 0.4226 | 0.6822 | 1.38 | pass |
| 15Min volume ~ range | 0.5884 | 0.4169 | 0.8126 | 2.12 | pass |
| 15Min volume ~ return | 0.3091 | 0.2593 | 0.5039 | 1.46 | pass |
| 15Min wide range | 0.1432 | 0.1199 | 0.2033 | 2.00 | pass |
| 15Min zero-return | 0.01207 | 0.004971 | 0.04088 | 0.47 | pass |
| 15Min zero-return share | 0.01237 | 0.004987 | 0.04104 | 0.48 | pass |
| 5Min abs(r) last30/midday | 1.387 | 0.8084 | 1.535 | 1.01 | pass |
| 5Min abs(r) open30/midday | 0.7582 | 0.6165 | 1.302 | 1.09 | pass |
| 5Min ac abs(r) lag1 (bar) | 0.2468 | 0.08366 | 0.3929 | 2.42 | pass |
| 5Min ac abs(r) lag1 (bar, deseasonalised) | 0.1704 | -0.004627 | 0.4185 | 2.28 | pass |
| 5Min ac r lag1 (bar) | -0.04594 | -0.03393 | 0.03288 | 1.01 | **outside** |
| 5Min body / range | 0.4943 | 0.4557 | 0.5182 | 2.72 | pass |
| 5Min close near an end | 0.4946 | 0.4914 | 0.5573 | 1.41 | pass |
| 5Min close position | 0.5001 | 0.494 | 0.5041 | 0.84 | pass |
| 5Min gap (ATR) | 0.006464 | 0.004967 | 0.01762 | 0.81 | pass |
| 5Min gap fill | 0.9167 | 0.3333 | 1 | 1.63 | pass |
| 5Min inside | 0.1813 | 0.1297 | 0.2019 | 0.72 | pass |
| 5Min lower wick | 0.2522 | 0.2389 | 0.2715 | 2.18 | pass |
| 5Min narrow range | 0.2169 | 0.159 | 0.3465 | 1.67 | pass |
| 5Min outside | 0.09398 | 0.07524 | 0.1043 | 1.46 | pass |
| 5Min overnight var share | 0.01027 | 0.001045 | 0.07113 | 2.31 | pass |
| 5Min range % | 0.0381 | 0.01717 | 0.06915 | 1.68 | pass |
| 5Min range / ATR | 0.8821 | 0.7982 | 0.9125 | 2.51 | pass |
| 5Min upper wick | 0.2557 | 0.2441 | 0.2723 | 2.15 | pass |
| 5Min vol (annual) | 0.09572 | 0.05141 | 0.1709 | 1.44 | pass |
| 5Min volume first 30 min | 0.00431 | 0.002638 | 0.007607 | 0.88 | pass |
| 5Min volume last 30 min | 0.01126 | 0.007289 | 0.01627 | 0.86 | pass |
| 5Min volume midday | 0.3702 | 0.3482 | 0.4226 | 1.45 | pass |
| 5Min volume open30/midday | 0.2866 | 0.1482 | 0.4095 | 0.72 | pass |
| 5Min volume persistence | 0.6922 | 0.6004 | 0.8196 | 1.34 | pass |
| 5Min volume spread | 0.5205 | 0.4921 | 0.7689 | 1.41 | pass |
| 5Min volume ~ range | 0.5976 | 0.4523 | 0.8032 | 2.55 | pass |
| 5Min volume ~ return | 0.3006 | 0.1633 | 0.4612 | 2.42 | pass |
| 5Min wide range | 0.1393 | 0.1188 | 0.1857 | 1.55 | pass |
| 5Min zero-return | 0.02149 | 0.009572 | 0.07598 | 0.72 | pass |
| 5Min zero-return share | 0.0216 | 0.009582 | 0.0764 | 0.72 | pass |
| 1Min abs(r) last30/midday | 1.487 | 0.9328 | 1.403 | 0.59 | **outside** |
| 1Min abs(r) open30/midday | 0.8699 | 0.6741 | 1.361 | 1.04 | pass |
| 1Min ac abs(r) lag1 (bar) | 0.2725 | 0.08274 | 0.4521 | 4.04 | **too wide** |
| 1Min ac abs(r) lag1 (bar, deseasonalised) | 0.1874 | -0.001125 | 0.489 | 3.15 | **too wide** |
| 1Min ac r lag1 (bar) | -0.01698 | -0.02054 | 0.01218 | 0.71 | pass |
| 1Min body / range | 0.5457 | 0.518 | 0.5923 | 1.32 | pass |
| 1Min close near an end | 0.5757 | 0.5319 | 0.6266 | 0.98 | pass |
| 1Min close position | 0.5005 | 0.4985 | 0.5017 | 0.20 | pass |
| 1Min gap (ATR) | 0.006464 | 0.005069 | 0.01698 | 0.87 | pass |
| 1Min gap fill | 1 | 0.3208 | 1 | 2.04 | pass |
| 1Min inside | 0.2292 | 0.1643 | 0.3056 | 1.20 | pass |
| 1Min lower wick | 0.225 | 0.2032 | 0.2402 | 1.31 | pass |
| 1Min narrow range | 0.2905 | 0.1944 | 0.3465 | 0.90 | pass |
| 1Min outside | 0.08515 | 0.0531 | 0.09695 | 1.98 | pass |
| 1Min overnight var share | 0.008639 | 0.0007091 | 0.1241 | 4.27 | **too wide** |
| 1Min range % | 0.01463 | 0.004771 | 0.02607 | 1.82 | pass |
| 1Min range / ATR | 0.8509 | 0.8046 | 0.9037 | 0.76 | pass |
| 1Min upper wick | 0.2297 | 0.2054 | 0.2417 | 1.18 | pass |
| 1Min vol (annual) | 0.09797 | 0.04986 | 0.1603 | 1.31 | pass |
| 1Min volume first 30 min | 0.00431 | 0.002784 | 0.007804 | 0.88 | pass |
| 1Min volume last 30 min | 0.01126 | 0.007223 | 0.01661 | 0.90 | pass |
| 1Min volume midday | 0.3665 | 0.3612 | 0.4056 | 0.87 | pass |
| 1Min volume open30/midday | 0.2866 | 0.1617 | 0.4465 | 0.79 | pass |
| 1Min volume persistence | 0.6034 | 0.3912 | 0.7778 | 2.01 | pass |
| 1Min volume spread | 0.6528 | 0.4383 | 0.7236 | 1.53 | pass |
| 1Min volume ~ range | 0.6249 | 0.4514 | 0.7694 | 4.05 | **too wide** |
| 1Min volume ~ return | 0.2855 | 0.263 | 0.4819 | 2.32 | pass |
| 1Min wide range | 0.1593 | 0.1349 | 0.1903 | 1.29 | pass |
| 1Min zero-return | 0.07031 | 0.02183 | 0.1692 | 1.18 | pass |
| 1Min zero-return share | 0.07036 | 0.02185 | 0.1693 | 1.18 | pass |

## 10. Not copied

| series | test | largest abs correlation | chance limit | result |
|---|---|---|---|---|
| EURUSD | seed vs real history, any shift | 0.504 | 0.596 | pass |
| EURUSD | seed vs seed | 0.246 | 0.296 | pass |
| GBPUSD | seed vs real history, any shift | 0.559 | 0.774 | pass |
| GBPUSD | seed vs seed | 0.262 | 0.310 | pass |
| USDJPY | seed vs real history, any shift | 0.454 | 0.547 | pass |
| USDJPY | seed vs seed | 0.236 | 0.307 | pass |
| USDCHF | seed vs real history, any shift | 0.517 | 1.161 | pass |
| USDCHF | seed vs seed | 0.223 | 0.309 | pass |
| AUDUSD | seed vs real history, any shift | 0.584 | 0.812 | pass |
| AUDUSD | seed vs seed | 0.278 | 0.306 | pass |
| USDCAD | seed vs real history, any shift | 0.602 | 0.681 | pass |
| USDCAD | seed vs seed | 0.233 | 0.330 | pass |
| NZDUSD | seed vs real history, any shift | 0.635 | 0.573 | **FAIL** |
| NZDUSD | seed vs seed | 0.252 | 0.298 | pass |

## 11. Strategies behave the same (costs on)

**pass** forex strategies: 45 of 47 pairs inside (96%, need 90 %)

For information, full generator against all real data: 45 of 47 inside (96%).

7 symbols, 1 years, 100 seeds, real = held-out data without crash stretches and shock gaps.

| strategy | figure | real | seeds 2.5 % | seeds 97.5 % | result |
|---|---|---|---|---|---|
| buy_and_hold | trades | 5 | 5 | 5 | pass |
| buy_and_hold | holding (bars) | 6.05e+03 | 6.05e+03 | 6.05e+03 | pass |
| buy_and_hold | stop exits | 0 | 0 | 0 | pass |
| buy_and_hold | target exits | 0 | 0 | 0 | pass |
| buy_and_hold | cost per trade (bps) | 3.98 | 3.91 | 4.01 | pass |
| rsi2 | trades | 917 | 869 | 1.15e+03 | pass |
| rsi2 | holding (bars) | 3.72 | 3.58 | 4 | pass |
| rsi2 | stop exits | 0.0927 | 0.0897 | 0.182 | pass |
| rsi2 | target exits | 0 | 0 | 0 | pass |
| rsi2 | mfe (R) | 0.279 | 0.253 | 0.367 | pass |
| rsi2 | mae (R) | -0.321 | -0.372 | -0.322 | **outside** |
| rsi2 | cost per trade (bps) | 3.28 | 3.24 | 3.5 | pass |
| inside_bar | trades | 1.32e+03 | 641 | 1.31e+03 | **outside** |
| inside_bar | holding (bars) | 8.99 | 7.2 | 10.4 | pass |
| inside_bar | stop exits | 0.69 | 0.668 | 0.77 | pass |
| inside_bar | target exits | 0.307 | 0.23 | 0.331 | pass |
| inside_bar | mfe (R) | 0.779 | 0.482 | 0.821 | pass |
| inside_bar | mae (R) | -0.641 | -0.662 | -0.439 | pass |
| inside_bar | cost per trade (bps) | 3.3 | 3.25 | 3.6 | pass |
| bollinger_fade | trades | 1.04e+03 | 949 | 1.06e+03 | pass |
| bollinger_fade | holding (bars) | 8.48 | 7.97 | 8.83 | pass |
| bollinger_fade | stop exits | 0.315 | 0.275 | 0.359 | pass |
| bollinger_fade | target exits | 0 | 0 | 0 | pass |
| bollinger_fade | mfe (R) | 0.475 | 0.462 | 0.614 | pass |
| bollinger_fade | mae (R) | -0.481 | -0.517 | -0.43 | pass |
| bollinger_fade | cost per trade (bps) | 3.33 | 3.26 | 3.6 | pass |
| donchian_breakout | trades | 672 | 576 | 679 | pass |
| donchian_breakout | holding (bars) | 21.6 | 19 | 23.7 | pass |
| donchian_breakout | stop exits | 0.293 | 0.256 | 0.465 | pass |
| donchian_breakout | target exits | 0 | 0 | 0 | pass |
| donchian_breakout | mfe (R) | 1.21 | 1.1 | 1.47 | pass |
| donchian_breakout | mae (R) | -0.529 | -0.572 | -0.494 | pass |
| donchian_breakout | cost per trade (bps) | 3.37 | 3.29 | 3.68 | pass |
| ma_cross | trades | 366 | 334 | 431 | pass |
| ma_cross | holding (bars) | 42.3 | 32.7 | 43.9 | pass |
| ma_cross | stop exits | 0.585 | 0.497 | 0.703 | pass |
| ma_cross | target exits | 0 | 0 | 0 | pass |
| ma_cross | mfe (R) | 2.05 | 1.62 | 2.29 | pass |
| ma_cross | mae (R) | -0.597 | -0.675 | -0.56 | pass |
| ma_cross | cost per trade (bps) | 3.37 | 3.29 | 3.76 | pass |
| random_entry | trades | 639 | 624 | 665 | pass |
| random_entry | holding (bars) | 14.4 | 12.9 | 15.1 | pass |
| random_entry | stop exits | 0.51 | 0.456 | 0.591 | pass |
| random_entry | target exits | 0 | 0 | 0 | pass |
| random_entry | mfe (R) | 1.08 | 1.04 | 1.31 | pass |
| random_entry | mae (R) | -0.592 | -0.628 | -0.517 | pass |
| random_entry | cost per trade (bps) | 3.3 | 3.26 | 3.59 | pass |

Profit alarms (real result outside the whole seed range): none
Skipped strategies: none

## 12. Pure chance

**pass** forex random entry minus exposure x market growth: mean -5.00 % (2 standard errors 0.40 %, must not be above); real -5.41 %

