"""Træning og evaluering af model til at forudsige fejl på ladestandere.

Kør fra projektroden:  python scripts/train_failure_model.py
"""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"
MODEL_DIR = ROOT / "models"
H = pd.Timedelta("24h")
VAL_START = pd.Timestamp("2026-02-02", tz="UTC")   # sidste 10 af de 42 dage
TEST_START = pd.Timestamp("2026-02-12", tz="UTC")  # efter de første 42 dage
# Antagne grænser for fysisk mulige målinger; udenfor regnes som sensorfejl
VOLT_RANGE = (300, 500)
MAX_KW = 400


def load():
    data = pd.read_csv(ROOT / "data" / "ladestander_data.csv")
    faults = pd.read_csv(ROOT / "data" / "ladestander_fejl.csv")
    data["tidspunkt"] = pd.to_datetime(data["tidspunkt"], utc=True)
    for col in ["fejl_start", "fejl_slut"]:
        faults[col] = pd.to_datetime(faults[col], utc=True)
    data = data.drop_duplicates(["stander_id", "tidspunkt"])
    data.loc[~data["spaending_v"].between(*VOLT_RANGE), "spaending_v"] = np.nan
    data.loc[~data["effekt_kw"].between(0, MAX_KW), "effekt_kw"] = np.nan
    return data, faults


def make_features(data, faults):
    """Én række pr. stander pr. time med features fra de foregående 24 timer."""
    grid = pd.date_range(data["tidspunkt"].min(), data["tidspunkt"].max(), freq="15min")
    parts = []
    for station, g in data.groupby("stander_id"):
        # Fast 15-minutters raster, så manglende rækker tæller som udeblevet heartbeat
        g = g.set_index("tidspunkt").reindex(grid)
        f = pd.DataFrame(index=grid)
        for col in ["effekt_kw", "spaending_v", "heartbeat"]:
            roll = g[col].rolling("24h")
            for stat in ["mean", "std", "min", "max"]:
                f[f"{col}_{stat}_24h"] = getattr(roll, stat)()
            f[f"{col}_last"] = g[col]
        f["effekt_kw_change_24h"] = g["effekt_kw"] - g["effekt_kw"].shift(96)
        silent = (g["heartbeat"].fillna(0) == 0).astype(int)
        f["heartbeat_missing_24h"] = silent.rolling("24h").sum()
        code = (g["fejlkode"].fillna(0) != 0).astype(int)
        f["fault_code_count_24h"] = code.rolling("24h").sum()

        f = f[f.index.minute == 0].copy()
        f["y"] = 0
        active = np.zeros(len(f), dtype=bool)
        for ev in faults[faults["stander_id"] == station].itertuples():
            f.loc[(f.index >= ev.fejl_start - H) & (f.index < ev.fejl_start), "y"] = 1
            active |= (f.index >= ev.fejl_start) & (f.index < ev.fejl_slut)
        f = f[~active]  # en stander, der allerede er i fejl, skal ikke forudsiges
        f["stander_id"] = station
        parts.append(f.rename_axis("tidspunkt").reset_index())
    return pd.concat(parts, ignore_index=True)


def models():
    return {
        "Logistisk regression": make_pipeline(
            SimpleImputer(strategy="median"), StandardScaler(),
            LogisticRegression(max_iter=2000, class_weight="balanced")),
        "Random forest": make_pipeline(
            SimpleImputer(strategy="median"),
            RandomForestClassifier(n_estimators=300, min_samples_leaf=3,
                                   class_weight="balanced_subsample",
                                   random_state=42, n_jobs=-1)),
    }


def best_f2(y, p):
    """Tærskel med højest F2 (recall vægtes over præcision)."""
    prec, rec, thr = precision_recall_curve(y, p)
    f2 = 5 * prec * rec / np.maximum(4 * prec + rec, 1e-12)
    i = np.argmax(f2[:-1])
    return thr[i], f2[i]


def evaluate(name, test, alarm, faults, end):
    y = test["y"].to_numpy() == 1
    tp = int((alarm & y).sum())
    fp = int((alarm & ~y).sum())
    fn = int((~alarm & y).sum())
    res = {"model": name, "recall_timer": tp / (tp + fn),
           "praecision_timer": tp / max(tp + fp, 1), "tp": tp, "fp": fp, "fn": fn}

    # Pr. fejl: kom der mindst én alarm i de 24 timer før fejlen?
    hits = {0: [], 1: []}
    ev = faults[(faults["fejl_start"] > TEST_START) & (faults["fejl_start"] <= end)]
    for e in ev.itertuples():
        w = ((test["stander_id"] == e.stander_id)
             & (test["tidspunkt"] >= e.fejl_start - H)
             & (test["tidspunkt"] < e.fejl_start)).to_numpy()
        if w.any():
            hits[e.med_varsel].append(bool(alarm[w].any()))
    all_hits = hits[0] + hits[1]
    res["fejl_fundet"] = f"{sum(all_hits)}/{len(all_hits)}"
    res["med_varsel"] = f"{sum(hits[1])}/{len(hits[1])}"
    res["uden_varsel"] = f"{sum(hits[0])}/{len(hits[0])}"

    # Alarmepisode = sammenhængende alarmtimer på samme stander
    a = test.loc[alarm, ["stander_id", "tidspunkt", "y"]]
    new = (a["stander_id"] != a["stander_id"].shift()) | (a["tidspunkt"].diff() > pd.Timedelta("1h"))
    false_eps = int((a.groupby(new.cumsum())["y"].max() == 0).sum())
    days = (test["tidspunkt"].max() - TEST_START) / pd.Timedelta(days=1)
    res["falske_alarmepisoder_pr_dag"] = false_eps / days
    return res


def main():
    OUT.mkdir(exist_ok=True)
    data, faults = load()
    ds = make_features(data, faults)
    end = data["tidspunkt"].max()
    cols = [c for c in ds.columns if c not in ["tidspunkt", "stander_id", "y"]]

    # H udelades før hver grænse, så labels ikke kigger ind i næste periode
    fit = ds[ds["tidspunkt"] < VAL_START - H]
    val = ds[(ds["tidspunkt"] >= VAL_START) & (ds["tidspunkt"] < TEST_START - H)]
    train = ds[ds["tidspunkt"] < TEST_START - H]
    test = ds[(ds["tidspunkt"] >= TEST_START) & (ds["tidspunkt"] <= end - H)]

    results, val_f2, fitted = [], {}, {}
    for name, model in models().items():
        model.fit(fit[cols], fit["y"])
        thr, val_f2[name] = best_f2(val["y"], model.predict_proba(val[cols])[:, 1])
        model.fit(train[cols], train["y"])
        p = model.predict_proba(test[cols])[:, 1]
        fitted[name] = (model, thr)
        res = evaluate(name, test, p >= thr, faults, end)
        prec, rec, _ = precision_recall_curve(test["y"], p)
        res.update(taerskel=thr, val_f2=val_f2[name],
                   average_precision=average_precision_score(test["y"], p),
                   praecision_ved_recall_70=prec[rec >= 0.70].max())
        results.append(res)

    # Reference uden machine learning: alarm ved enhver fejlkode de seneste 24 timer
    results.append(evaluate("Simpel regel (fejlkode)", test,
                            (test["fault_code_count_24h"] > 0).to_numpy(), faults, end))

    table = pd.DataFrame(results)
    table.to_csv(OUT / "model_evaluering.csv", index=False)
    chosen = max(val_f2, key=val_f2.get)  # valget træffes på validering, ikke test
    text = (f"Rækker: træning {len(train):,}, validering {len(val):,}, test {len(test):,}; "
            f"positive i test: {int(test['y'].sum()):,}\n\n"
            + table.set_index("model").T.to_string()
            + f"\n\nValgt model (højest F2 på validering): {chosen}\n")
    (OUT / "model_resultater.txt").write_text(text, encoding="utf-8")
    # Gem den valgte model, så løsningen (SklearnFailurePredictor) kan bruge den
    MODEL_DIR.mkdir(exist_ok=True)
    model, thr = fitted[chosen]
    joblib.dump({"model": model, "threshold": float(thr), "features": cols},
                MODEL_DIR / "failure_model.joblib")
    print(text)


if __name__ == "__main__":
    main()
