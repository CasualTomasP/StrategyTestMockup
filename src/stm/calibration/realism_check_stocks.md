# Realism checks: stocks (preset `realistic`)

**FAIL**, 100 seeds, checks 9,10,11,12. Real data = the held-out part (stm/generator/realism.py). Reproduce: `scripts\others\realism_check.py stocks`.

Checks 9 and 11 use ordinary markets only (no random shocks, no crash regime; real crash stretches and shock gaps left out, `realism.ordinary`); 10, 12 and the INDEX growth use the full generator.

Daily: the sixth look at its held-out part, nothing daily was refitted since the fourth (the fifth ran with the intraday curve in the daily bars by mistake: 47 of 54 strategy figures). Intraday: the first look at 2017, 2019 and 2021 (downloaded after the split was fixed); the years checked before belong to the fit part.

Misses: 1Day gap (ATR), 1Day kurtosis, 1Day zero-return, 1Hour inside, 15Min close position, 15Min outside, 15Min zero-return, 15Min zero-return share, 5Min body / range, 5Min inside, 5Min lower wick, 5Min zero-return, 5Min zero-return share, 1Min inside, 1Min zero-return, 1Min zero-return share, inside_bar trades, ma_cross holding (bars), ma_cross mfe (R), ma_cross cost per trade (bps), random_entry trades

## 9. Realistic

**pass** stocks daily: 48 of 51 measures pass (94%, need 90 %); inside the band 96%; spread over 3x real: 1

For information, full generator (shocks and crashes) against all real data: 47 of 51 pass (92%).

**FAIL** stocks intraday: 110 of 123 measures pass (89%, need 90 %); inside the band 89%; spread over 3x real: 0

For information, full generator (shocks and crashes) against all real data: 104 of 123 pass (85%).

| measure | real (held out) | seeds 2.5 % | seeds 97.5 % | seed / real spread | result |
|---|---|---|---|---|---|
| 1Day ac abs(r) lag1 | 0.04496 | -0.001182 | 0.1982 | 0.88 | pass |
| 1Day ac abs(r) lag20 | -0.0029 | -0.03219 | 0.063 | 0.69 | pass |
| 1Day ac abs(r) lag5 | 0.01702 | -0.01318 | 0.168 | 1.01 | pass |
| 1Day ac abs(r) lag60 | -0.002817 | -0.05096 | 0.02556 | 0.63 | pass |
| 1Day ac r lag1 | -0.01351 | -0.09272 | 0.03098 | 1.03 | pass |
| 1Day ac r lag2 | -0.0164 | -0.06033 | 0.05126 | 0.81 | pass |
| 1Day ac r lag5 | -0.008529 | -0.05967 | 0.05373 | 0.98 | pass |
| 1Day body / range | 0.4514 | 0.4291 | 0.4829 | 1.80 | pass |
| 1Day close near an end | 0.4454 | 0.4013 | 0.4549 | 0.81 | pass |
| 1Day close position | 0.5066 | 0.474 | 0.5241 | 1.35 | pass |
| 1Day corr(range_t, abs(r_t+1)) | 0.112 | 0.01753 | 0.298 | 1.23 | pass |
| 1Day drift (CAGR) | 0.1193 | -0.3918 | 0.4039 | 1.22 | pass |
| 1Day gap (ATR) | 0.1706 | 0.1163 | 0.1536 | 0.44 | **outside** |
| 1Day gap fill | 0.617 | 0.5849 | 0.6491 | 0.46 | pass |
| 1Day index ac abs(r) lag1 | 0.005715 | -0.05463 | 0.3868 | 0.98 | pass |
| 1Day index ac abs(r) lag20 | 0.03691 | -0.08633 | 0.1858 | 1.20 | pass |
| 1Day index ac abs(r) lag5 | 0.08315 | -0.04981 | 0.2844 | 1.41 | pass |
| 1Day index ac abs(r) lag60 | -0.03277 | -0.1393 | 0.107 | 0.92 | pass |
| 1Day index ac r lag1 | -0.0001258 | -0.1706 | 0.1223 | 1.61 | pass |
| 1Day index ac r lag2 | -0.05585 | -0.1373 | 0.126 | 0.83 | pass |
| 1Day index ac r lag5 | 0.001235 | -0.1011 | 0.1087 | 1.22 | pass |
| 1Day index corr(range_t, abs(r_t+1)) | 0.1806 | -0.0425 | 0.4678 | 1.27 | pass |
| 1Day index drift (CAGR) | 0.2303 | -0.2052 | 0.4609 | 1.22 | pass |
| 1Day index kurtosis | 4.237 | 3.053 | 16.63 | 2.09 | pass |
| 1Day index leverage corr(r_t, r2_t+1) | -0.08921 | -0.1271 | 0.1601 | 0.87 | pass |
| 1Day index max drawdown | -0.1016 | -0.2733 | -0.0374 | 1.16 | pass |
| 1Day index overnight var share | 0.3571 | 0.1215 | 0.3779 | 1.00 | pass |
| 1Day index range autocorr lag1 | 0.3436 | 0.003763 | 0.6339 | 1.02 | pass |
| 1Day index skew | -0.2247 | -1.297 | 1.568 | 1.92 | pass |
| 1Day index vol | 0.13 | 0.07497 | 0.2907 | 1.25 | pass |
| 1Day inside | 0.1261 | 0.1081 | 0.1398 | 0.64 | pass |
| 1Day kurtosis | 5.993 | 4.289 | 26.01 | 5.04 | **too wide** |
| 1Day leverage corr(r_t, r2_t+1) | -0.01094 | -0.04798 | 0.07607 | 0.95 | pass |
| 1Day lower wick | 0.2761 | 0.2509 | 0.2873 | 1.49 | pass |
| 1Day narrow range | 0.1681 | 0.129 | 0.2259 | 1.69 | pass |
| 1Day outside | 0.09034 | 0.08193 | 0.1113 | 1.12 | pass |
| 1Day overnight var share | 0.2641 | 0.1399 | 0.5067 | 1.85 | pass |
| 1Day pair correlation | 0.1913 | 0.061 | 0.4148 | 0.89 | pass |
| 1Day range % | 2.225 | 1.112 | 4.139 | 1.59 | pass |
| 1Day range / ATR | 0.8422 | 0.8144 | 0.9007 | 1.52 | pass |
| 1Day range autocorr lag1 | 0.2315 | 0.1346 | 0.5465 | 1.46 | pass |
| 1Day skew | -0.04194 | -0.8058 | 1.202 | 2.23 | pass |
| 1Day upper wick | 0.2733 | 0.2572 | 0.289 | 1.02 | pass |
| 1Day vol | 0.2998 | 0.184 | 0.6138 | 1.38 | pass |
| 1Day volume persistence | 0.5214 | 0.4371 | 0.6642 | 1.39 | pass |
| 1Day volume spread | 0.3855 | 0.3767 | 0.5139 | 1.30 | pass |
| 1Day volume ~ range | 0.5488 | 0.4947 | 0.7441 | 1.43 | pass |
| 1Day volume ~ return | 0.4297 | 0.4122 | 0.5523 | 0.92 | pass |
| 1Day weekly ac lag1 | -0.04454 | -0.141 | 0.08353 | 1.23 | pass |
| 1Day wide range | 0.08824 | 0.06092 | 0.1072 | 0.92 | pass |
| 1Day zero-return | 0.004202 | 0 | 0 | 0.00 | **outside** |
| 1Hour abs(r) last30/midday | 0.9043 | 0.7327 | 1.13 | 0.66 | pass |
| 1Hour ac abs(r) lag1 (bar) | 0.103 | -0.04224 | 0.1567 | 0.58 | pass |
| 1Hour ac abs(r) lag1 (bar, deseasonalised) | 0.07842 | -0.04012 | 0.1588 | 0.53 | pass |
| 1Hour ac r lag1 (bar) | -0.01199 | -0.09456 | 0.06765 | 0.55 | pass |
| 1Hour body / range | 0.4491 | 0.4098 | 0.4788 | 1.44 | pass |
| 1Hour close near an end | 0.4286 | 0.4225 | 0.5219 | 0.96 | pass |
| 1Hour close position | 0.5252 | 0.4732 | 0.5293 | 0.75 | pass |
| 1Hour gap (ATR) | 0.2184 | 0.1747 | 0.3435 | 0.97 | pass |
| 1Hour gap fill | 0.5677 | 0.4318 | 0.6626 | 0.69 | pass |
| 1Hour index vol (annual) | 0.1321 | 0.06085 | 0.2101 | 0.81 | pass |
| 1Hour inside | 0.1984 | 0.1429 | 0.1905 | 0.64 | **outside** |
| 1Hour lower wick | 0.2686 | 0.2549 | 0.2971 | 1.04 | pass |
| 1Hour narrow range | 0.3373 | 0.3014 | 0.391 | 0.51 | pass |
| 1Hour outside | 0.09921 | 0.08333 | 0.1211 | 0.64 | pass |
| 1Hour overnight var share | 0.2461 | 0.1972 | 0.5466 | 0.58 | pass |
| 1Hour range % | 0.5158 | 0.2792 | 1.038 | 1.15 | pass |
| 1Hour range / ATR | 0.7408 | 0.6956 | 0.7921 | 0.64 | pass |
| 1Hour upper wick | 0.2736 | 0.2541 | 0.2986 | 0.88 | pass |
| 1Hour vol (annual) | 0.1426 | 0.07404 | 0.295 | 1.06 | pass |
| 1Hour volume first 30 min | 0.2536 | 0.244 | 0.2891 | 0.66 | pass |
| 1Hour volume last 30 min | 0.164 | 0.1508 | 0.1889 | 0.54 | pass |
| 1Hour volume midday | 0.2003 | 0.1915 | 0.2087 | 0.71 | pass |
| 1Hour volume open30/midday | 2.506 | 2.384 | 3.027 | 0.75 | pass |
| 1Hour volume persistence | 0.592 | 0.5513 | 0.7413 | 0.64 | pass |
| 1Hour volume spread | 0.3561 | 0.293 | 0.4075 | 0.16 | pass |
| 1Hour volume ~ range | 0.5767 | 0.4664 | 0.6819 | 0.86 | pass |
| 1Hour volume ~ return | 0.326 | 0.2715 | 0.4516 | 0.84 | pass |
| 1Hour wide range | 0.1349 | 0.1051 | 0.1468 | 0.61 | pass |
| 1Hour zero-return | 0.005952 | 0 | 0.007937 | 0.29 | pass |
| 1Hour zero-return share | 0.00625 | 0 | 0.008333 | 0.29 | pass |
| 15Min abs(r) last30/midday | 1.191 | 1.065 | 1.631 | 1.09 | pass |
| 15Min abs(r) open30/midday | 2.406 | 1.643 | 2.665 | 0.98 | pass |
| 15Min ac abs(r) lag1 (bar) | 0.1799 | 0.0551 | 0.2231 | 0.91 | pass |
| 15Min ac abs(r) lag1 (bar, deseasonalised) | 0.1089 | 0.00875 | 0.2222 | 1.66 | pass |
| 15Min ac r lag1 (bar) | -0.03647 | -0.0533 | 0.03859 | 0.61 | pass |
| 15Min body / range | 0.4587 | 0.4189 | 0.4692 | 1.76 | pass |
| 15Min close near an end | 0.4536 | 0.4437 | 0.5124 | 1.50 | pass |
| 15Min close position | 0.5145 | 0.4842 | 0.5128 | 0.71 | **outside** |
| 15Min gap (ATR) | 0.2184 | 0.1725 | 0.3131 | 0.75 | pass |
| 15Min gap fill | 0.5677 | 0.4278 | 0.6263 | 0.60 | pass |
| 15Min index vol (annual) | 0.1354 | 0.05609 | 0.2241 | 0.92 | pass |
| 15Min inside | 0.1492 | 0.123 | 0.1561 | 0.44 | pass |
| 15Min lower wick | 0.2704 | 0.2641 | 0.2933 | 1.11 | pass |
| 15Min narrow range | 0.2717 | 0.2213 | 0.3978 | 1.84 | pass |
| 15Min outside | 0.08646 | 0.08794 | 0.1196 | 0.78 | **outside** |
| 15Min overnight var share | 0.2461 | 0.217 | 0.568 | 0.49 | pass |
| 15Min range % | 0.2754 | 0.1325 | 0.4823 | 1.06 | pass |
| 15Min range / ATR | 0.7864 | 0.7218 | 0.8039 | 1.01 | pass |
| 15Min upper wick | 0.267 | 0.2653 | 0.292 | 1.39 | pass |
| 15Min vol (annual) | 0.1744 | 0.0839 | 0.3102 | 1.28 | pass |
| 15Min volume first 30 min | 0.1665 | 0.1473 | 0.1959 | 1.00 | pass |
| 15Min volume last 30 min | 0.164 | 0.1519 | 0.1943 | 0.66 | pass |
| 15Min volume midday | 0.1729 | 0.1636 | 0.1822 | 0.79 | pass |
| 15Min volume open30/midday | 3.289 | 2.86 | 4.135 | 1.12 | pass |
| 15Min volume persistence | 0.6543 | 0.5397 | 0.7792 | 1.07 | pass |
| 15Min volume spread | 0.4083 | 0.3338 | 0.4551 | 0.27 | pass |
| 15Min volume ~ range | 0.5384 | 0.337 | 0.6468 | 1.49 | pass |
| 15Min volume ~ return | 0.3117 | 0.2587 | 0.4662 | 1.36 | pass |
| 15Min wide range | 0.1131 | 0.0998 | 0.1542 | 1.67 | pass |
| 15Min zero-return | 0.01581 | 0.001976 | 0.01336 | 0.32 | **outside** |
| 15Min zero-return share | 0.0155 | 0.002 | 0.014 | 0.32 | **outside** |
| 5Min abs(r) last30/midday | 1.241 | 1.108 | 1.556 | 0.61 | pass |
| 5Min abs(r) open30/midday | 2.64 | 2.167 | 2.869 | 0.70 | pass |
| 5Min ac abs(r) lag1 (bar) | 0.2229 | 0.1043 | 0.2242 | 0.89 | pass |
| 5Min ac abs(r) lag1 (bar, deseasonalised) | 0.1298 | 0.02833 | 0.1539 | 1.14 | pass |
| 5Min ac r lag1 (bar) | -0.02425 | -0.0307 | 0.03182 | 0.84 | pass |
| 5Min body / range | 0.4806 | 0.4351 | 0.4757 | 1.35 | **outside** |
| 5Min close near an end | 0.4709 | 0.4571 | 0.5138 | 1.45 | pass |
| 5Min close position | 0.5079 | 0.4928 | 0.5085 | 0.60 | pass |
| 5Min gap (ATR) | 0.2184 | 0.2128 | 0.3628 | 0.82 | pass |
| 5Min gap fill | 0.5677 | 0.4211 | 0.6163 | 0.58 | pass |
| 5Min index vol (annual) | 0.1333 | 0.06336 | 0.2301 | 0.92 | pass |
| 5Min inside | 0.159 | 0.1213 | 0.1443 | 0.27 | **outside** |
| 5Min lower wick | 0.2598 | 0.2601 | 0.283 | 0.93 | **outside** |
| 5Min narrow range | 0.2235 | 0.183 | 0.2662 | 1.11 | pass |
| 5Min outside | 0.08457 | 0.0726 | 0.09622 | 0.61 | pass |
| 5Min overnight var share | 0.2461 | 0.2316 | 0.6031 | 0.60 | pass |
| 5Min range % | 0.1521 | 0.07432 | 0.2959 | 1.27 | pass |
| 5Min range / ATR | 0.8354 | 0.7955 | 0.8355 | 0.61 | pass |
| 5Min upper wick | 0.2622 | 0.2608 | 0.2824 | 1.12 | pass |
| 5Min vol (annual) | 0.192 | 0.09194 | 0.3801 | 1.59 | pass |
| 5Min volume first 30 min | 0.1665 | 0.148 | 0.1929 | 0.81 | pass |
| 5Min volume last 30 min | 0.164 | 0.1493 | 0.1901 | 0.69 | pass |
| 5Min volume midday | 0.2012 | 0.1915 | 0.2103 | 0.92 | pass |
| 5Min volume open30/midday | 3.289 | 2.814 | 4.013 | 0.97 | pass |
| 5Min volume persistence | 0.5959 | 0.4921 | 0.7361 | 1.59 | pass |
| 5Min volume spread | 0.4701 | 0.3784 | 0.5085 | 1.04 | pass |
| 5Min volume ~ range | 0.5225 | 0.3301 | 0.5629 | 1.25 | pass |
| 5Min volume ~ return | 0.2951 | 0.2512 | 0.4364 | 1.31 | pass |
| 5Min wide range | 0.109 | 0.09702 | 0.1176 | 0.83 | pass |
| 5Min zero-return | 0.02345 | 0.004681 | 0.02022 | 0.25 | **outside** |
| 5Min zero-return share | 0.02386 | 0.00487 | 0.0203 | 0.24 | **outside** |
| 1Min abs(r) last30/midday | 1.22 | 1.08 | 1.617 | 1.41 | pass |
| 1Min abs(r) open30/midday | 2.868 | 1.831 | 2.992 | 0.85 | pass |
| 1Min ac abs(r) lag1 (bar) | 0.2582 | 0.1603 | 0.3165 | 1.01 | pass |
| 1Min ac abs(r) lag1 (bar, deseasonalised) | 0.1407 | 0.138 | 0.2571 | 0.92 | pass |
| 1Min ac r lag1 (bar) | -0.03109 | -0.09872 | -0.00417 | 0.91 | pass |
| 1Min body / range | 0.5166 | 0.4492 | 0.5765 | 2.17 | pass |
| 1Min close near an end | 0.5418 | 0.4456 | 0.6184 | 1.53 | pass |
| 1Min close position | 0.4996 | 0.4965 | 0.5032 | 0.34 | pass |
| 1Min gap (ATR) | 0.1993 | 0.1855 | 0.328 | 0.67 | pass |
| 1Min gap fill | 0.5051 | 0.4451 | 0.6522 | 0.59 | pass |
| 1Min index vol (annual) | 0.1146 | 0.06052 | 0.2372 | 0.89 | pass |
| 1Min inside | 0.219 | 0.1422 | 0.207 | 0.43 | **outside** |
| 1Min lower wick | 0.2424 | 0.2126 | 0.2746 | 2.02 | pass |
| 1Min narrow range | 0.2247 | 0.1676 | 0.2496 | 1.00 | pass |
| 1Min outside | 0.06374 | 0.0481 | 0.08834 | 0.71 | pass |
| 1Min overnight var share | 0.2506 | 0.2409 | 0.5197 | 0.91 | pass |
| 1Min range % | 0.05721 | 0.03313 | 0.1124 | 1.11 | pass |
| 1Min range / ATR | 0.8672 | 0.8607 | 0.9036 | 1.10 | pass |
| 1Min upper wick | 0.239 | 0.2113 | 0.2764 | 2.00 | pass |
| 1Min vol (annual) | 0.1782 | 0.1157 | 0.3952 | 1.45 | pass |
| 1Min volume first 30 min | 0.1644 | 0.1427 | 0.191 | 0.88 | pass |
| 1Min volume last 30 min | 0.163 | 0.1435 | 0.181 | 0.74 | pass |
| 1Min volume midday | 0.1957 | 0.1864 | 0.2146 | 1.05 | pass |
| 1Min volume open30/midday | 3.289 | 2.602 | 3.916 | 1.01 | pass |
| 1Min volume persistence | 0.3836 | 0.3724 | 0.622 | 1.13 | pass |
| 1Min volume spread | 0.6256 | 0.5189 | 0.6763 | 0.94 | pass |
| 1Min volume ~ range | 0.5255 | 0.4235 | 0.5988 | 1.22 | pass |
| 1Min volume ~ return | 0.2832 | 0.1785 | 0.3277 | 1.27 | pass |
| 1Min wide range | 0.1175 | 0.1127 | 0.1501 | 1.26 | pass |
| 1Min zero-return | 0.07725 | 0.01075 | 0.04024 | 0.23 | **outside** |
| 1Min zero-return share | 0.07702 | 0.0108 | 0.04031 | 0.23 | **outside** |

**pass** INDEX growth over 200 seeds x 10 y: mean 8.34% a year (need 7-10 %), 43 losing decades, 56 above 15 % a year, median 7.91%

## 10. Not copied

| series | test | largest abs correlation | chance limit | result |
|---|---|---|---|---|
| INDEX | seed vs real history, any shift | 0.200 | 0.260 | pass |
| INDEX | seed vs seed | 0.085 | 0.190 | pass |

## 11. Strategies behave the same (costs on)

**pass** stocks strategies: 49 of 54 pairs inside (91%, need 90 %)

For information, full generator against all real data: 51 of 54 inside (94%).

20 symbols, 4.84127 years, 100 seeds, real = held-out data without crash stretches and shock gaps.

| strategy | figure | real | seeds 2.5 % | seeds 97.5 % | result |
|---|---|---|---|---|---|
| buy_and_hold | trades | 5 | 5 | 5 | pass |
| buy_and_hold | holding (bars) | 1.22e+03 | 1.22e+03 | 1.22e+03 | pass |
| buy_and_hold | stop exits | 0 | 0 | 0 | pass |
| buy_and_hold | target exits | 0 | 0 | 0 | pass |
| buy_and_hold | cost per trade (bps) | 27.9 | 13.8 | 43.8 | pass |
| rsi2 | trades | 467 | 233 | 509 | pass |
| rsi2 | holding (bars) | 3.86 | 3.39 | 4.14 | pass |
| rsi2 | stop exits | 0.0749 | 0.0623 | 0.13 | pass |
| rsi2 | target exits | 0 | 0 | 0 | pass |
| rsi2 | mfe (R) | 0.256 | 0.251 | 0.321 | pass |
| rsi2 | mae (R) | -0.354 | -0.363 | -0.28 | pass |
| rsi2 | cost per trade (bps) | 22 | 22 | 22.1 | pass |
| ibs_reversion | trades | 889 | 417 | 1.09e+03 | pass |
| ibs_reversion | holding (bars) | 3.17 | 2.96 | 3.43 | pass |
| ibs_reversion | stop exits | 0.0607 | 0.0393 | 0.101 | pass |
| ibs_reversion | target exits | 0 | 0 | 0 | pass |
| ibs_reversion | mfe (R) | 0.234 | 0.199 | 0.248 | pass |
| ibs_reversion | mae (R) | -0.302 | -0.326 | -0.268 | pass |
| ibs_reversion | cost per trade (bps) | 22 | 21.9 | 22 | pass |
| inside_bar | trades | 546 | 85 | 540 | **outside** |
| inside_bar | holding (bars) | 5.73 | 4.9 | 7.46 | pass |
| inside_bar | stop exits | 0.604 | 0.558 | 0.749 | pass |
| inside_bar | target exits | 0.39 | 0.251 | 0.436 | pass |
| inside_bar | mfe (R) | 0.823 | 0.711 | 0.93 | pass |
| inside_bar | mae (R) | -0.594 | -0.653 | -0.582 | pass |
| inside_bar | cost per trade (bps) | 20.1 | 19.8 | 20.5 | pass |
| bollinger_fade | trades | 364 | 171 | 421 | pass |
| bollinger_fade | holding (bars) | 7.89 | 7.7 | 9.45 | pass |
| bollinger_fade | stop exits | 0.286 | 0.229 | 0.4 | pass |
| bollinger_fade | target exits | 0 | 0 | 0 | pass |
| bollinger_fade | mfe (R) | 0.528 | 0.43 | 0.588 | pass |
| bollinger_fade | mae (R) | -0.458 | -0.555 | -0.445 | pass |
| bollinger_fade | cost per trade (bps) | 22 | 21.8 | 22.1 | pass |
| donchian_breakout | trades | 223 | 82.3 | 224 | pass |
| donchian_breakout | holding (bars) | 20.9 | 16.8 | 27.9 | pass |
| donchian_breakout | stop exits | 0.247 | 0.212 | 0.429 | pass |
| donchian_breakout | target exits | 0 | 0 | 0 | pass |
| donchian_breakout | mfe (R) | 1.32 | 0.949 | 2.23 | pass |
| donchian_breakout | mae (R) | -0.518 | -0.627 | -0.466 | pass |
| donchian_breakout | cost per trade (bps) | 22 | 21.7 | 22.3 | pass |
| ma_cross | trades | 33 | 24.3 | 111 | pass |
| ma_cross | holding (bars) | 22.4 | 25.5 | 81.9 | **outside** |
| ma_cross | stop exits | 0.727 | 0.393 | 0.729 | pass |
| ma_cross | target exits | 0 | 0 | 0 | pass |
| ma_cross | mfe (R) | 1.08 | 1.33 | 8.42 | **outside** |
| ma_cross | mae (R) | -0.714 | -0.724 | -0.514 | pass |
| ma_cross | cost per trade (bps) | 21.5 | 21.6 | 23.7 | **outside** |
| random_entry | trades | 298 | 74.4 | 293 | **outside** |
| random_entry | holding (bars) | 13.8 | 12.9 | 15.8 | pass |
| random_entry | stop exits | 0.507 | 0.391 | 0.614 | pass |
| random_entry | target exits | 0 | 0 | 0 | pass |
| random_entry | mfe (R) | 1.19 | 0.914 | 1.59 | pass |
| random_entry | mae (R) | -0.618 | -0.665 | -0.527 | pass |
| random_entry | cost per trade (bps) | 22 | 21.7 | 22.2 | pass |

Profit alarms (real result outside the whole seed range): none
Skipped strategies: none

## 12. Pure chance

**pass** stocks random entry minus exposure x market growth: mean -7.44 % (2 standard errors 4.58 %, must not be above); real -13.12 %

