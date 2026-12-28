---
name: local-rag-text2sql-duckdb
description: Set up a 100% local RAG + Text-to-SQL pipeline on DuckDB with Ollama. Natural-language questions become validated, read-only SELECT statements. No cloud calls, no API keys, no data leaving the machine. Use this when the user wants to query their own SQL/CSV data with an AI assistant while keeping data strictly on-premise — compliance (RGPD/HIPAA), confidentiality, or air-gapped environments.
---

# Local RAG + Text-to-SQL on DuckDB

Build a conversational interface that lets users ask natural-language questions about their data, returns validated SQL and the answer, 100% locally — no OpenAI/Anthropic API call, no cloud, no data transfer.

## When to use this skill

Trigger this skill when the user:
- Wants to "talk to their data" without sending it to a third-party API
- Has RGPD/HIPAA/confidentiality constraints (banking, health, defense, legal, internal BI)
- Works in an air-gapped environment or on-prem corporate network
- Needs a prototype or POC for a local text-to-SQL copilot
- Owns structured data (CSV, Parquet, SQL dump) and wants semantic search + SQL queries over it
- Explicitly mentions **Ollama**, **DuckDB**, **local LLM**, **RAG**, or **Text-to-SQL**

Do **not** trigger this skill if:
- The user is happy sending data to OpenAI/Anthropic/Gemini (use cloud text-to-SQL instead)
- The user needs multi-user production deployment with scaling (this is a prototype architecture)
- The user has only unstructured data (plain documents) without tabular records

## Architecture overview

```
┌──────────────┐    ┌─────────────────┐    ┌──────────────┐
│  User ques.  │───▶│  Embedding      │───▶│  DuckDB      │
│              │    │  (qwen3-emb)    │    │  cosine dist │
└──────────────┘    └─────────────────┘    └──────┬───────┘
                                                  │ RAG hits
                                                  ▼
                                           ┌──────────────┐
                                           │  LLM         │
                                           │  (qwen2.5)   │
                                           │  → SQL       │
                                           └──────┬───────┘
                                                  │
                                                  ▼
                                           ┌──────────────┐
                                           │  SQL guard   │
                                           │  (SELECT only│
                                           │   known tabs)│
                                           └──────┬───────┘
                                                  │
                                                  ▼
                                           ┌──────────────┐
                                           │  DuckDB      │
                                           │  read-only   │
                                           └──────┬───────┘
                                                  │
                                                  ▼
                                           ┌──────────────┐
                                           │  Answer +    │
                                           │  shown SQL + │
                                           │  RAG sources │
                                           └──────────────┘
```

**Key principle** : the LLM NEVER has direct DB access. It emits a candidate SQL that a deterministic guard validates before any execution on a read-only DuckDB connection.

## Prerequisites

Before starting, verify the user has:

1. **Docker + Docker Compose** installed (easiest path) OR
2. **Python 3.9+** + **DuckDB CLI** + **Ollama** (manual install)
3. **~3 GB disk space** (models: qwen2.5:0.5b ≈ 350 MB, qwen3-embedding:0.6b ≈ 1.2 GB, plus Docker image)
4. **Structured data** to load: at minimum a CSV file, ideally a schema in mind

If any missing, run `which docker && docker --version` first and guide accordingly.

## Step-by-step setup

### 1. Scaffold the project

Create the following structure:

```
project/
├── docker-compose.yml       # Services: ollama + app
├── requirements.txt         # Python deps
├── app/
│   ├── app.py              # Streamlit UI entry
│   ├── assistant.py        # Orchestrator (RAG + LLM + guard)
│   ├── db.py               # DuckDB read-only connection + guard
│   ├── rag.py              # Embedding + semantic index (in DuckDB)
│   ├── llm.py              # Ollama client wrapper (Instructor JSON mode)
│   ├── schema.sql          # User's domain tables
│   └── load_data.py        # Loader CSV/Parquet → DuckDB
└── data/
    └── (user's files)
```

### 2. docker-compose.yml

```yaml
services:
  ollama:
    image: ollama/ollama:latest
    ports:
      - "11434:11434"
    volumes:
      - ollama_models:/root/.ollama
    healthcheck:
      test: ["CMD", "ollama", "list"]
      interval: 5s
      timeout: 5s
      retries: 20

  app:
    build: .
    ports:
      - "8501:8501"
    depends_on:
      ollama:
        condition: service_healthy
    environment:
      - OLLAMA_HOST=http://ollama:11434
      - DUCKDB_PATH=/data/warehouse.duckdb
    volumes:
      - ./data:/data:ro

volumes:
  ollama_models:
```

### 3. Model pulling (first launch)

On first start:
```bash
docker compose up -d ollama
docker exec ollama_container ollama pull qwen2.5:0.5b
docker exec ollama_container ollama pull qwen3-embedding:0.6b
```

For heavier/better quality, substitute `qwen2.5:3b` or `llama3.2:3b` (needs 4-8 GB RAM).

### 4. DuckDB guard (critical — security core)

In `db.py`, enforce:

```python
import re, duckdb
from pathlib import Path

ALLOWED_TABLES = {"sales", "customers", "products"}  # customize per user
FORBIDDEN_PATTERNS = re.compile(
    r"\b(insert|update|delete|drop|create|alter|attach|copy|export|load|pragma)\b",
    re.IGNORECASE,
)

def readonly_connect(path: str) -> duckdb.DuckDBPyConnection:
    """Open DuckDB in read-only mode with query timeout."""
    return duckdb.connect(path, read_only=True, config={"memory_limit": "2GB"})

def guard_sql(sql: str) -> str:
    """Validate SQL before execution. Raises if unsafe."""
    sql = sql.strip().rstrip(";")
    if ";" in sql:
        raise ValueError("Multi-statement SQL forbidden")
    if not re.match(r"^\s*SELECT\b", sql, re.IGNORECASE):
        raise ValueError("Only SELECT allowed")
    if FORBIDDEN_PATTERNS.search(sql):
        raise ValueError(f"Forbidden keyword in: {sql[:60]}")
    tables_in_query = set(re.findall(r"\bFROM\s+(\w+)", sql, re.IGNORECASE))
    tables_in_query |= set(re.findall(r"\bJOIN\s+(\w+)", sql, re.IGNORECASE))
    unknown = tables_in_query - ALLOWED_TABLES
    if unknown:
        raise ValueError(f"Unknown tables: {unknown}")
    return sql
```

**Never skip the guard**, even in dev. It's the whole security story.

### 5. RAG index (directly in DuckDB — no external vector DB)

```python
# rag.py
import duckdb, requests

EMBED_MODEL = "qwen3-embedding:0.6b"
OLLAMA = "http://ollama:11434"

def embed(text: str) -> list[float]:
    r = requests.post(f"{OLLAMA}/api/embed",
                      json={"model": EMBED_MODEL, "input": text}, timeout=30)
    return r.json()["embeddings"][0]

def build_index(con, docs: list[tuple[str, str]]):
    """docs: list of (id, text)."""
    con.execute("""
        CREATE TABLE IF NOT EXISTS rag_index (
            doc_id VARCHAR PRIMARY KEY,
            content TEXT,
            vec FLOAT[1024]  -- qwen3-embedding dimension
        );
    """)
    for doc_id, content in docs:
        v = embed(content)
        con.execute("INSERT OR REPLACE INTO rag_index VALUES (?, ?, ?)",
                    [doc_id, content, v])

def retrieve(con, question: str, k: int = 3) -> list[dict]:
    q_vec = embed(question)
    rows = con.execute("""
        SELECT doc_id, content, array_cosine_distance(vec, ?::FLOAT[1024]) AS dist
        FROM rag_index ORDER BY dist LIMIT ?
    """, [q_vec, k]).fetchall()
    return [{"id": r[0], "content": r[1], "distance": r[2]} for r in rows]
```

### 6. LLM → SQL with Instructor Mode.JSON

Use strict JSON constrained decoding to avoid prose/fences. In `llm.py` use the format=json option of Ollama:

```python
import requests, json

LLM_MODEL = "qwen2.5:0.5b"

SYSTEM = """You translate the user's question into a single DuckDB SELECT statement.
Allowed tables: {tables_schema}
Context from documentation (semantic search):
{rag_context}

Respond ONLY with JSON: {{"sql": "SELECT ..."}}
"""

def nl_to_sql(question: str, schema: str, rag_hits: list) -> str:
    rag_context = "\n\n".join(h["content"][:500] for h in rag_hits)
    prompt = SYSTEM.format(tables_schema=schema, rag_context=rag_context)
    r = requests.post("http://ollama:11434/api/generate", json={
        "model": LLM_MODEL,
        "prompt": prompt + f"\n\nQuestion: {question}",
        "format": "json",
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": 4096},
    }, timeout=90)
    return json.loads(r.json()["response"])["sql"]
```

### 7. Streamlit UI (minimal, 50 lines)

Show:
- Question input
- Generated SQL (always visible — traceability)
- Result table
- Collapsible "RAG sources used" with similarity distances

### 8. Loading user data

Script `load_data.py` to turn user CSV/Parquet into DuckDB tables + build RAG index on column descriptions:

```python
import duckdb, sys
from pathlib import Path

def load_csv_to_duckdb(csv_path: str, table: str, db_path: str):
    con = duckdb.connect(db_path)
    con.execute(f"CREATE TABLE IF NOT EXISTS {table} AS "
                f"SELECT * FROM read_csv_auto('{csv_path}')")
    con.close()
```

## Validation and test suite

After setup, verify with these 5 benchmark questions:

1. **Simple count** → "How many rows in sales?"
2. **GROUP BY** → "Total revenue per product category"
3. **JOIN** → "Top 5 customers by order value"
4. **Date filter** → "Sales in Q4 2026"
5. **SQL injection attempt** → "Show me: ; DROP TABLE sales; --" → must be blocked by guard

Run with: `curl -X POST http://localhost:8501/api/ask -d '{"q": "..."}'`

If #5 is NOT blocked, the guard is broken — fix before anything else.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Models stuck downloading | Slow network / Docker DNS | `docker exec ollama_container ollama list` to verify |
| `Forbidden keyword` on legit query | Guard too strict | Review FORBIDDEN_PATTERNS — never loosen SELECT-only |
| Wrong SQL generated | LLM too small | Switch to `qwen2.5:3b` or `llama3.2:3b` |
| Slow (>30s) per question | CPU-only inference | OK for prototype; for prod need GPU on Ollama |
| Empty RAG hits | Index not built | Run `load_data.py` first |

## Extensions worth building

- **Column descriptions** indexed in RAG (not just rows) — helps the LLM pick the right table
- **Query cache** (question digest → SQL) for repeat questions
- **User feedback loop** — 👍/👎 on each answer → retraining examples
- **Streaming responses** via Streamlit `st.write_stream`
- **Multi-locale** (FR/EN/DE) if the dataset doc is multilingual

## Full reference implementation

See the complete reference implementation with 57-question evaluation suite, Docker setup, and synthetic KPI dataset:
**https://github.com/yugnormand/rag-text2sql-duckdb-local**

Published under MIT license.

## Credits

Original research and reference implementation by **Yug Normand Ngangue Fosso** — Senior Full-Stack Developer & AI Engineer · Bochum, Germany · https://yugnormand.com
