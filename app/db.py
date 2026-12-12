"""
DuckDB-Zugriffsschicht — einzige Datenquelle der Anwendung.

Die Datei kennzahlen.duckdb enthaelt drei Tabellen:
  - kpi         : synthetische Kennzahlen mit bekannter Ground Truth (3 kausale
                  Szenarien), Basis fuer das BI-Dashboard UND fuer die
                  Evaluation des KI-Assistenten.
  - procurement : realer, oeffentlicher Kaggle-Datensatz ("Procurement KPI
                  Analysis Dataset") mit Beschaffungsdaten (777 Bestellungen).
                  Dient einer realistischeren Demo/Praesentation, NICHT der
                  Evaluation — es gibt keine bekannte Ursache fuer Muster in
                  diesen Daten. Siehe load_procurement_data.py.
  - doc_chunks  : Text-Chunks (Geschaeftsnotizen + Schema-Dokumentation) mit
                  Embedding-Vektor, Basis fuer die RAG-Suche des KI-Assistenten.

Vektor-Suche: DuckDB bietet die Kernfunktion `array_cosine_distance` bereits
ohne Zusatz-Extension an. Bei der kleinen Korpusgroesse dieses Prototyps
(< 20 Chunks) ist eine Brute-Force-Suche (ORDER BY distance LIMIT k) genauso
schnell wie ein Index und braucht keine Internetverbindung im Container, um
die `vss`-Extension herunterzuladen. Waechst der Korpus stark, ist die
`vss`-Extension mit einem HNSW-Index der naheliegende naechste Schritt
(siehe README, Abschnitt "Skalierung").
"""

from pathlib import Path
import duckdb

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "kennzahlen.duckdb"
EMBED_DIM = 768  # Dimension von Ollamas "nomic-embed-text"


def get_connection(read_only: bool = False, sandboxed: bool = False) -> duckdb.DuckDBPyConnection:
    """sandboxed=True sperrt den Dateizugriff aus SQL (read_csv('/pfad'), COPY, ...).
    Wird fuer vom LLM generierte Abfragen genutzt: Mit importierten Nutzerdateien
    darf eine generierte Abfrage nicht beliebige Dateien des Rechners lesen koennen."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    config = {"enable_external_access": False} if sandboxed else {}
    return duckdb.connect(str(DB_PATH), read_only=read_only, config=config)


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS kpi (
            date DATE,
            region VARCHAR,
            category VARCHAR,
            orders INTEGER,
            revenue DOUBLE,
            costs DOUBLE,
            profit DOUBLE
        );
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS procurement (
            po_id VARCHAR,
            supplier VARCHAR,
            order_date DATE,
            delivery_date DATE,
            item_category VARCHAR,
            order_status VARCHAR,
            quantity INTEGER,
            unit_price DOUBLE,
            negotiated_price DOUBLE,
            defective_units DOUBLE,
            compliance VARCHAR,
            lead_time_days DOUBLE,
            cost_saving_pct DOUBLE
        );
    """)
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS doc_chunks (
            id INTEGER,
            doc_type VARCHAR,   -- 'business_note' | 'schema_doc'
            source VARCHAR,     -- kurzer Titel/Referenz
            content TEXT,
            embedding FLOAT[{EMBED_DIM}]
        );
    """)


def table_row_count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def kpi_dataframe(con: duckdb.DuckDBPyConnection):
    return con.execute("SELECT * FROM kpi ORDER BY date, region, category").df()


def procurement_dataframe(con: duckdb.DuckDBPyConnection):
    return con.execute("SELECT * FROM procurement ORDER BY order_date").df()
