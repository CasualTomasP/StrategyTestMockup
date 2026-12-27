# Realism bands: real data vs synthetic seeds

Note 2026-12-26: this describes the fit before generator v3 (plan 3). Current fit: `scripts/others/fit_realism.py`, `scripts/others/fit_fx.py`; current checks: `realism_check_stocks.md`, `realism_check_forex.md`.

One stocks preset, `realistic` (`us_stocks` was merged into it 2026-12-21: same model, one refit, shocks on). Real sets:
- **Broad (cross-section fit)**: SPY + 161 US stocks picked by 2016 sector and size (`calib` entries of `src/stm/defaults/datasets.yaml`), stored in `market_data/`, daily 2016-12 .. 2026-12, split-adjusted. Hygiene: acquired names minus their last 60 bars, bars cut where one day moves > 4.5x (reused ticker), >= 250 bars; TEVA, RAD, HON dropped.
- **20 large caps** (`db/markets/real-us-stocks-1Day-...`, INDEX = SPY + 20 survivor mega-caps, CAGR 21.6 %): 10Y, 5Y (from 2021-12-13), 1Y (from 2025-12-18) windows, all to 2026-12-18. Fit of price level, volume level, earnings, own clustering.
- **Intraday**: `real-us-stocks-15Min-20261119-20261218-...` (1 month), `real-us-stocks-1Min-20261214-20261218-...` (1 week), 20 stocks + SPY; the intraday curves are fitted on the stored 1Min bars (2023-26, 14,330 stock-sessions).

Seeds: 30 (1..30), same stocks / years / timeframe / sessions as the real market. Band = seed 10-90 %; in band = the real value lies inside it. Reproduce (`$env:STM_HOME='...\dist\stm'`, from the project folder):
`.venv\Scripts\python scripts\others\realism_bands.py <market dir> realistic --seeds 30` (daily and intraday folders; the timeframe comes from the folder's meta.json), `... --broad dist\stm\db\market_data realistic`.

## Fitted values (frozen in `src/stm/defaults/presets/realistic.yaml`, report `src/stm/calibration/realistic.json`)
Refit: `stm data calibrate real-us-stocks --out src/stm/defaults/presets/realistic.yaml` (a refit of the shipped preset reproduces it: the fit is anchored on the preset's own median stock correlation and volatility).
| knob | value | how fitted |
|---|---|---|
| `price_range` | 25-95 % of the 20 stocks' last closes (229-1050; was first closes of 2016: 11-131) | tick rounding turned 10-14 % of 1Min bars into zero returns at 43 USD |
| `volume_range` | 10-90 % of the median daily volume of the last year | split-adjusted old volumes are inflated |
| `earnings_sd` | mean square of the top 1/63 residual overnight gaps (stock gap minus beta x SPY gap) | the old median estimator gave 0.67 sigma and was hand-lowered to 0.015; market-wide gap days (2020) are not earnings |
| `own_garch_alpha` | stock |r| autocorrelation, 10 y target = least-squares k x seeds over the 10 / 5 / 1 y windows of the real stocks | the index keeps 0.13 / 0.85; the clustering of the real decade sits in a few weeks of 2020 |
| `own_gap_share` | median stock overnight variance share 0.40 (secant) | the market part keeps `gap_share` 0.427 (index) |
| `market_corr`, `vol_mult_range`, `index_vol_mult` | moment matching rescaled them to the broad set (vol_mult_range 1.173-3.479 in the `realistic.json` log); the shipped values are hand-set afterwards by the band fit: vol_mult_range 1.2-2.2, market_corr (0.32, 0.68) (was 0.318-0.653: the 10Y / 5Y `xs corr60 median` rows), index_vol_mult 1.02 (1M index vol) | broad-set fit (mega caps correlate 0.65, the broad set 0.46) is carried |
| `intraday_sv` | (240 min, 1.1): the grid of `scripts/others/fit_intraday_sv.py` against bar |r| lag 1 (raw and deseasonalised) of the 15Min and 1Min markets | log-variance AR(1) per bar, mean one per day, own RNG stream, off = bit-identical |
| `VOL_KNOTS` (candles.py) | `scripts/others/fit_intraday_curves.py --refine`: squared mean |log(C/O)| per minute / the day's sd in log-spaced bins, then rescaled until the seeds' open30 / last30 to midday ratios of |r| match the real 15Min and 1Min markets | replaces the 3-term literature form (open30 / midday 1.5-1.8 instead of 2.6-3.1) |
| `VOLUME_CURVE` (candles.py), `VOLUME_OPEN_SD` | same script, 3-term form (relative rms 0.081); the opening term is raised (1.469 -> 1.72) toward the real 2025-26 1Min open30 / midday of 3.31, and the opening surge swings by day (log sd 0.5, one draw per day shared by all symbols, own RNG stream, US stock presets with `intraday_sv` only, volume only) | the real 1M (3.15) and the real week (3.85, quad witching) are two samples of the same swing: one fixed curve cannot hold both |
Unchanged from the earlier fit: `index_drift` (-0.04, 0.16) is carried (the closed form, real INDEX drift +- 2 se = (0.026, 0.24), made 26 of 30 seed decades up); `dof`, index GARCH 0.13 / 0.85, `drift_mult_range`, `reversal`, `range_noise`, regime lengths and transitions, `corr_stress`, FX knobs.
Intraday statistics (new, `bands.intraday_stats`): bar return = close to close inside the session (first bar of a day has none); open30 = bars starting in the first 30 min, last30 = from minute 360, midday = minutes 150-270; deseasonalised = |r| / its mean per bar of the day; zero-return share = close equal to the previous close.
Overnight check (63 sessions, 8 seeds, 20 stocks): 1Min share 0.37 vs 1Day 0.41: the 0.58 of the 5-session 1Min row was noise (4 gaps), no bug in the intraday gap path.

## Results, preset `realistic`, 30 seeds

### 10Y 1Day, 20 stocks (real window 2016-12-09 .. 2026-12-18)
in band: 41 of 48

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| idx drift (CAGR) | 0.124 | -0.035 | 0.042 | 0.218 | yes |
| idx vol | 0.180 | 0.118 | 0.153 | 0.290 | yes |
| idx kurtosis | 15.432 | 8.691 | 18.465 | 63.128 | yes |
| idx skew | -0.568 | -3.232 | -0.818 | -0.015 | yes |
| idx ac r lag1 | -0.115 | -0.028 | 0.016 | 0.063 | **no** |
| idx ac r lag2 | 0.079 | -0.030 | 0.004 | 0.049 | **no** |
| idx ac r lag5 | 0.040 | -0.048 | -0.014 | 0.043 | yes |
| idx ac abs(r) lag1 | 0.342 | 0.191 | 0.278 | 0.439 | yes |
| idx ac abs(r) lag5 | 0.337 | 0.158 | 0.250 | 0.358 | yes |
| idx ac abs(r) lag20 | 0.188 | 0.084 | 0.149 | 0.254 | yes |
| idx ac abs(r) lag60 | 0.011 | -0.010 | 0.034 | 0.150 | yes |
| idx leverage corr(r_t, r2_t+1) | -0.055 | -0.121 | -0.019 | 0.033 | yes |
| idx range autocorr lag1 | 0.691 | 0.510 | 0.608 | 0.743 | yes |
| idx corr(range_t, abs(r_t+1)) | 0.513 | 0.293 | 0.351 | 0.521 | yes |
| idx overnight var share | 0.425 | 0.357 | 0.405 | 0.466 | yes |
| idx share bull | 0.780 | 0.396 | 0.603 | 0.881 | yes |
| idx share range | 0.137 | 0.083 | 0.225 | 0.414 | yes |
| idx share bear | 0.069 | 0.000 | 0.146 | 0.282 | yes |
| idx share crash | 0.013 | 0.000 | 0.008 | 0.020 | yes |
| idx len bull (days) | 280.857 | 166.400 | 268.000 | 802.100 | yes |
| idx len bear (days) | 87.500 | 0.000 | 117.967 | 268.450 | yes |
| idx bear+crash episodes per 10 y | 4.002 | 0.901 | 3.002 | 5.004 | yes |
| idx max drawdown | -0.342 | -0.766 | -0.463 | -0.239 | yes |
| idx worst 20d return | -0.312 | -0.420 | -0.273 | -0.116 | yes |
| idx days peak to trough | 23.000 | 68.500 | 433.000 | 1319.500 | **no** |
| idx days trough to recovery | 103.000 | 88.700 | 385.500 | 993.200 | yes |
| stk drift (CAGR) | 0.216 | -0.166 | -0.003 | 0.102 | **no** |
| stk vol | 0.319 | 0.263 | 0.335 | 0.488 | yes |
| stk kurtosis | 14.443 | 11.834 | 18.577 | 33.495 | yes |
| stk skew | -0.242 | -1.067 | -0.338 | -0.171 | yes |
| stk ac r lag1 | -0.056 | -0.026 | -0.006 | 0.012 | **no** |
| stk ac r lag2 | 0.023 | -0.011 | 0.000 | 0.009 | **no** |
| stk ac r lag5 | 0.005 | -0.024 | -0.003 | 0.028 | yes |
| stk ac abs(r) lag1 | 0.216 | 0.101 | 0.168 | 0.309 | yes |
| stk ac abs(r) lag5 | 0.171 | 0.083 | 0.140 | 0.231 | yes |
| stk ac abs(r) lag20 | 0.099 | 0.043 | 0.071 | 0.151 | yes |
| stk ac abs(r) lag60 | 0.034 | 0.010 | 0.031 | 0.084 | yes |
| stk leverage corr(r_t, r2_t+1) | -0.045 | -0.062 | -0.019 | -0.001 | yes |
| stk range autocorr lag1 | 0.528 | 0.367 | 0.486 | 0.595 | yes |
| stk corr(range_t, abs(r_t+1)) | 0.317 | 0.193 | 0.274 | 0.409 | yes |
| stk overnight var share | 0.401 | 0.357 | 0.430 | 0.569 | yes |
| stk weekly ac lag1 | -0.039 | -0.034 | 0.006 | 0.088 | **no** |
| xs corr60 median | 0.269 | 0.129 | 0.182 | 0.275 | yes |
| xs corr60 down mean | 0.567 | 0.292 | 0.442 | 0.656 | yes |
| xs corr60 down/all | 2.106 | 1.581 | 2.308 | 4.087 | yes |
| anchor bear episodes per 10 y | 2.800 | 0.901 | 3.002 | 5.004 | yes |
| anchor bear length (days) | 200.000 | 0.000 | 117.967 | 268.450 | yes |
| anchor bull length (days) | 680.000 | 166.400 | 268.000 | 802.100 | yes |

### 5Y 1Day
in band: 45 of 48

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| idx drift (CAGR) | 0.093 | -0.069 | 0.117 | 0.301 | yes |
| idx vol | 0.176 | 0.100 | 0.143 | 0.310 | yes |
| idx kurtosis | 10.459 | 7.344 | 11.933 | 26.724 | yes |
| idx skew | 0.142 | -1.892 | -0.657 | 0.034 | **no** |
| idx ac r lag1 | -0.028 | -0.068 | 0.005 | 0.056 | yes |
| idx ac r lag2 | -0.018 | -0.078 | 0.007 | 0.043 | yes |
| idx ac r lag5 | -0.002 | -0.074 | -0.009 | 0.033 | yes |
| idx ac abs(r) lag1 | 0.166 | 0.133 | 0.245 | 0.373 | yes |
| idx ac abs(r) lag5 | 0.195 | 0.096 | 0.203 | 0.357 | yes |
| idx ac abs(r) lag20 | 0.100 | 0.047 | 0.126 | 0.248 | yes |
| idx ac abs(r) lag60 | 0.025 | 0.000 | 0.044 | 0.150 | yes |
| idx leverage corr(r_t, r2_t+1) | -0.057 | -0.105 | -0.010 | 0.065 | yes |
| idx range autocorr lag1 | 0.587 | 0.437 | 0.586 | 0.744 | yes |
| idx corr(range_t, abs(r_t+1)) | 0.388 | 0.199 | 0.327 | 0.468 | yes |
| idx overnight var share | 0.365 | 0.364 | 0.428 | 0.488 | yes |
| idx share bull | 0.663 | 0.368 | 0.658 | 0.967 | yes |
| idx share range | 0.240 | 0.033 | 0.245 | 0.445 | yes |
| idx share bear | 0.088 | 0.000 | 0.065 | 0.287 | yes |
| idx share crash | 0.008 | 0.000 | 0.000 | 0.038 | yes |
| idx len bull (days) | 418.000 | 141.150 | 336.667 | 1022.600 | yes |
| idx len bear (days) | 111.000 | 0.000 | 69.000 | 178.717 | yes |
| idx bear+crash episodes per 10 y | 4.003 | 0.000 | 2.003 | 4.207 | yes |
| idx max drawdown | -0.254 | -0.553 | -0.239 | -0.072 | yes |
| idx worst 20d return | -0.124 | -0.360 | -0.136 | -0.069 | yes |
| idx days peak to trough | 195.000 | 17.900 | 160.500 | 590.800 | yes |
| idx days trough to recovery | 318.000 | 10.300 | 74.000 | 365.600 | yes |
| stk drift (CAGR) | 0.153 | -0.142 | 0.016 | 0.212 | yes |
| stk vol | 0.329 | 0.262 | 0.317 | 0.532 | yes |
| stk kurtosis | 11.611 | 10.428 | 18.272 | 38.902 | yes |
| stk skew | -0.191 | -0.808 | -0.385 | -0.033 | yes |
| stk ac r lag1 | 0.006 | -0.031 | -0.016 | 0.009 | yes |
| stk ac r lag2 | -0.010 | -0.027 | -0.004 | 0.017 | yes |
| stk ac r lag5 | -0.011 | -0.019 | -0.001 | 0.010 | yes |
| stk ac abs(r) lag1 | 0.103 | 0.084 | 0.133 | 0.242 | yes |
| stk ac abs(r) lag5 | 0.077 | 0.064 | 0.115 | 0.198 | yes |
| stk ac abs(r) lag20 | 0.058 | 0.032 | 0.069 | 0.129 | yes |
| stk ac abs(r) lag60 | 0.039 | 0.005 | 0.025 | 0.070 | yes |
| stk leverage corr(r_t, r2_t+1) | -0.029 | -0.036 | -0.009 | 0.007 | yes |
| stk range autocorr lag1 | 0.384 | 0.285 | 0.414 | 0.526 | yes |
| stk corr(range_t, abs(r_t+1)) | 0.195 | 0.151 | 0.209 | 0.344 | yes |
| stk overnight var share | 0.396 | 0.371 | 0.434 | 0.602 | yes |
| stk weekly ac lag1 | -0.051 | -0.037 | -0.003 | 0.056 | **no** |
| xs corr60 median | 0.240 | 0.128 | 0.171 | 0.253 | yes |
| xs corr60 down mean | 0.466 | 0.238 | 0.408 | 0.694 | yes |
| xs corr60 down/all | 1.940 | 1.110 | 2.112 | 4.179 | yes |
| anchor bear episodes per 10 y | 2.800 | 0.000 | 2.003 | 4.207 | yes |
| anchor bear length (days) | 200.000 | 0.000 | 69.000 | 178.717 | **no** |
| anchor bull length (days) | 680.000 | 141.150 | 336.667 | 1022.600 | yes |

### 1Y 1Day
in band: 36 of 48

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| idx drift (CAGR) | 0.076 | -0.045 | 0.162 | 0.293 | yes |
| idx vol | 0.158 | 0.076 | 0.122 | 0.233 | yes |
| idx kurtosis | 6.905 | 4.055 | 7.650 | 25.290 | yes |
| idx skew | -0.163 | -2.841 | -0.470 | 0.301 | yes |
| idx ac r lag1 | -0.044 | -0.096 | -0.001 | 0.076 | yes |
| idx ac r lag2 | -0.103 | -0.095 | -0.028 | 0.092 | **no** |
| idx ac r lag5 | -0.038 | -0.098 | 0.009 | 0.078 | yes |
| idx ac abs(r) lag1 | 0.110 | 0.053 | 0.161 | 0.341 | yes |
| idx ac abs(r) lag5 | 0.084 | 0.012 | 0.099 | 0.254 | yes |
| idx ac abs(r) lag20 | -0.003 | -0.058 | 0.029 | 0.136 | yes |
| idx ac abs(r) lag60 | -0.058 | -0.052 | -0.020 | 0.067 | **no** |
| idx leverage corr(r_t, r2_t+1) | -0.137 | -0.134 | -0.004 | 0.104 | **no** |
| idx range autocorr lag1 | 0.396 | 0.248 | 0.430 | 0.641 | yes |
| idx corr(range_t, abs(r_t+1)) | 0.395 | 0.076 | 0.219 | 0.392 | **no** |
| idx overnight var share | 0.422 | 0.256 | 0.390 | 0.504 | yes |
| idx share bull | 0.520 | 0.000 | 0.448 | 0.805 | yes |
| idx share range | 0.480 | 0.195 | 0.534 | 1.000 | yes |
| idx share bear | 0.000 | 0.000 | 0.000 | 0.136 | yes |
| idx share crash | 0.000 | 0.000 | 0.000 | 0.000 | yes |
| idx len bull (days) | 131.000 | 0.000 | 66.167 | 202.000 | yes |
| idx len bear (days) | 0.000 | 0.000 | 0.000 | 34.100 | yes |
| idx bear+crash episodes per 10 y | 0.000 | 0.000 | 0.000 | 10.080 | yes |
| idx max drawdown | -0.116 | -0.218 | -0.106 | -0.041 | yes |
| idx worst 20d return | -0.092 | -0.176 | -0.077 | -0.034 | yes |
| idx days peak to trough | 49.000 | 6.000 | 33.000 | 118.000 | yes |
| idx days trough to recovery | 3.000 | 7.000 | 34.500 | 156.700 | **no** |
| stk drift (CAGR) | 0.050 | -0.099 | 0.069 | 0.317 | yes |
| stk vol | 0.332 | 0.245 | 0.302 | 0.423 | yes |
| stk kurtosis | 6.940 | 6.612 | 12.637 | 30.285 | yes |
| stk skew | 0.094 | -1.003 | -0.268 | 0.326 | yes |
| stk ac r lag1 | 0.010 | -0.057 | -0.020 | 0.019 | yes |
| stk ac r lag2 | -0.027 | -0.034 | -0.011 | 0.022 | yes |
| stk ac r lag5 | -0.028 | -0.030 | 0.002 | 0.038 | yes |
| stk ac abs(r) lag1 | 0.048 | 0.043 | 0.079 | 0.161 | yes |
| stk ac abs(r) lag5 | 0.008 | 0.017 | 0.055 | 0.095 | **no** |
| stk ac abs(r) lag20 | -0.003 | 0.004 | 0.017 | 0.041 | **no** |
| stk ac abs(r) lag60 | -0.010 | -0.023 | -0.004 | 0.016 | yes |
| stk leverage corr(r_t, r2_t+1) | -0.020 | -0.053 | -0.012 | 0.026 | yes |
| stk range autocorr lag1 | 0.227 | 0.169 | 0.253 | 0.383 | yes |
| stk corr(range_t, abs(r_t+1)) | 0.109 | 0.079 | 0.126 | 0.257 | yes |
| stk overnight var share | 0.411 | 0.375 | 0.439 | 0.589 | yes |
| stk weekly ac lag1 | -0.051 | -0.074 | -0.028 | 0.075 | yes |
| xs corr60 median | 0.101 | 0.123 | 0.175 | 0.295 | **no** |
| xs corr60 down mean | nan | 0.192 | 0.279 | 0.465 | **no** |
| xs corr60 down/all | nan | 0.979 | 1.134 | 1.448 | **no** |
| anchor bear episodes per 10 y | 2.800 | 0.000 | 0.000 | 10.080 | yes |
| anchor bear length (days) | 200.000 | 0.000 | 0.000 | 34.100 | **no** |
| anchor bull length (days) | 680.000 | 0.000 | 66.167 | 202.000 | **no** |

### Broad set, 10Y
in band: 56 of 64

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| idx drift (CAGR) | 0.124 | -0.063 | 0.055 | 0.188 | yes |
| idx vol | 0.180 | 0.116 | 0.154 | 0.297 | yes |
| idx kurtosis | 15.539 | 7.409 | 15.213 | 45.716 | yes |
| idx skew | -0.580 | -2.268 | -0.593 | 0.036 | yes |
| idx ac r lag1 | -0.117 | -0.036 | 0.008 | 0.050 | **no** |
| idx ac r lag2 | 0.081 | -0.046 | 0.008 | 0.042 | **no** |
| idx ac r lag5 | 0.043 | -0.056 | 0.006 | 0.050 | yes |
| idx ac abs(r) lag1 | 0.342 | 0.198 | 0.265 | 0.415 | yes |
| idx ac abs(r) lag5 | 0.336 | 0.147 | 0.245 | 0.357 | yes |
| idx ac abs(r) lag20 | 0.188 | 0.092 | 0.153 | 0.291 | yes |
| idx ac abs(r) lag60 | 0.012 | -0.011 | 0.054 | 0.135 | yes |
| idx leverage corr(r_t, r2_t+1) | -0.056 | -0.103 | -0.053 | 0.025 | yes |
| idx range autocorr lag1 | 0.691 | 0.479 | 0.627 | 0.746 | yes |
| idx corr(range_t, abs(r_t+1)) | 0.513 | 0.263 | 0.369 | 0.522 | yes |
| idx overnight var share | 0.426 | 0.363 | 0.402 | 0.450 | yes |
| idx share bull | 0.788 | 0.320 | 0.565 | 0.856 | yes |
| idx share range | 0.130 | 0.088 | 0.253 | 0.463 | yes |
| idx share bear | 0.069 | 0.000 | 0.145 | 0.288 | yes |
| idx share crash | 0.013 | 0.000 | 0.001 | 0.019 | yes |
| idx len bull (days) | 331.000 | 163.467 | 282.483 | 1021.800 | yes |
| idx len bear (days) | 87.500 | 0.000 | 135.500 | 410.400 | yes |
| idx bear+crash episodes per 10 y | 4.000 | 0.900 | 2.001 | 5.002 | yes |
| idx max drawdown | -0.342 | -0.756 | -0.436 | -0.232 | yes |
| idx worst 20d return | -0.312 | -0.463 | -0.240 | -0.119 | yes |
| idx days peak to trough | 23.000 | 44.700 | 510.500 | 1071.100 | **no** |
| idx days trough to recovery | 103.000 | 94.500 | 380.500 | 998.700 | yes |
| xs drift (CAGR) p10 | -0.245 | -0.312 | -0.171 | -0.046 | yes |
| xs drift (CAGR) p50 | 0.016 | -0.186 | -0.007 | 0.089 | yes |
| xs drift (CAGR) p90 | 0.144 | -0.056 | 0.149 | 0.283 | yes |
| xs vol p10 | 0.257 | 0.222 | 0.265 | 0.375 | yes |
| xs vol p50 | 0.405 | 0.269 | 0.322 | 0.457 | yes |
| xs vol p90 | 0.727 | 0.340 | 0.426 | 0.585 | **no** |
| xs kurtosis p10 | 9.283 | 7.069 | 11.011 | 20.087 | yes |
| xs kurtosis p50 | 17.262 | 10.580 | 14.521 | 33.148 | yes |
| xs kurtosis p90 | 47.817 | 18.055 | 26.149 | 55.412 | yes |
| xs ac r lag1 p10 | -0.078 | -0.067 | -0.050 | -0.024 | **no** |
| xs ac r lag1 p50 | -0.023 | -0.029 | -0.017 | 0.012 | yes |
| xs ac r lag1 p90 | 0.030 | 0.004 | 0.020 | 0.045 | yes |
| xs ac r lag2 p10 | -0.021 | -0.052 | -0.032 | -0.008 | yes |
| xs ac r lag2 p50 | 0.023 | -0.018 | -0.002 | 0.017 | **no** |
| xs ac r lag2 p90 | 0.072 | 0.015 | 0.030 | 0.047 | **no** |
| xs weekly ac lag1 p10 | -0.060 | -0.099 | -0.064 | -0.000 | yes |
| xs weekly ac lag1 p50 | 0.019 | -0.037 | 0.004 | 0.052 | yes |
| xs weekly ac lag1 p90 | 0.103 | 0.028 | 0.075 | 0.124 | yes |
| xs ac abs(r) lag1 p10 | 0.135 | 0.035 | 0.077 | 0.250 | yes |
| xs ac abs(r) lag1 p50 | 0.220 | 0.092 | 0.153 | 0.296 | yes |
| xs ac abs(r) lag1 p90 | 0.345 | 0.167 | 0.239 | 0.363 | yes |
| xs overnight var share p10 | 0.264 | 0.302 | 0.353 | 0.478 | **no** |
| xs overnight var share p50 | 0.369 | 0.350 | 0.424 | 0.577 | yes |
| xs overnight var share p90 | 0.454 | 0.403 | 0.497 | 0.686 | yes |
| xs share CAGR < 0 | 0.429 | 0.208 | 0.516 | 0.958 | yes |
| xs share CAGR < 2 % | 0.509 | 0.272 | 0.575 | 0.981 | yes |
| xs beta p10 | 0.563 | 0.554 | 0.719 | 0.867 | yes |
| xs corr p10 | 0.301 | 0.258 | 0.377 | 0.563 | yes |
| xs beta p50 | 1.169 | 0.866 | 1.071 | 1.201 | yes |
| xs corr p50 | 0.464 | 0.379 | 0.513 | 0.665 | yes |
| xs beta p90 | 1.593 | 1.272 | 1.457 | 1.617 | yes |
| xs corr p90 | 0.605 | 0.516 | 0.634 | 0.766 | yes |
| xs corr60 median | 0.236 | 0.127 | 0.180 | 0.282 | yes |
| xs corr60 down mean | 0.450 | 0.258 | 0.448 | 0.647 | yes |
| xs corr60 down/all | 1.910 | 1.646 | 2.176 | 3.780 | yes |
| anchor bear episodes per 10 y | 2.800 | 0.900 | 2.001 | 5.002 | yes |
| anchor bear length (days) | 200.000 | 0.000 | 135.500 | 410.400 | yes |
| anchor bull length (days) | 680.000 | 163.467 | 282.483 | 1021.800 | yes |

### 1 month 15Min
in band: 9 of 10

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| stk ac abs(r) lag1 (bar) | 0.193 | 0.116 | 0.166 | 0.229 | yes |
| stk ac abs(r) lag1 (bar, deseasonalised) | 0.128 | 0.098 | 0.118 | 0.172 | yes |
| stk abs(r) open30/midday | 2.567 | 2.351 | 2.737 | 2.996 | yes |
| stk abs(r) last30/midday | 1.402 | 1.327 | 1.481 | 1.641 | yes |
| stk volume open30/midday | 3.151 | 3.034 | 3.406 | 3.719 | yes |
| stk zero-return share | 0.008 | 0.005 | 0.008 | 0.011 | yes |
| stk ac r lag1 (bar) | -0.038 | -0.027 | -0.010 | 0.028 | **no** |
| stk overnight var share | 0.434 | 0.326 | 0.408 | 0.494 | yes |
| stk vol (annual) | 0.250 | 0.130 | 0.195 | 0.310 | yes |
| idx vol (annual) | 0.166 | 0.053 | 0.093 | 0.167 | yes |

### 1 week 1Min
in band: 8 of 10

| statistic | real | seed p10 | p50 | p90 | in band |
|---|---|---|---|---|---|
| stk ac abs(r) lag1 (bar) | 0.259 | 0.170 | 0.229 | 0.253 | **no** |
| stk ac abs(r) lag1 (bar, deseasonalised) | 0.069 | 0.055 | 0.078 | 0.101 | yes |
| stk abs(r) open30/midday | 3.144 | 2.520 | 3.162 | 3.525 | yes |
| stk abs(r) last30/midday | 1.396 | 1.182 | 1.312 | 1.510 | yes |
| stk volume open30/midday | 3.851 | 2.563 | 3.229 | 3.911 | yes |
| stk zero-return share | 0.016 | 0.014 | 0.021 | 0.029 | yes |
| stk ac r lag1 (bar) | -0.033 | -0.092 | -0.038 | -0.019 | yes |
| stk overnight var share | 0.254 | 0.287 | 0.513 | 1.102 | **no** |
| stk vol (annual) | 0.254 | 0.162 | 0.235 | 0.379 | yes |
| idx vol (annual) | 0.131 | 0.063 | 0.100 | 0.197 | yes |

## Not in band
- INDEX raw lag 1 / 2 (-0.115 / 0.079) and `idx days peak to trough`: March 2020 dominates the decade; the checker standardises (known miss, index reversal not built).
- `stk drift`: the 20 survivors (CAGR 21.6 %) sit above the seeds by design; the broad set is the fit.
- `stk ac r lag1 / lag2` (-0.056 / 0.023 vs seeds -0.008 / -0.001): mega-caps revert more than the broad median; `stk weekly ac lag1` on the 10Y / 5Y windows is 0.002-0.01 outside p10 (the p10 of 30 seeds moves by that much between seed samples).
- 1Y: `stk |r| lag 5` (0.008 vs p10 0.017) and lag 20: a calm single year; the stock clustering is mostly the market state (index alpha 0.13) that the own alpha cannot remove; `xs corr60` rows, `skew`, regime anchors are single-path or 1 y cannot measure them.
- Broad: `xs ac r lag 1 p10 / lag 2`, `xs overnight p10` (a per-stock gap share would be needed: the generator has one own share for all).
- 1Min week: raw bar |r| lag 1 0.259 vs p90 0.253 (info only), overnight share (4 gaps, info). Volume open30 / midday is in band for the week (3.85, quad witching) and the month (3.15) through the day-level swing of the opening surge (`VOLUME_OPEN_SD`).

## Strategy battery (`strategy_battery.md`, 30 seeds, real = broad)
`realistic` as it was before this fit: 49 of 56 pairs in band, Spearman 0.38 (FAIL), null FAIL (random_entry +19 % median), diversity spy FAIL (0.144). After (shipped yaml): 47 of 56, Spearman 0.76 (pass; 33 % of seeds >= 0.6, pass), null FAIL (+23.3 %), diversity spy FAIL (0.150), decades 21 up / 4 flat / 5 down. Two failing rules (null, diversity spy); no new failure.
