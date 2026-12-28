# Local RAG + Text-to-SQL on DuckDB

> Turn any SQL/CSV dataset into a conversational interface — **100% locally**, no cloud call, no API key, no data leaving the machine.

## The problem

Every "talk to your data" tool today sends your database schema and queries to OpenAI/Anthropic/Gemini. For teams in banking, health, defense, legal, or any RGPD/HIPAA-sensitive context, this is a non-starter.

Rewriting SQL ad hoc also exposes your DB to prompt-injection, DDL leaks, and arbitrary queries.

## What this skill does

Teaches your AI agent (Claude Code, Codex, Cursor...) how to set up and deploy a **fully local RAG + Text-to-SQL pipeline** on DuckDB in under 30 minutes:

- 🔒 **100% local inference** — Ollama with `qwen2.5` (LLM) and `qwen3-embedding` (semantic)
- 🧠 **RAG over your schema and docs** — vectors stored directly in DuckDB, no separate vector DB
- 🛡️ **Deterministic SQL guard** — only `SELECT` statements, only known tables, read-only connection
- 🔍 **Traceable answers** — the generated SQL and the RAG sources used are always shown
- ⚙️ **Instructor Mode.JSON** — strict constrained JSON decoding, no SQL fences or prose
- 📊 **Built-in evaluation** — 57-question benchmark suite with ground truth + injected anomalies + 7 robustness/security tests

## When to use

Install this skill when you want to:
- Build a POC for a corporate BI copilot that can't send data to third parties
- Query your own CSV/Parquet/DuckDB with natural language safely
- Learn the modern local-LLM stack (Ollama + Instructor + DuckDB cosine distance)
- Ship a compliance-friendly "talk to your data" demo in an afternoon

## What you get

- Complete `SKILL.md` playbook with step-by-step instructions
- Production-ready SQL security guard (tested against SQL injection)
- DuckDB native vector search patterns (no Pinecone/Qdrant needed)
- Docker Compose setup for Ollama + app stack
- Reference 57-question evaluation suite link

## Reference implementation

Full open-source reference: https://github.com/yugnormand/rag-text2sql-duckdb-local (MIT licensed)

## About the author

Built by [**Yug Normand Ngangue Fosso**](https://yugnormand.com) — Senior Full-Stack Developer & AI Engineer based in Bochum, Germany. Research focus on constrained generation, local LLMs, and enterprise-grade AI pipelines.

Also author of two books on Flutter (available on Amazon).

For custom consulting on local AI pipelines → contact@yugnormand.com
