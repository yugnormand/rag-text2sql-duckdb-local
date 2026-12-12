"""
Laedt den realen, oeffentlichen Kaggle-Datensatz "Procurement KPI Analysis
Dataset" (Shahriar Kabir, 777 Bestellungen, 2022-01 bis 2024-01) in die
Tabelle `procurement` der DuckDB-Datenbank.

Quelle: https://www.kaggle.com/datasets/shahriarkabir/procurement-kpi-analysis-dataset
Die CSV liegt mitgeliefert unter seed_data/procurement_kpi_analysis.csv.
Lizenz auf Kaggle vor jeder Veroeffentlichung/Weitergabe pruefen — hier nur
zu Demonstrations-/Studienzwecken innerhalb des Prototyps verwendet.

Wichtig: Im Gegensatz zu `kpi` (generate_data.py) gibt es hier keine bekannte
Ground Truth fuer Ursachen von Mustern. Der Datensatz dient als
Test auf REALEN Daten (Korrektheit der Zahlen, Flexibilitaet bei freien
Fragen, Zeit). Die kausale Evaluation mit bekannter Ground Truth bleibt auf
der Tabelle `kpi` mit ihren dokumentierten Szenarien. Warum-Fragen auf
procurement werden ueber Zusammenhaenge in den Daten erklaert
(driver_analysis.py).

Usage:
    python3 load_procurement_data.py
"""

from pathlib import Path

import pandas as pd

from db import get_connection, init_schema, table_row_count

CSV_PATH = Path(__file__).parent / "seed_data" / "procurement_kpi_analysis.csv"

COLUMN_MAP = {
    "PO_ID": "po_id",
    "Supplier": "supplier",
    "Order_Date": "order_date",
    "Delivery_Date": "delivery_date",
    "Item_Category": "item_category",
    "Order_Status": "order_status",
    "Quantity": "quantity",
    "Unit_Price": "unit_price",
    "Negotiated_Price": "negotiated_price",
    "Defective_Units": "defective_units",
    "Compliance": "compliance",
}

COLUMNS_ORDER = [
    "po_id", "supplier", "order_date", "delivery_date", "item_category",
    "order_status", "quantity", "unit_price", "negotiated_price",
    "defective_units", "compliance", "lead_time_days", "cost_saving_pct",
]


def build_dataframe() -> pd.DataFrame:
    df = pd.read_csv(CSV_PATH)
    df = df.rename(columns=COLUMN_MAP)

    order_date = pd.to_datetime(df["order_date"])
    delivery_date = pd.to_datetime(df["delivery_date"])
    df["order_date"] = order_date.dt.date
    df["delivery_date"] = delivery_date.dt.date

    # Abgeleitete Kennzahlen, direkt mitgespeichert (kleine Tabelle, spart
    # Neuberechnung bei jedem Dashboard-Aufruf und macht sie fuer die
    # Text-zu-SQL-Generierung des KI-Assistenten direkt abfragbar).
    df["lead_time_days"] = (delivery_date - order_date).dt.days
    df["cost_saving_pct"] = (
        (df["unit_price"] - df["negotiated_price"]) / df["unit_price"] * 100
    )

    return df[COLUMNS_ORDER]


def main():
    df = build_dataframe()
    con = get_connection()
    init_schema(con)
    con.execute("DELETE FROM procurement")
    con.register("df_view", df)
    con.execute("INSERT INTO procurement SELECT * FROM df_view")
    con.unregister("df_view")
    n = table_row_count(con, "procurement")
    con.close()
    print(f"OK: {n} Zeilen in procurement (Quelle: Kaggle, real)")


if __name__ == "__main__":
    main()
