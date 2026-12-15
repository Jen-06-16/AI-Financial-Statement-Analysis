"""Rebuild the published notebook's 2017-start, cleaned SVR predictions."""
from pathlib import Path
import json
import os
import tempfile

YEARS = tuple(range(2020, 2026))
FEATURES = (
    "roa_current", "roa_previous", "roa_change", "net_margin", "gross_margin",
    "leverage", "current_ratio", "log_assets", "asset_turnover", "receivables_ratio",
    "inventory_ratio", "revenue_growth", "cfo_assets", "cfo_sales",
)
INPUT_DATES = ("income_available", "bs_available", "prev_available",
               "prev_bs_available", "prev2_available", "cf_available")


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".build-", delete=False) as file:
        tmp = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            file.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def build_predictions(csv_path, output):
    import numpy as np
    import pandas as pd
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVR

    keys = ["ts_code", "base_year", "target_year", "prediction_date", "label_available"]
    columns = keys + list(FEATURES) + list(INPUT_DATES) + [
        "n_income_attr_p", "prev_bs_total_assets", "next_n_income_attr_p", "bs_total_assets",
        "target_roa", "sample_scope", "included",
    ]
    panel = pd.read_csv(csv_path, usecols=columns, dtype={"ts_code": str})
    dates = ["prediction_date", "label_available", *INPUT_DATES]
    panel[dates] = panel[dates].apply(pd.to_datetime)
    expected_cutoffs = pd.to_datetime(panel.target_year.astype(str) + "-04-30")
    valid_inputs = panel[list(INPUT_DATES)].isna() | panel[list(INPUT_DATES)].le(
        panel.prediction_date, axis=0)
    if not (panel.sample_scope.eq("market").all() and panel.included.eq(True).all()
            and panel.prediction_date.eq(expected_cutoffs).all()
            and panel.target_year.eq(panel.base_year + 1).all()
            and not panel.duplicated(["ts_code", "target_year"]).any()
            and valid_inputs.all().all()
            and panel[["income_available", "bs_available", "prev_bs_available"]].notna().all().all()
            and panel.bs_total_assets.gt(0).all()
            and panel.prev_bs_total_assets.gt(0).all()
            and np.allclose(panel.target_roa, panel.next_n_income_attr_p / panel.bs_total_assets)
            and np.allclose(panel.roa_current, panel.n_income_attr_p / panel.prev_bs_total_assets)):
        raise ValueError("CSV 未通过 Notebook 样本口径或时点核验。")
    extreme = panel.ts_code.eq("000820.SZ") & panel.target_year.eq(2021)
    if extreme.sum() != 1 or not np.isclose(
            panel.loc[extreme, "bs_total_assets"].item(), 13_420_893.22, rtol=0, atol=.01):
        raise ValueError("CSV 缺少 Notebook 已核对的神雾节能观测。")
    panel.loc[extreme, "next_n_income_attr_p"] = 1_990_216_791.53
    panel.loc[extreme, "label_available"] = pd.Timestamp("2022-04-30")
    panel["target_roa"] = panel.next_n_income_attr_p / panel.bs_total_assets
    if not panel.label_available.gt(panel.prediction_date).all():
        raise ValueError("CSV 存在预测时已经知道结果的观测。")

    records, rounds = {}, {}
    for year in YEARS:
        cutoff = pd.Timestamp(year, 4, 30)
        train = panel.loc[~extreme & panel.base_year.between(2017, year - 2)
                          & panel.label_available.le(cutoff)]
        test = panel.loc[panel.target_year.eq(year)]
        if train.empty or test.empty:
            raise ValueError(f"{year} 没有足够的历史训练或测试记录。")
        model = make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                              StandardScaler(),
                              SVR(kernel="rbf", C=1., epsilon=.03, gamma="scale", cache_size=256))
        model.fit(train[list(FEATURES)], train.target_roa)
        forecast = model.predict(test[list(FEATURES)])
        test_no_extreme = ~extreme.loc[test.index].to_numpy()
        mae = float(np.abs(forecast[test_no_extreme] -
                          test.target_roa.to_numpy()[test_no_extreme]).mean() * 100)
        rounds[str(year)] = {
            "train_n": len(train), "test_n": int(test_no_extreme.sum()),
            "last_label_date": train.label_available.max().date().isoformat(),
            "mae_pp": mae,
        }
        for row, predicted in zip(test.itertuples(index=False), forecast):
            records[f"{row.ts_code}/{year}"] = {
                "prediction": float(predicted), "baseline": float(row.roa_current),
                "income_date": row.income_available.date().isoformat(),
                "excluded_from_scoring": row.ts_code == "000820.SZ" and year == 2021,
            }
        print(f"{year} 预测 {len(test):,} 条，复算干净样本 MAE {mae:.6f} pp", flush=True)
    write_json(output, {"schema": 1, "rounds": rounds, "records": records})
