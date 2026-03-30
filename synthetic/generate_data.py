"""Generate synthetic transaction Excel file (1k–50k rows).

Columns: txn_id, account_id, txn_ts, amount, currency, narration
"""

import random
import string
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

CURRENCIES = ["USD", "EUR", "GBP", "INR", "JPY"]
NARRATIONS = [
    "Salary credit",
    "Online purchase",
    "ATM withdrawal",
    "Bank transfer",
    "Loan repayment",
    "Utility bill",
    "Refund received",
    "Investment deposit",
    "Insurance premium",
    "Merchant payment",
]

N_ROWS = 5_000          # change to 50_000 for stress test
N_ACCOUNTS = 50
START_DATE = datetime(2024, 1, 1)


def _rand_id(prefix: str, length: int = 10) -> str:
    return prefix + "".join(random.choices(string.ascii_uppercase + string.digits, k=length))


def generate(output_path: str = "sample_data.xlsx", n: int = N_ROWS) -> str:
    random.seed(42)

    account_ids = [f"ACC{str(i).zfill(4)}" for i in range(1, N_ACCOUNTS + 1)]

    records = []
    for i in range(n):
        records.append(
            {
                "txn_id": _rand_id("TXN", 12),
                "account_id": random.choice(account_ids),
                "txn_ts": START_DATE + timedelta(
                    days=random.randint(0, 364),
                    hours=random.randint(0, 23),
                    minutes=random.randint(0, 59),
                ),
                "amount": round(random.uniform(-500, 10_000), 2),
                "currency": random.choice(CURRENCIES),
                "narration": random.choice(NARRATIONS),
            }
        )

    # Introduce intentional issues for pipeline testing
    # 1. Some missing narrations
    for rec in random.sample(records, k=max(1, n // 200)):
        rec["narration"] = None

    # 2. Some missing amounts
    for rec in random.sample(records, k=max(1, n // 300)):
        rec["amount"] = None

    # 3. One duplicate txn_id
    if len(records) > 1:
        records[-1]["txn_id"] = records[0]["txn_id"]

    df = pd.DataFrame(records)
    df.to_excel(output_path, index=False, engine="openpyxl")
    print(f"Generated {output_path} with {len(df)} rows ({n_accounts} accounts).")
    return output_path


if __name__ == "__main__":
    import sys

    try:
        n_accounts = N_ACCOUNTS     # accessed in f-string above
        output = sys.argv[1] if len(sys.argv) > 1 else "sample_data.xlsx"
        rows = int(sys.argv[2]) if len(sys.argv) > 2 else N_ROWS
        generate(output, rows)
    except Exception as e:
        print(f"Error: {e}")
        raise
