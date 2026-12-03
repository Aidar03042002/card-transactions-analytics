"""Semi-automated detection of decline-rate anomalies in card transactions.

Pipeline
1. Scan the data along several cuts (issuer x hour, terminal x day, channel x 4 hours).
2. For every window compare the observed declines with the expected number, using an
   exact binomial test (reliable also for small counts).
3. Correct for the many windows tested (Benjamini-Hochberg false discovery rate).
4. Turn what survives into alerts with a severity and a suggested action from a runbook.
   A human reviews the alert and decides; nothing is fixed automatically.
5. evaluate() compares the alerts with the injected incidents in data/incident_log.csv.

Run from the repository root:

    python src/detector.py
"""
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"

# Each scan = one entity, one window length, and what counts as "normal" for it.
SCANS = [
    {"entity": "issuer_bank", "window": "60min", "baseline": ["issuer_bank"]},
    {"entity": "terminal_id", "window": "1440min", "baseline": ["channel"]},
    {"entity": "channel", "window": "240min", "baseline": ["channel", "hod"]},
]

ALPHA = 0.05        # false discovery rate we accept
MIN_EXCESS = 5      # at least this many declines above expectation (practical relevance)

# Runbook: (entity type, dominant response code) -> suggested action for the analyst
RUNBOOK = {
    ("issuer_bank", "91"): "Issuer or switch unavailable: contact issuer operations, check host "
                           "connectivity, consider stand-in processing.",
    ("terminal_id", "96"): "Terminal malfunction: take the terminal out of service and open a "
                           "ticket with the acquirer or vendor.",
    ("channel", "05"): "Spike of 'do not honor': review recent fraud or risk rule changes for "
                       "this channel and their thresholds.",
}
DEFAULT_ACTION = "Investigate: check logs for the dominant response code and recent changes."


def load_transactions(path=None):
    path = path or DATA_DIR / "transactions.csv"
    df = pd.read_csv(path, dtype={"response_code": str}, parse_dates=["timestamp"])
    return df


def benjamini_hochberg(p_values):
    """Adjusted p-values (q-values) controlling the false discovery rate."""
    p = np.asarray(p_values, dtype=float)
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    q_sorted = np.minimum.accumulate(ranked[::-1])[::-1]
    q = np.empty(n)
    q[order] = np.minimum(q_sorted, 1.0)
    return q


def scan(df, entity, window, baseline_keys):
    """Test every (entity, window) cell against its expected decline rate."""
    d = df.copy()
    d["hod"] = d["timestamp"].dt.hour
    d["window_start"] = d["timestamp"].dt.floor(window)

    # Expected decline probability of each transaction from its baseline group
    base = d.groupby(baseline_keys)["is_declined"].mean().rename("p")
    d = d.join(base, on=baseline_keys)
    d["pq"] = d["p"] * (1 - d["p"])

    keys = [entity, "window_start"]
    out = (
        d.groupby(keys)
        .agg(
            n=("is_declined", "size"),
            declined=("is_declined", "sum"),
            expected=("p", "sum"),
            var=("pq", "sum"),
        )
        .reset_index()
    )
    # Most frequent response code among the declines of the window
    top = (
        d[d["is_declined"] == 1]
        .groupby(keys)["response_code"]
        .agg(lambda s: s.value_counts().index[0])
        .rename("top_code")
        .reset_index()
    )
    out = out.merge(top, on=keys, how="left")

    out["excess"] = out["declined"] - out["expected"]
    out["z"] = out["excess"] / np.sqrt(out["var"])
    p_bar = (out["expected"] / out["n"]).clip(1e-9, 1 - 1e-9)
    # exact one-sided binomial p-value: P(X >= declined)
    out["p_value"] = stats.binom.sf(out["declined"] - 1, out["n"], p_bar)
    out["q_value"] = benjamini_hochberg(out["p_value"])
    return out.drop(columns="var")


def severity(z):
    if z >= 10:
        return "HIGH"
    if z >= 5:
        return "MEDIUM"
    return "LOW"


def detect(df, alpha=ALPHA, min_excess=MIN_EXCESS):
    """Run all scans and return a table of alerts."""
    frames = []
    for cfg in SCANS:
        d = df
        if cfg["entity"] == "terminal_id":
            d = df[df["terminal_id"] != "WEB"]       # e-commerce has no physical terminal
        res = scan(d, cfg["entity"], cfg["window"], cfg["baseline"])
        res["entity_type"] = cfg["entity"]
        res["entity"] = res[cfg["entity"]]
        res["window"] = cfg["window"]
        res["window_end"] = res["window_start"] + pd.to_timedelta(cfg["window"])
        res["n_tests"] = len(res)
        frames.append(res[(res["q_value"] < alpha) & (res["excess"] >= min_excess)])

    cols = ["entity_type", "entity", "window", "window_start", "window_end", "n", "declined",
            "expected", "excess", "z", "p_value", "q_value", "top_code"]
    alerts = pd.concat(frames)[cols].reset_index(drop=True)
    alerts["severity"] = alerts["z"].apply(severity)
    alerts["suggested_action"] = [
        RUNBOOK.get((t, c), DEFAULT_ACTION) for t, c in zip(alerts["entity_type"], alerts["top_code"])
    ]
    return alerts.sort_values("z", ascending=False).reset_index(drop=True)


def evaluate(alerts, incidents):
    """Match alerts with injected incidents. Returns (alerts with labels, incident summary)."""
    inc = incidents.copy()
    inc["start"] = pd.to_datetime(inc["start"])
    inc["end"] = pd.to_datetime(inc["end"])

    def scope(row):
        for col in ("terminal_id", "issuer_bank", "channel"):
            if pd.notna(row[col]):
                return col, row[col]

    a = alerts.copy()
    a["label"] = "false alarm"
    a["incident_id"] = np.nan
    for _, i in inc.iterrows():
        s_col, s_val = scope(i)
        overlap = (a["window_start"] < i["end"]) & (a["window_end"] > i["start"])
        true_hit = overlap & (a["entity_type"] == s_col) & (a["entity"] == s_val)
        related = overlap & ~true_hit & (a["label"] == "false alarm")
        a.loc[related, "label"] = "related (symptom of an incident)"
        a.loc[true_hit, "label"] = "true detection"
        a.loc[true_hit, "incident_id"] = i["incident_id"]

    rows = []
    for _, i in inc.iterrows():
        hits = a[a["incident_id"] == i["incident_id"]]
        found = len(hits) > 0
        rows.append({
            "incident_id": i["incident_id"],
            "name": i["name"],
            "detected": found,
            "best_z": round(hits["z"].max(), 1) if found else np.nan,
            "detected_by": (hits.iloc[0]["entity_type"] + " / " + hits.iloc[0]["window"]) if found else "",
            "hours_to_alert": round(
                (hits["window_end"].min() - i["start"]).total_seconds() / 3600, 1
            ) if found else np.nan,
        })
    return a, pd.DataFrame(rows)


def main():
    df = load_transactions()
    incidents = pd.read_csv(DATA_DIR / "incident_log.csv", dtype={"response_code": str})

    alerts = detect(df)
    labelled, summary = evaluate(alerts, incidents)

    REPORTS_DIR.mkdir(exist_ok=True)
    labelled.to_csv(REPORTS_DIR / "alerts.csv", index=False)
    summary.to_csv(REPORTS_DIR / "incident_summary.csv", index=False)

    show = ["entity_type", "entity", "window", "window_start", "n", "declined", "expected",
            "z", "q_value", "severity", "label"]
    pd.set_option("display.width", 200)
    print(f"{len(df):,} transactions, {len(labelled)} alerts\n")
    print(labelled[show].round({"expected": 1, "z": 1, "q_value": 4}).to_string(index=False))
    print("\nIncident summary")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
