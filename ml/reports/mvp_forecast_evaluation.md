# MVP baseline forecast evaluation

The dataset contains 3,600 original simulated sales observations across 40
store-product series, two stores, and 20 products. Each series covers 90 days
from January 1 through March 31, 2026. The generator uses seed 42 and deliberately
introduces weekly seasonality.

Three expanding training windows use 48, 62, and 76 observations per series.
Their forecast origins are February 17, March 3, and March 17. Each is followed
by a non-overlapping 14-day evaluation window. This yields 1,680 predictions per
model. Errors at each horizon use all steps through that horizon. Bias is mean
prediction minus actual. WAPE is undefined when total actual sales is zero.

| Model | MAE | RMSE | WAPE | Bias | WAPE 1d | WAPE 3d | WAPE 7d | WAPE 14d |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Naive | 5.86 | 8.23 | 25.01% | −4.04 | 19.21% | 21.65% | 25.07% | 25.01% |
| Moving Average (7) | 4.42 | 6.06 | 18.87% | +0.21 | 19.78% | 14.30% | 18.56% | 18.87% |
| Seasonal Naive (7) | 3.69 | 5.22 | 15.75% | +0.21 | 17.24% | 15.25% | 15.64% | 15.75% |

Seasonal Naive (7) is the MVP default. It has the lowest overall MAE, RMSE and
WAPE. Moving Average has the lowest three-day WAPE. The same folds were used for
model selection, with no independent test set. These point forecasts predict
recorded sales, which can be censored by stockouts or incomplete capture.
Real-world forecasting accuracy and waste reduction have yet to be measured.

From the repository root, choose a fresh ignored data root. Existing immutable
versions retain their original recipes and lock digests.

```powershell
uv sync --project ml --locked --extra dataset
uv run --project ml --locked --extra dataset python ml/scripts/generate_synthetic_sales.py --data-root .uv-cache/mvp-evaluation
uv run --project ml --locked --extra dataset python ml/scripts/evaluate_mvp_forecasts.py --data-root .uv-cache/mvp-evaluation
```
