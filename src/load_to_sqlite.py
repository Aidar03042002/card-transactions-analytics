"""Load the generated CSV files into a local SQLite database.

Run from the repository root, after generate_transactions.py:

    python src/load_to_sqlite.py

Creates data/cards.db with two tables: transactions and incident_log.
The database is rebuilt from scratch on every run and is not committed to git.
"""
import sqlite3
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DB_PATH = DATA_DIR / "cards.db"


def main():
    # response_code must stay text, otherwise "00" would become the number 0
    txn = pd.read_csv(DATA_DIR / "transactions.csv", dtype={"response_code": str})
    # SQLite has no datetime type: store as text 'YYYY-MM-DD HH:MM:SS'
    txn["timestamp"] = pd.to_datetime(txn["timestamp"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    incidents = pd.read_csv(DATA_DIR / "incident_log.csv", dtype={"response_code": str})

    con = sqlite3.connect(DB_PATH)
    txn.to_sql("transactions", con, if_exists="replace", index=False)
    incidents.to_sql("incident_log", con, if_exists="replace", index=False)
    con.execute("CREATE INDEX IF NOT EXISTS idx_txn_ts ON transactions(timestamp)")
    con.commit()

    n = con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    con.close()
    print(f"Loaded {n:,} transactions into {DB_PATH}")


if __name__ == "__main__":
    main()
