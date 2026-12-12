#!/bin/sh
set -e

echo "[entrypoint] Pruefe/erzeuge Kennzahlen in DuckDB..."
python3 - <<'PY'
from db import get_connection, init_schema, table_row_count
con = get_connection()
init_schema(con)
n = table_row_count(con, "kpi")
con.close()
print(f"[entrypoint] kpi: {n} Zeilen vorhanden")
PY

python3 generate_data.py
python3 load_procurement_data.py
python3 generate_architecture_diagram.py

echo "[entrypoint] Warte auf Ollama und indiziere RAG-Korpus (falls noetig)..."
python3 - <<'PY' || echo "[entrypoint] WARNUNG: RAG-Indizierung fehlgeschlagen (Ollama evtl. noch nicht bereit oder Modell-Download laeuft) — App startet trotzdem, Seite 'KI-Assistent' zeigt einen Hinweis."
from db import get_connection, init_schema, table_row_count
import llm, rag

llm.ensure_models(on_status=print)

from custom_tables import IMPORT_PREFIX
con = get_connection()          # Schreibzugriff: init_schema legt ggf. Tabellen an (CREATE)
init_schema(con)
con.close()
con = get_connection(read_only=True)
# nur die mitgelieferten Docs zaehlen (Beschreibungen importierter Tabellen nicht)
n = con.execute("SELECT count(*) FROM doc_chunks WHERE NOT starts_with(source, ?)",
                [IMPORT_PREFIX]).fetchone()[0]
con.close()

if n == 0:
    rag.seed_corpus(on_status=print)
else:
    print(f"[entrypoint] doc_chunks: {n} Chunks bereits vorhanden, ueberspringe Indizierung")
PY

echo "[entrypoint] Starte Streamlit..."
exec streamlit run app.py --server.address=0.0.0.0 --server.port=8501
