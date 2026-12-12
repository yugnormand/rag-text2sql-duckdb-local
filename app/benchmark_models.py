"""
Benchmark: vergleicht Ollama-Modelle bei Geschwindigkeit und Korrektheit.

Beispiele (im Projektordner app/, Ollama muss laufen):
    python3 benchmark_models.py --models llama3.2 llama3.2:1b mistral
    python3 benchmark_models.py --models llama3.2 mistral --sql-model llama3.2:1b --runs 3 --pull
    python3 benchmark_models.py --models llama3.2 --questions 1 2 3

Je Modell: Warm-up (nicht mitgemessen), dann jede Testfrage `--runs`-mal durch die
komplette Pipeline (assistant.answer_question). Korrektheit wird gegen Referenzwerte
geprueft, die zur Laufzeit direkt aus der Datenbank berechnet werden (kein fest
einprogrammierter Wert). Ausgabe: Tabelle in der Konsole, benchmark_results.csv und
benchmark_results.md im Ordner data/.
"""
from __future__ import annotations

import argparse
import re
import statistics
import time
from pathlib import Path

import db
import llm

OUT_DIR = Path(__file__).resolve().parent.parent / "data"


def parse_numbers(text: str) -> list[float]:
    """Alle Zahlen aus einem deutschen/englischen Text ('21.461.329', '10,6', '2.2 Mio')."""
    nums = []
    for tok in re.findall(r"\d[\d.,\s]*\d|\d", text.replace(" ", " ")):
        t = tok.strip().replace(" ", "")
        if not t:
            continue
        if "," in t and "." in t:
            t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
        elif "," in t:
            last = t.split(",")[-1]
            t = t.replace(",", ".") if (t.count(",") == 1 and len(last) != 3) else t.replace(",", "")
        elif t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[-1]) == 3 and len(t.split(".")[0]) <= 3):
            t = t.replace(".", "")
        try:
            nums.append(float(t))
        except ValueError:
            pass
    return nums


def has_number(text: str, target: float, rel_tol: float = 0.01) -> bool:
    cands = parse_numbers(text)
    scaled = [c * 1_000_000 for c in cands] + [c * 1_000 for c in cands] + cands
    return any(abs(c - target) <= max(abs(target) * rel_tol, 0.5) for c in scaled)


def build_questions(con) -> list[dict]:
    q = []
    rev = con.execute("SELECT SUM(revenue) FROM kpi WHERE EXTRACT(YEAR FROM date) = 2025").fetchone()[0]
    q.append({"id": 1, "q": "Wie hoch war der Gesamtumsatz im Jahr 2025?", "kind": "number", "ref": float(rev),
              "label": f"kpi Umsatz 2025 = {rev:,.0f}"})
    vol = con.execute("SELECT SUM(quantity * negotiated_price) FROM procurement "
                      "WHERE EXTRACT(YEAR FROM order_date) = 2023").fetchone()[0]
    q.append({"id": 2, "q": "Wie hoch war das Beschaffungsvolumen im Jahr 2023?", "kind": "number", "ref": float(vol),
              "label": f"procurement Volumen 2023 = {vol:,.0f}"})
    canc = con.execute("SELECT COUNT(*) FROM procurement WHERE order_status = 'Cancelled' "
                       "AND EXTRACT(YEAR FROM order_date) = 2022").fetchone()[0]
    q.append({"id": 3, "q": "Wie viele Bestellungen wurden im Jahr 2022 storniert?", "kind": "number",
              "ref": float(canc), "label": f"stornierte Bestellungen 2022 = {canc}", "tol": 0.0})
    q.append({"id": 4, "q": "Warum ist der Umsatz in der Region Sued seit Maerz 2025 gesunken?", "kind": "keywords",
              "ref": ["süd", "sued"], "label": "kpi Warum-Frage nennt die Region Süd"})
    q.append({"id": 5, "q": "Warum ist die Lieferzeit 2023 gestiegen?", "kind": "premise",
              "ref": None, "label": "Prämissen-Check: Lieferzeit hat sich nicht erhöht (≈ −0,2 %)"})
    return q


def check(item: dict, answer: str) -> bool:
    a = answer.lower()
    if item["kind"] == "number":
        return has_number(answer, item["ref"], item.get("tol", 0.01))
    if item["kind"] == "keywords":
        return any(k in a for k in item["ref"])
    if item["kind"] == "premise":
        neg = ("nicht gestiegen", "kaum", "unveraendert", "unverändert", "gesunken", "leicht gesunken",
               "keine veraenderung", "keine veränderung", "stabil", "−0", "-0", "0,2", "10,8", "10.8")
        return any(n in a for n in neg)
    return False


def run(models: list[str], sql_model: str | None, runs: int, qids: list[int] | None, pull: bool) -> list[dict]:
    import assistant

    con = db.get_connection(read_only=True)
    try:
        items = build_questions(con)
    finally:
        con.close()
    if qids:
        items = [i for i in items if i["id"] in qids]
    rows = []
    for model in models:
        llm.CHAT_MODEL = model
        llm.SQL_MODEL = sql_model or model
        print(f"\n=== {model} (SQL: {llm.SQL_MODEL}) ===")
        try:
            if pull:
                for m in dict.fromkeys((llm.CHAT_MODEL, llm.SQL_MODEL, llm.EMBED_MODEL)):
                    llm.pull_model(m, on_progress=lambda s: None)
            warm = llm.warmup()
            print("  Warm-up:", warm)
        except Exception as e:
            print("  Modell nicht verfuegbar:", e)
            continue
        for it in items:
            times, oks, last = [], [], ""
            for _ in range(runs):
                t0 = time.perf_counter()
                try:
                    res = assistant.answer_question(it["q"])
                    last = res.answer or (res.clarification or {}).get("message", "")
                    ok = check(it, last)
                except Exception as e:
                    last, ok = f"FEHLER: {e}", False
                times.append(time.perf_counter() - t0)
                oks.append(ok)
            med = statistics.median(times)
            print(f"  Q{it['id']}: {med:6.1f} s  korrekt {sum(oks)}/{runs}  — {it['label']}")
            rows.append({"model": model, "sql_model": llm.SQL_MODEL, "qid": it["id"], "question": it["q"],
                         "reference": it["label"], "median_s": round(med, 1), "min_s": round(min(times), 1),
                         "max_s": round(max(times), 1), "correct": sum(oks), "runs": runs,
                         "last_answer": last.replace("\n", " ")[:300]})
    return rows


def write_outputs(rows: list[dict]) -> None:
    import csv

    if not rows:
        print("Keine Ergebnisse.")
        return
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(OUT_DIR / "benchmark_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    lines = ["| Modell | SQL-Modell | Frage | Median (s) | Korrekt | Referenz |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['model']} | {r['sql_model']} | Q{r['qid']} | {r['median_s']} | "
                     f"{r['correct']}/{r['runs']} | {r['reference']} |")
    by_model: dict = {}
    for r in rows:
        by_model.setdefault((r["model"], r["sql_model"]), []).append(r)
    lines += ["", "| Modell | SQL-Modell | Ø Median (s) | Korrekt gesamt |", "|---|---|---|---|"]
    for (m, s), rs in by_model.items():
        lines.append(f"| {m} | {s} | {statistics.mean(x['median_s'] for x in rs):.1f} | "
                     f"{sum(x['correct'] for x in rs)}/{sum(x['runs'] for x in rs)} |")
    (OUT_DIR / "benchmark_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    print(f"\nGespeichert: {OUT_DIR / 'benchmark_results.csv'} und benchmark_results.md")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", nargs="+", default=[llm.CHAT_MODEL], help="Antwort-Modelle (Ollama-Namen)")
    ap.add_argument("--sql-model", default=None, help="optional: anderes (kleineres) Modell fuer die SQL-Erzeugung")
    ap.add_argument("--runs", type=int, default=2, help="Wiederholungen je Frage")
    ap.add_argument("--questions", nargs="*", type=int, help="nur diese Frage-IDs (1-5)")
    ap.add_argument("--pull", action="store_true", help="fehlende Modelle vorher laden")
    a = ap.parse_args()
    write_outputs(run(a.models, a.sql_model, a.runs, a.questions, a.pull))


if __name__ == "__main__":
    main()
