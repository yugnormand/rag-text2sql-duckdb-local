"""
Generiert synthetische Unternehmensdaten mit drei bewusst eingebauten
kausalen Mustern (Ground Truth) und laedt sie in die Tabelle `kpi` der
DuckDB-Datenbank. Siehe business_notes.py fuer die dazugehoerigen
Geschaeftsnotizen (RAG-Korpus), die dieselben drei Szenarien beschreiben.

Usage:
    python3 generate_data.py
"""

import numpy as np
import pandas as pd

from db import get_connection, init_schema, table_row_count

SEED = 42
rng = np.random.default_rng(SEED)

REGIONS = ["Nord", "Sued", "Ost", "West"]
CATEGORIES = ["Hardware", "Software", "Consulting", "Zubehoer"]

START = pd.Period("2024-01", freq="M")
N_MONTHS = 24
MONTHS = pd.period_range(START, periods=N_MONTHS, freq="M")

BASE_ORDERS = {
    ("Nord", "Hardware"): 220, ("Nord", "Software"): 180, ("Nord", "Consulting"): 60, ("Nord", "Zubehoer"): 300,
    ("Sued", "Hardware"): 260, ("Sued", "Software"): 210, ("Sued", "Consulting"): 75, ("Sued", "Zubehoer"): 340,
    ("Ost",  "Hardware"): 150, ("Ost",  "Software"): 120, ("Ost",  "Consulting"): 40, ("Ost",  "Zubehoer"): 190,
    ("West", "Hardware"): 240, ("West", "Software"): 200, ("West", "Consulting"): 70, ("West", "Zubehoer"): 310,
}
UNIT_PRICE = {"Hardware": 480, "Software": 210, "Consulting": 950, "Zubehoer": 35}
UNIT_COST = {"Hardware": 300, "Software": 60, "Consulting": 520, "Zubehoer": 18}


def build_dataframe() -> pd.DataFrame:
    rows = []
    for region in REGIONS:
        for category in CATEGORIES:
            base_orders = BASE_ORDERS[(region, category)]
            price = UNIT_PRICE[category]
            cost = UNIT_COST[category]
            trend = np.linspace(0, 0.10, N_MONTHS)
            for i, month in enumerate(MONTHS):
                noise = rng.normal(0, 0.05)
                orders_factor = 1 + trend[i] + noise
                cost_factor = 1.0

                # Szenario A: Regionaler Wettbewerbseinbruch (Sued, ab 2025-03)
                if region == "Sued" and month >= pd.Period("2025-03", freq="M"):
                    orders_factor *= 0.75

                # Szenario B: Kostenschock Hardware (ab 2025-06)
                if category == "Hardware" and month >= pd.Period("2025-06", freq="M"):
                    cost_factor *= 1.30

                # Szenario D: Temporaere Logistikstoerung Ost (nur August 2025, -40 %)
                if region == "Ost" and month == pd.Period("2025-08", freq="M"):
                    orders_factor *= 0.60

                # Szenario C: Saisonalitaet Jahresendgeschaeft (November/Dezember)
                if month.month in (11, 12):
                    orders_factor *= 1.38

                orders = max(0, round(base_orders * orders_factor))
                revenue = round(orders * price, 2)
                total_cost = round(orders * cost * cost_factor, 2)
                profit = round(revenue - total_cost, 2)

                rows.append({
                    "date": month.to_timestamp().date(),
                    "region": region,
                    "category": category,
                    "orders": orders,
                    "revenue": revenue,
                    "costs": total_cost,
                    "profit": profit,
                })
    return pd.DataFrame(rows).sort_values(["date", "region", "category"]).reset_index(drop=True)


def main():
    df = build_dataframe()
    con = get_connection()
    init_schema(con)
    con.execute("DELETE FROM kpi")
    con.register("df_view", df)
    con.execute("INSERT INTO kpi SELECT * FROM df_view")
    con.unregister("df_view")
    n = table_row_count(con, "kpi")
    con.close()
    print(f"OK: {n} Zeilen in kpi (DuckDB: {get_connection.__module__})")


if __name__ == "__main__":
    main()
