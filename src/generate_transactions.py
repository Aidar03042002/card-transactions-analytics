"""Generate synthetic card transactions with known, injected incidents.

All data is synthetic. Run from the repository root:

    python src/generate_transactions.py

Outputs (in data/):
    transactions.csv         full dataset (not committed to git, see .gitignore)
    transactions_sample.csv  first 5,000 rows (committed, for quick preview)
    incident_log.csv         ground truth: which incidents were injected and when
"""
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 42
N_TXN = 200_000
START = "2026-09-01"
N_DAYS = 30
OUT_DIR = Path(__file__).resolve().parents[1] / "data"

# ISO 8583 style response codes
DECLINE_CODES = ["05", "14", "51", "54", "55", "61", "91", "96"]
CODE_REASON = {
    "00": "Approved",
    "05": "Do not honor",
    "14": "Invalid card number",
    "51": "Insufficient funds",
    "54": "Expired card",
    "55": "Incorrect PIN",
    "61": "Exceeds amount limit",
    "91": "Issuer or switch inoperative",
    "96": "System malfunction",
}

CHANNELS = ["POS", "ECOM", "ATM"]
CHANNEL_WEIGHTS = [0.60, 0.30, 0.10]

ISSUERS = ["Bank A", "Bank B", "Bank C", "Bank D", "Bank E"]
ISSUER_WEIGHTS = [0.30, 0.25, 0.20, 0.15, 0.10]

MCC_BY_CHANNEL = {
    "POS": [5411, 5812, 5541, 5311, 4111],
    "ECOM": [5969, 5815, 4511, 5732, 7399],
    "ATM": [6011],
}
N_TERMINALS = {"POS": 80, "ATM": 25}

# Share of transactions per hour of the day (night is quiet, evening is busy)
HOUR_PROFILE = np.array(
    [0.5, 0.3, 0.2, 0.2, 0.3, 0.6, 1.5, 3, 4.5, 5.5, 6, 6.5,
     6.5, 6.5, 6.5, 6.5, 6.5, 7, 7, 6.5, 5.5, 4, 2.5, 1.2]
)

# Base decline probability per response code, in DECLINE_CODES order
BASE_DECLINE = {
    "POS": [0.012, 0.002, 0.030, 0.004, 0.006, 0.002, 0.002, 0.001],
    "ECOM": [0.035, 0.006, 0.040, 0.010, 0.000, 0.003, 0.003, 0.002],
    "ATM": [0.008, 0.002, 0.045, 0.004, 0.025, 0.020, 0.002, 0.003],
}

# Incidents injected on top of the normal behaviour (ground truth for the project)
INCIDENTS = [
    {
        "incident_id": 1,
        "name": "Issuer outage",
        "start": "2026-09-12 14:00",
        "end": "2026-09-12 16:00",
        "issuer_bank": "Bank C",
        "channel": None,
        "terminal_id": None,
        "response_code": "91",
        "inject_prob": 0.60,
    },
    {
        "incident_id": 2,
        "name": "Faulty POS terminal",
        "start": "2026-09-20 08:00",
        "end": "2026-09-21 08:00",
        "issuer_bank": None,
        "channel": "POS",
        "terminal_id": "POS_0042",
        "response_code": "96",
        "inject_prob": 0.70,
    },
    {
        "incident_id": 3,
        "name": "Over-aggressive e-commerce fraud rule (subtle, evening)",
        "start": "2026-09-25 18:00",
        "end": "2026-09-26 02:00",
        "issuer_bank": None,
        "channel": "ECOM",
        "terminal_id": None,
        "response_code": "05",
        "inject_prob": 0.08,
    },
]


def make_timestamps(rng, n):
    day = rng.integers(0, N_DAYS, n)
    hour = rng.choice(24, size=n, p=HOUR_PROFILE / HOUR_PROFILE.sum())
    second = rng.integers(0, 3600, n)
    base = np.datetime64(START + "T00:00:00")
    ts = (
        base
        + day.astype("timedelta64[D]")
        + hour.astype("timedelta64[h]")
        + second.astype("timedelta64[s]")
    )
    return pd.to_datetime(ts)


def make_amounts(rng, channel):
    n = len(channel)
    amount = np.zeros(n)
    pos = channel == "POS"
    ecom = channel == "ECOM"
    atm = channel == "ATM"
    amount[pos] = rng.lognormal(3.2, 0.9, pos.sum())
    amount[ecom] = rng.lognormal(3.6, 1.0, ecom.sum())
    amount[atm] = rng.choice([20, 50, 100, 200, 300, 500], atm.sum())
    return np.round(amount, 2)


def make_terminals(rng, channel):
    terminal = np.full(len(channel), "WEB", dtype=object)
    for ch, prefix in (("POS", "POS"), ("ATM", "ATM")):
        mask = channel == ch
        ids = rng.integers(1, N_TERMINALS[ch] + 1, mask.sum())
        terminal[mask] = [f"{prefix}_{i:04d}" for i in ids]
    return terminal


def make_response_codes(rng, df):
    n = len(df)
    probs = np.zeros((n, len(DECLINE_CODES)))
    for ch, base in BASE_DECLINE.items():
        probs[(df["channel"] == ch).to_numpy()] = base

    # Realistic modifiers
    hour = df["timestamp"].dt.hour.to_numpy()
    is_ecom_night = ((df["channel"] == "ECOM").to_numpy()) & (hour < 6)
    probs[is_ecom_night, DECLINE_CODES.index("05")] *= 3

    large = (df["amount"] >= df["amount"].quantile(0.95)).to_numpy()
    probs[large, DECLINE_CODES.index("51")] *= 2
    probs[large, DECLINE_CODES.index("61")] *= 2

    # One uniform draw decides both "declined or not" and "which code"
    cum = np.cumsum(probs, axis=1)
    u = rng.random(n)
    idx = (u[:, None] < cum).argmax(axis=1)
    declined = u < cum[:, -1]
    code = np.where(declined, np.array(DECLINE_CODES)[idx], "00").astype(object)

    # Injected incidents override the normal behaviour
    for inc in INCIDENTS:
        mask = (df["timestamp"] >= inc["start"]) & (df["timestamp"] < inc["end"])
        for col in ("issuer_bank", "channel", "terminal_id"):
            if inc[col] is not None:
                mask &= df[col] == inc[col]
        hit = mask.to_numpy() & (rng.random(n) < inc["inject_prob"])
        code[hit] = inc["response_code"]
    return code


def main():
    rng = np.random.default_rng(SEED)
    OUT_DIR.mkdir(exist_ok=True)

    df = pd.DataFrame({"timestamp": make_timestamps(rng, N_TXN)})
    df = df.sort_values("timestamp").reset_index(drop=True)
    df.insert(0, "txn_id", np.arange(1, N_TXN + 1))

    df["card_id"] = [f"C{i:06d}" for i in rng.integers(1, 40_001, N_TXN)]
    df["issuer_bank"] = rng.choice(ISSUERS, N_TXN, p=ISSUER_WEIGHTS)
    df["channel"] = rng.choice(CHANNELS, N_TXN, p=CHANNEL_WEIGHTS)
    df["terminal_id"] = make_terminals(rng, df["channel"].to_numpy())
    df["mcc"] = [int(rng.choice(MCC_BY_CHANNEL[ch])) for ch in df["channel"]]
    df["amount"] = make_amounts(rng, df["channel"].to_numpy())
    df["response_code"] = make_response_codes(rng, df)
    df["decline_reason"] = df["response_code"].map(CODE_REASON)
    df["is_declined"] = (df["response_code"] != "00").astype(int)

    df.to_csv(OUT_DIR / "transactions.csv", index=False)
    df.head(5000).to_csv(OUT_DIR / "transactions_sample.csv", index=False)
    pd.DataFrame(INCIDENTS).to_csv(OUT_DIR / "incident_log.csv", index=False)

    print(f"Rows: {len(df):,}")
    print(f"Overall decline rate: {df['is_declined'].mean():.2%}")
    print(df.groupby("channel")["is_declined"].mean().round(4))
    print("Files written to", OUT_DIR)


if __name__ == "__main__":
    main()
