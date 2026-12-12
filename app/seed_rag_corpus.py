"""
Embedded den RAG-Korpus (Geschaeftsnotizen + Schema-Dokumentation) und
schreibt ihn in die DuckDB-Tabelle doc_chunks. Setzt einen erreichbaren
Ollama-Dienst mit geladenem Embedding-Modell voraus (siehe llm.ensure_models).

Usage:
    python3 seed_rag_corpus.py
"""

import llm
import rag


def main():
    llm.ensure_models(on_status=print)
    n = rag.seed_corpus(on_status=print)
    print(f"OK: {n} Chunks in doc_chunks indiziert.")


if __name__ == "__main__":
    main()
