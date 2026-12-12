"""
RAG-Schicht: Indizierung und Vektorsuche ueber den Korpus aus
Geschaeftsnotizen (business_notes.py) und Schema-Dokumentation
(schema_docs.py), gespeichert in der DuckDB-Tabelle doc_chunks.

Siehe db.py fuer die Begruendung, warum hier bewusst auf die vss-Extension
(HNSW-Index) verzichtet wird: bei < 20 Chunks ist Brute-Force-Kosinus-Suche
direkt in DuckDB (array_cosine_distance, Kernfunktion ohne Zusatz-Extension)
genauso schnell und braucht keine Internetverbindung im Container.
"""

from __future__ import annotations

import duckdb

from business_notes import BUSINESS_NOTES
from schema_docs import SCHEMA_DOCS
from db import get_connection, init_schema, table_row_count, EMBED_DIM
from custom_tables import IMPORT_PREFIX
import llm


def seed_corpus(on_status=None) -> int:
    """Embedded alle Geschaeftsnotizen + Schema-Docs und schreibt sie nach
    doc_chunks (idempotent: loescht vorher vorhandene Eintraege)."""
    con = get_connection()
    init_schema(con)
    # Beschreibungen importierter Nutzertabellen (IMPORT_PREFIX) bleiben erhalten.
    con.execute("DELETE FROM doc_chunks WHERE NOT starts_with(source, ?)", [IMPORT_PREFIX])

    entries = [("business_note", src, txt) for src, txt in BUSINESS_NOTES]
    entries += [("schema_doc", src, txt) for src, txt in SCHEMA_DOCS]

    for i, (doc_type, source, content) in enumerate(entries):
        if on_status:
            on_status(f"Indiziere ({i + 1}/{len(entries)}): {source}")
        vector = llm.embed(content)
        if len(vector) != EMBED_DIM:
            raise ValueError(
                f"Embedding-Dimension {len(vector)} != erwartet {EMBED_DIM}. "
                f"Passt OLLAMA_EMBED_MODEL zur konfigurierten Dimension in db.py?"
            )
        con.execute(
            "INSERT INTO doc_chunks VALUES (?, ?, ?, ?, ?::FLOAT[%d])" % EMBED_DIM,
            [i, doc_type, source, content, vector],
        )
    n = con.execute("SELECT count(*) FROM doc_chunks WHERE NOT starts_with(source, ?)",
                    [IMPORT_PREFIX]).fetchone()[0]
    con.close()
    return n


def retrieve(con: duckdb.DuckDBPyConnection, query: str, doc_type: str | None = None, k: int = 3,
             q_vec: list[float] | None = None):
    """Gibt die k aehnlichsten Chunks zur Anfrage zurueck (nach Kosinus-Distanz),
    optional gefiltert auf einen doc_type ('business_note' | 'schema_doc').
    q_vec: bereits berechnetes Query-Embedding (spart einen Ollama-Aufruf, wenn
    mehrfach mit derselben Frage gesucht wird)."""
    if q_vec is None:
        q_vec = llm.embed(query)
    where = f"WHERE doc_type = '{doc_type}'" if doc_type else ""
    rows = con.execute(
        f"""
        SELECT source, content, array_cosine_distance(embedding, ?::FLOAT[{EMBED_DIM}]) AS distance
        FROM doc_chunks
        {where}
        ORDER BY distance ASC
        LIMIT ?
        """,
        [q_vec, k],
    ).fetchall()
    return [{"source": r[0], "content": r[1], "distance": r[2]} for r in rows]


def fetch_sources(con: duckdb.DuckDBPyConnection, sources: list[str]):
    """Holt feste Chunks anhand ihres Titels (ohne Vektorsuche), in der angegebenen
    Reihenfolge. distance=None kennzeichnet 'fest zugeordnet' (kein Aehnlichkeitswert)."""
    placeholders = ", ".join("?" for _ in sources)
    rows = con.execute(
        f"SELECT source, content FROM doc_chunks WHERE source IN ({placeholders})", sources
    ).fetchall()
    by_src = {r[0]: r[1] for r in rows}
    return [{"source": s, "content": by_src[s], "distance": None} for s in sources if s in by_src]
