# Card Transactions Analytics: detecting decline-rate anomalies

A small monitoring approach for card processing: find abnormal spikes in decline rates, tell what kind of problem it is, and suggest what to do. Built on synthetic data with three known incidents, so the method can be checked against the right answer.

**Tools:** Python (pandas, NumPy, SciPy, Matplotlib), SQL (SQLite), Jupyter

## Result

The detector found all three injected incidents and raised no false alarms (6 alerts: 4 direct detections, 2 that are the same issuer outage seen in the channel view).

| # | Incident | Best cut | Evidence | Time to alert |
|---|----------|----------|----------|---------------|
| 1 | Issuer outage (Bank C, 12 Sep, 14:00-16:00) | issuer x hour | 58 declines of 84, 6.9 expected, z = 20 | 1 hour |
| 2 | Faulty POS terminal (POS_0042, 20-21 Sep) | terminal x day | 20 declines of 36, 2.1 expected, z = 12.6 | 16 hours |
| 3 | Over-aggressive e-commerce rule (25 Sep, 18:00-02:00) | channel x 4 hours | 52 declines, 27.5 expected, z = 4.9 | 6 hours |

Main findings:

- **The right cut matters more than the method.** The overall decline rate hides two of the three incidents completely. Each incident is visible only in its own cut: issuer, terminal or channel.
- **Exact tests matter on small numbers.** One window (Bank D, 20 Sep, 15:00) looks like an incident under the normal approximation but not under an exact binomial test.
- **Window length has a sweet spot.** The weak e-commerce incident is missed with 1-hour and 1-day windows and found with 2-8 hour windows.

The full analysis with charts is in [notebooks/01_detection.ipynb](notebooks/01_detection.ipynb).

## Approach

1. **Generate data** (`src/generate_transactions.py`): 200,000 transactions over 30 days with channels (POS, e-commerce, ATM), issuers, terminals, amounts and ISO 8583 style response codes. Three incidents are injected and documented in `data/incident_log.csv`.
2. **Explore with SQL** (`sql/`): decline rates, structure of declines, first look for anomalies.
3. **Detect** (`src/detector.py`): for every issuer-hour, terminal-day and channel-4-hours window, compare declines with the expected number, using an exact binomial test and Benjamini-Hochberg false discovery rate control.
4. **Alert**: each alert gets a severity and a suggested action from a small runbook (for example response code 91 at an issuer: contact issuer operations). A human decides; nothing is changed automatically.
5. **Evaluate**: alerts are matched against the injected incidents (true detection, related symptom, false alarm).

## Repository structure

```
data/        incident_log.csv (ground truth), transactions_sample.csv (first 5,000 rows)
sql/         01_overview.sql, 02_anomaly_detection.sql, 03_by_dimension.sql
src/         generate_transactions.py, load_to_sqlite.py, detector.py
notebooks/   01_detection.ipynb
reports/     alerts.csv, incident_summary.csv
```

The full `transactions.csv` and the SQLite database are not stored in git; they are rebuilt by the scripts.

## How to reproduce

```
python -m venv .venv
.venv\Scripts\activate          # Windows; on macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python src/generate_transactions.py
python src/load_to_sqlite.py
python src/detector.py
jupyter lab                     # then open notebooks/01_detection.ipynb
```

The SQL files in `sql/` can be run in any SQLite client (for example DB Browser for SQLite) on `data/cards.db`.

## Limitations

- The data is synthetic and the incidents were designed by me, so the results show that the method works on known, clean problems, not how it behaves in a real bank.
- The baseline is computed from the whole month, so it includes the incidents themselves.
- There is no trend or seasonality (weekdays, salary days, holidays), and transactions are treated as independent.
- Terminal incidents are detected slowly because daily windows are used.
- Only increases in the decline rate are tested.

See the last section of the notebook for the full discussion and what I would change in a real setting.

## About this project

The generator and the detection code were developed with the help of Claude (Anthropic) as an assistant. I ran, checked and adapted everything, and the analysis and conclusions in the notebook are my own.
