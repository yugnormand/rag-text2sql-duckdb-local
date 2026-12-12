"""
KI-Assistent: orchestriert RAG-Retrieval + Text-zu-SQL + Antwortsynthese.

Pipeline fuer eine Frage in natuerlicher Sprache:
  1. Vektorsuche in doc_chunks: passende Schema-Dokumentation (fuer die
     SQL-Generierung). Anhand der gefundenen Schema-Docs wird erkannt, ob
     sich die Frage auf `kpi` (synthetisch, mit Ground Truth) oder
     `procurement` (real, ohne bekannte Ursachen) bezieht.
  2. Nur bei `kpi`-Fragen: zusaetzliche Vektorsuche nach passenden
     Geschaeftsnotizen (fuer die Begruendung). Bei `procurement`-Fragen
     werden bewusst KEINE Geschaeftsnotizen herangezogen, da diese sich nur
     auf die synthetischen Szenarien beziehen.
  3. LLM generiert eine einzelne, schreibgeschuetzte DuckDB-SELECT-Abfrage
     auf der jeweils relevanten Tabelle.
  4. Die Abfrage wird sicherheitsgeprueft (nur SELECT, nur `kpi` oder
     `procurement`) und auf einer read-only-Verbindung ausgefuehrt.
  5. LLM formuliert aus Abfrageergebnis + ggf. Geschaeftsnotizen eine Antwort
     in natuerlicher Sprache.

Importierte Tabellen (CSV/Excel, siehe custom_tables.py): Die Zieltabelle wird
ueber die Auswahl "Datenquelle" in der Oberflaeche, die Nennung des Tabellennamens
in der Frage oder den RAG-Treffer der automatisch erzeugten Schema-Doc bestimmt.
Dort gibt es keine Geschaeftsnotizen und keine Treiberanalyse.

Sonderfall "Warum"-Fragen auf `procurement`: Obwohl dort keine externen
Geschaeftsnotizen existieren, lassen sich Veraenderungen aus den Daten selbst
erklaeren (Volumen = Menge x Preis, Beitrag einzelner Lieferanten,
Korrelationen). Statt einer einzelnen LLM-generierten Abfrage berechnet dann
driver_analysis.py (deterministisch, per SQL) eine Treiberanalyse; das LLM
formuliert die Antwort und bewertet, ob ein Zusammenhang plausibel kausal ist
oder nur eine Korrelation.

Das Ergebnis enthaelt zusaetzlich die generierte SQL-Abfrage und die
verwendeten Quellen — wichtig fuer Nachvollziehbarkeit und Zuverlaessigkeit.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from db import get_connection
import custom_tables
import driver_analysis
import llm
import rag

SQL_SYSTEM_PROMPT = """Du bist ein SQL-Generator fuer DuckDB. Du bekommst eine Frage in \
natuerlicher Sprache und Dokumentation zu genau einer Tabelle (entweder `kpi` mit \
synthetischen Kennzahlen oder `procurement` mit realen Beschaffungsdaten). Erzeuge GENAU EINE \
einzelne SELECT-Abfrage auf GENAU DER Tabelle, die in der Dokumentation beschrieben ist und die \
die Frage beantworten hilft (z. B. Summen, Zeitreihen oder Vergleiche vor/nach einem Datum). \
Gib AUSSCHLIESSLICH die rohe SQL-Abfrage zurueck, ohne Erklaerung, ohne Markdown-Codeblock, \
ohne Semikolon am Ende.

Wichtig bei Datumsfiltern: Die Spalte `date` (Tabelle kpi) bzw. `order_date`/`delivery_date` \
(Tabelle procurement) haben den Typ DATE. Filtere ein Jahr NIEMALS durch Vergleich mit einer \
Zahl oder einem String (z. B. `date = 2025` oder `date LIKE '2025%'` sind FALSCH und liefern \
KEIN Ergebnis). Verwende stattdessen `EXTRACT(YEAR FROM date) = 2025` oder einen Bereich mit \
DATE-Literalen, z. B. `date >= DATE '2025-01-01' AND date < DATE '2026-01-01'`.

Beispiel: Frage "Wie hoch war der Gesamtumsatz im Jahr 2025?" -> \
SELECT SUM(revenue) FROM kpi WHERE EXTRACT(YEAR FROM date) = 2025

Die Tabelle procurement hat KEINE Umsatzspalte. Fragen nach Umsatz oder Volumen zu procurement \
werden als Beschaffungsvolumen berechnet: SUM(quantity * negotiated_price).
Beispiel: Frage "Wie hoch war das Beschaffungsvolumen im Jahr 2022?" -> \
SELECT SUM(quantity * negotiated_price) FROM procurement WHERE EXTRACT(YEAR FROM order_date) = 2022"""

ANSWER_SYSTEM_PROMPT = """Du bist ein Analyseassistent fuer betriebliche Kennzahlen. Du \
bekommst eine Nutzerfrage, das Ergebnis einer SQL-Abfrage sowie ggf. relevante interne \
Geschaeftsnotizen. Formuliere eine praezise, auf Deutsch verfasste Antwort (3-5 Saetze): nenne \
die relevanten Zahlen UND, falls eine Geschaeftsnotiz eine plausible Ursache nennt UND \
tatsaechlich zur Frage passt, diese Ursache. Erfinde keine Zahlen, die nicht im Abfrageergebnis \
stehen, und erfinde keine Ursache ohne Beleg in den Geschaeftsnotizen. Liegt keine passende \
Geschaeftsnotiz vor, beschraenke dich ausschliesslich auf die Zahlen aus der Abfrage. Wenn die \
Notizen auf ein normales saisonales Muster hinweisen (kein Sonderereignis), weise explizit \
darauf hin."""

DRIVER_ANSWER_SYSTEM_PROMPT = """Du bist ein Analyseassistent fuer betriebliche Kennzahlen. Du \
bekommst eine Nutzerfrage und eine aus der Datenbank berechnete Vergleichsanalyse \
(Zeitraumvergleich, Zerlegung in Mengen- und Preiseffekt, Beitraege einzelner Gruppen, \
Korrelationen). Es liegen KEINE externen Informationen ueber Ereignisse oder Marktbedingungen vor. \
Antworte auf Deutsch in 5 bis 8 Saetzen:
1. Pruefe zuerst, ob die Annahme der Frage (z. B. "gesunken") zu den Zahlen passt. Wenn nicht, \
sage das ausdruecklich (z. B. "Das Volumen ist nicht gesunken, sondern gestiegen") und erklaere \
dann die tatsaechliche Veraenderung.
2. Nenne die Veraenderung und die wichtigsten Treiber mit Zahlen aus der Analyse: zuerst Mengen- \
gegenueber Preiseffekt, dann die Gruppen (Lieferant, Warengruppe, Status) mit dem groessten Beitrag.
3. Nenne hoechstens ein bis zwei auffaellige Korrelationen und bewerte, ob der Zusammenhang \
plausibel kausal sein kann (z. B. mehr bestellte Einheiten -> mehr defekte Einheiten) oder eher \
eine Korrelation ohne erkennbaren Kausalzusammenhang bzw. Zufall bei kleiner Stichprobe ist. \
Eine schwache Korrelation (|r| unter 0,3) ist kein Treiber.
4. Formuliere Ursachen als Hypothesen aus den Daten ("die Daten legen nahe"), nie als gesicherte \
Tatsache, und erfinde keine Ereignisse oder Gruende ausserhalb der Analyse.
5. Weise auf Einschraenkungen hin (kleine Stichprobe, Teiljahr), wenn in den Hinweisen genannt.
Erfinde keine Zahlen, die nicht in der Analyse stehen."""

CUSTOM_SQL_NOTE = (
    "\n\nDie Dokumentation beschreibt eine vom Nutzer importierte Tabelle. Verwende exakt deren "
    "Tabellen- und Spaltennamen und die dort genannten Textwerte in exakter Schreibweise. Fuer "
    "Textvergleiche ohne Beachtung der Gross-/Kleinschreibung nutze ILIKE."
)

# Dateizugriff aus SQL (DuckDB kann Dateien lesen) ist fuer generierte Abfragen verboten —
# zusaetzlich zur gesperrten Verbindung (db.get_connection(sandboxed=True)).
FILE_ACCESS_SQL = re.compile(
    r"\b(read_\w+|glob|parquet_scan|csv_scan|json_scan|sniff_csv|duckdb_\w+|pragma_\w+|getenv"
    r"|current_setting|query_table|load|install)\s*\(|\bFROM\s+'|\bFROM\s+\"[^\"]*[/\\.]",
    re.IGNORECASE,
)

FORBIDDEN_SQL = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|COPY|PRAGMA|CALL|EXPORT|IMPORT)\b",
    re.IGNORECASE,
)

ALLOWED_TABLES = ("kpi", "procurement")

# Zeitraeume der Tabellen (Kalenderjahre) — fuer die Tabellenwahl anhand von
# Jahreszahlen in der Frage und fuer den automatischen Tabellenwechsel.
KPI_YEARS = {2024, 2025}
PROC_YEARS = {2022, 2023, 2024}

# Feste Schema-Doc-Sets je Tabelle (Quellen-Titel aus schema_docs.py).
TABLE_DOCS = {
    "kpi": [
        "Schema — Tabelle kpi (Uebersicht)",
        "Schema — Werte der Spalte region",
        "Schema — Werte der Spalte category",
        "Schema — Zeitraum der Daten",
    ],
    "procurement": [
        "Schema — Tabelle procurement (Uebersicht)",
        "Schema — Werte der Spalten in procurement",
        "Hinweis — procurement ist ein realer Datensatz ohne bekannte Ursachen",
        "Hinweis — Umsatz/Volumen in procurement",
    ],
}

PROCUREMENT_ANSWER_NOTE = (
    "\n\nHinweis: Die Tabelle procurement enthaelt Einkaufsdaten (Beschaffungsausgaben), "
    "keinen Verkaufsumsatz. Bezeichne die Zahl entsprechend als Beschaffungsvolumen bzw. "
    "Ausgaben (in USD), nicht als Umsatz."
)


@dataclass
class AssistantAnswer:
    answer: str
    sql: str | None
    sql_result_preview: str
    sources: list[dict] = field(default_factory=list)
    warning: str | None = None
    timings: dict = field(default_factory=dict)  # Sekunden je Pipeline-Schritt
    table: str | None = None  # Zieltabelle (kpi | procurement | Name einer importierten Tabelle)
    periods: tuple | None = None  # (Basisjahr, Vergleichsjahr) bei einer Treiberanalyse
    # Rueckfrage statt Antwort: {"message": str, "options": [{"label": str, "question": str}]}
    clarification: dict | None = None


def _clean_sql(raw: str) -> str:
    sql = raw.strip()
    sql = re.sub(r"^```(?:sql)?", "", sql).strip()
    sql = re.sub(r"```$", "", sql).strip()
    sql = sql.rstrip(";").strip()
    return sql


def _validate_sql(sql: str, extra_tables: tuple | list = ()) -> None:
    if not re.match(r"(?is)^\s*SELECT\b", sql):
        raise ValueError("Generierte Abfrage ist kein SELECT — abgelehnt.")
    if ";" in sql:
        raise ValueError("Mehrere Anweisungen sind nicht erlaubt.")
    if FORBIDDEN_SQL.search(sql):
        raise ValueError("Generierte Abfrage enthaelt nicht erlaubte Schluesselwoerter.")
    if FILE_ACCESS_SQL.search(sql):
        raise ValueError("Generierte Abfrage versucht auf Dateien oder Systemfunktionen zuzugreifen — abgelehnt.")
    if not any(t in sql.lower() for t in (*ALLOWED_TABLES, *extra_tables)):
        raise ValueError(
            "Generierte Abfrage bezieht sich auf keine erlaubte Tabelle (kpi, procurement oder eine "
            "importierte Tabelle)."
        )


# Themen-Stichwoerter (Wortanfaenge, kleingeschrieben) zur Zuordnung einer Frage
# zu einer Tabelle. Bewusst einfach und nachvollziehbar (regelbasiert).
KPI_TERMS = (
    "umsatz", "revenue", "gewinn", "profit", "region", "nord", "sued", "süd", "ost", "west",
    "hardware", "software", "consulting", "zubehoer", "zubehör", "stueckkosten", "stückkosten",
    "wettbewerb", "saison", "kosten",
)
PROC_TERMS = (
    "lieferant", "supplier", "lieferzeit", "liefer", "defekt", "fehlerquote", "compliance",
    "einsparung", "verhandl", "beschaffung", "einkauf", "warengruppe", "alpha_inc",
    "beta_supplies", "gamma_co", "delta_logistics", "epsilon_group", "office", "mro",
    "packaging", "raw", "electronics", "order_status", "po_id",
)
CAUSAL_TERMS = ("warum", "weshalb", "wieso", "ursache", "grund", "gesunken", "gestiegen",
                "eingebrochen", "rueckgang", "rückgang", "anstieg")
AMBIGUOUS_TERMS = ("bestell", "auftrag")  # kommen in kpi (orders) UND procurement vor
REVENUE_TERMS = ("umsatz", "revenue", "volumen", "ausgaben")


def _words(question: str) -> list[str]:
    return re.findall(r"[\wäöüß]+", question.lower())


def _has(words: list[str], terms) -> bool:
    # Kurze Stichwoerter (<= 5 Zeichen) nur als Wortanfang (sonst Fehltreffer wie
    # 'ost' in 'kosten'); laengere auch mitten im Wort, damit Komposita
    # ('Gesamtumsatz', 'Beschaffungsvolumen') erkannt werden.
    return any((w.startswith(t) if len(t) <= 5 else t in w) for w in words for t in terms)


def _years_in(question: str) -> set[int]:
    return {int(y) for y in re.findall(r"\b(20\d{2})\b", question)}


def _topic(question: str) -> str | None:
    """'kpi' | 'procurement' | None — anhand eindeutiger Stichwoerter."""
    w = _words(question)
    k, p = _has(w, KPI_TERMS), _has(w, PROC_TERMS)
    if k and not p:
        return "kpi"
    if p and not k:
        return "procurement"
    return None


def _table_hint(question: str) -> str | None:
    m = re.search(r"tabelle\s+(kpi|procurement)", question.lower())
    return m.group(1) if m else None


def _check_clarification(question: str) -> dict | None:
    """Erkennt Fragen, die ohne Rueckfrage in die falsche Richtung laufen wuerden:
    (a) das Thema passt zu einer Tabelle, das Jahr aber nur zur anderen
        (z. B. 'Umsatz 2022': kpi deckt nur 2024-2025 ab, procurement hat keinen Umsatz),
    (b) die Frage kann sich auf beide Tabellen beziehen (z. B. 'Bestellungen insgesamt').
    Rueckgabe: {'message', 'options'} oder None, wenn die Frage eindeutig ist."""
    if _table_hint(question):
        return None
    years = _years_in(question)
    topic = _topic(question)
    w = _words(question)

    if topic == "kpi" and years and not (years & KPI_YEARS):
        y = sorted(years)[0]
        opts = [
            {"label": f"{q} statt {y}", "question": question.replace(str(y), str(q)) + " (Tabelle kpi)"}
            for q in sorted(KPI_YEARS)
        ]
        proc_note = ""
        if _has(w, REVENUE_TERMS) and years & PROC_YEARS:
            opts.insert(0, {
                "label": f"Beschaffungsvolumen {y} (Einkaufsdaten)",
                "question": f"Wie hoch war das Beschaffungsvolumen im Jahr {y}? (Tabelle procurement)",
            })
            proc_note = (f" Fuer {y} gibt es nur Einkaufsdaten (Tabelle procurement, 2022–2024) — "
                         "dort existiert kein Umsatz, aber das Beschaffungsvolumen.")
        return {
            "message": (f"Zu {y} liegen keine Unternehmenskennzahlen vor: Die Tabelle kpi "
                        f"(Umsatz, Gewinn, Kosten, Bestellungen) deckt nur 2024–2025 ab.{proc_note} "
                        "Was moechtest du wissen?"),
            "options": opts,
        }

    if topic == "procurement" and years and not (years & PROC_YEARS):
        y = sorted(years)[0]
        opts = [
            {"label": f"{q} statt {y}", "question": question.replace(str(y), str(q)) + " (Tabelle procurement)"}
            for q in sorted(PROC_YEARS)
        ]
        opts.append({
            "label": f"Unternehmenskennzahlen {y} (Umsatz)",
            "question": f"Wie hoch war der Gesamtumsatz im Jahr {y}? (Tabelle kpi)",
        } if years & KPI_YEARS else {
            "label": "Frage ohne Jahresangabe",
            "question": re.sub(r"\s*\b" + str(y) + r"\b", "", question) + " (Tabelle procurement)",
        })
        return {
            "message": (f"Die Beschaffungsdaten (Tabelle procurement) decken nur 2022–2024 ab, "
                        f"zu {y} gibt es dort keine Eintraege. Was moechtest du wissen?"),
            "options": opts,
        }

    # (b) Mehrdeutiges Thema ohne entscheidendes Jahr; Warum-Fragen gehen an kpi
    # (nur dort gibt es dokumentierte Ursachen).
    decisive_year = bool(years & KPI_YEARS) != bool(years & PROC_YEARS)
    if (topic is None and _has(w, AMBIGUOUS_TERMS) and not decisive_year
            and not _has(w, CAUSAL_TERMS)):
        return {
            "message": ("Diese Frage kann sich auf zwei Datenquellen beziehen: die synthetischen "
                        "Unternehmenskennzahlen (Tabelle kpi, 2024–2025) oder die realen "
                        "Beschaffungsdaten (Tabelle procurement, 2022–2024). Welche meinst du?"),
            "options": [
                {"label": "Unternehmenskennzahlen (kpi)", "question": question + " (Tabelle kpi)"},
                {"label": "Beschaffungsdaten (procurement)", "question": question + " (Tabelle procurement)"},
            ],
        }
    return None


def _detect_table(question: str, schema_ctx: list[dict]) -> tuple[str, str]:
    """Bestimmt die Zieltabelle. Prioritaet: ausdruecklicher Tabellenhinweis in der
    Frage > eindeutiges Thema (Stichwoerter) > Jahreszahl, die nur in einer Tabelle
    vorkommt (kpi: 2024-2025, procurement: 2022-2024) > per RAG gefundene Schema-Doc.
    Rueckgabe: (Tabelle, Begruendung 'hint' | 'topic' | 'year' | 'rag')."""
    hint = _table_hint(question)
    if hint:
        return hint, "hint"
    topic = _topic(question)
    if topic:
        return topic, "topic"
    years = _years_in(question)
    in_kpi, in_proc = bool(years & KPI_YEARS), bool(years & PROC_YEARS)
    if in_proc and not in_kpi:
        return "procurement", "year"
    if in_kpi and not in_proc:
        return "kpi", "year"
    if _has(_words(question), CAUSAL_TERMS):
        return "kpi", "topic"  # Ursachen sind nur fuer kpi dokumentiert
    sources = " ".join(c["source"] for c in schema_ctx).lower()
    if "procurement" in sources and "kpi" not in sources:
        return "procurement", "rag"
    return "kpi", "rag"


def _is_empty(df) -> bool:
    return df.empty or bool(df.isna().all().all())


def _business_notes(table: str, question: str, q_vec) -> list[dict]:
    # procurement: keine Notizen (realer Datensatz ohne dokumentierte Ursachen).
    if table == "procurement":
        return []
    con = get_connection()
    try:
        return rag.retrieve(con, question, doc_type="business_note", k=2, q_vec=q_vec)
    finally:
        con.close()


def _attempt(question: str, schema_ctx: list[dict], timings: dict, tag: str = "",
             extra_tables: tuple | list = (), system_prompt: str = SQL_SYSTEM_PROMPT):
    """Ein Durchlauf: SQL generieren, validieren, ausfuehren. Wirft bei Fehlern."""
    schema_text = "\n\n".join(c["content"] for c in schema_ctx)
    sql_prompt = f"Tabellendokumentation:\n{schema_text}\n\nFrage: {question}"
    t = time.perf_counter()
    raw_sql = llm.chat(system_prompt, sql_prompt, max_tokens=250, model=llm.SQL_MODEL)
    timings["SQL-Generierung (LLM)" + tag] = time.perf_counter() - t
    sql = _clean_sql(raw_sql)
    _validate_sql(sql, extra_tables)
    ro_con = get_connection(read_only=True, sandboxed=True)
    t = time.perf_counter()
    try:
        df = ro_con.execute(sql).df()
    except Exception as e:
        e.sql = sql  # fuer die Fehleranzeige
        raise
    finally:
        ro_con.close()
    timings["SQL-Ausfuehrung" + tag] = time.perf_counter() - t
    return sql, df


def _answer_driver_question(question: str, schema_ctx: list[dict], timings: dict) -> AssistantAnswer:
    """Warum-Frage auf procurement: deterministische Treiberanalyse + eine LLM-Antwort."""
    t = time.perf_counter()
    ro_con = get_connection(read_only=True, sandboxed=True)
    try:
        analysis = driver_analysis.analyze(ro_con, question)
    except Exception as e:
        return AssistantAnswer(
            answer="Die Treiberanalyse konnte fuer diese Frage nicht durchgefuehrt werden.",
            sql=None, sql_result_preview="", sources=schema_ctx, warning=str(e), timings=timings,
            table="procurement",
        )
    finally:
        ro_con.close()
    timings["Treiberanalyse (SQL)"] = time.perf_counter() - t

    prompt = (
        f"Frage: {question}\n\n"
        f"Vergleichsanalyse (aus der Datenbank berechnet):\n{analysis.text}"
    )
    t = time.perf_counter()
    final_answer = llm.chat(DRIVER_ANSWER_SYSTEM_PROMPT, prompt, temperature=0.2, max_tokens=450)
    timings["Antwort-Synthese (LLM)"] = time.perf_counter() - t
    return AssistantAnswer(
        answer=final_answer, sql=analysis.sql, sql_result_preview=analysis.text,
        sources=schema_ctx, timings=timings, table="procurement",
        periods=(analysis.base_year, analysis.comp_year),
    )


def answer_question(question: str, force_table: str | None = None) -> AssistantAnswer:
    """force_table: 'kpi' | 'procurement' | Name einer importierten Tabelle erzwingt die
    Datenquelle (Auswahl "Datenquelle" in der Oberflaeche). None = automatische Erkennung."""
    custom_names = custom_tables.table_names()
    if force_table and force_table not in ("kpi", "procurement") and force_table not in custom_names:
        force_table = None  # veraltete Auswahl (Tabelle inzwischen entfernt)
    custom_hint = force_table if force_table in custom_names else custom_tables.match_question(question, custom_names)

    clar = None if (force_table or custom_hint) else _check_clarification(question)
    if clar:
        return AssistantAnswer(
            answer=clar["message"], sql=None, sql_result_preview="",
            clarification=clar, timings={},
        )

    timings: dict = {}
    t = time.perf_counter()
    q_vec = llm.embed(question)  # nur EIN Embedding pro Frage (alle Suchen nutzen es)
    timings["Embedding"] = time.perf_counter() - t

    con = get_connection()
    t = time.perf_counter()
    try:
        schema_ctx = rag.retrieve(con, question, doc_type="schema_doc", k=2, q_vec=q_vec)
        if custom_hint:
            table, how = custom_hint, "custom"
        elif force_table:
            table, how = force_table, "hint"
        else:
            table, how = _detect_table(question, schema_ctx)
            if how == "rag" and schema_ctx:  # passt die beste Schema-Doc zu einer importierten Tabelle?
                imported = custom_tables.table_from_source(schema_ctx[0]["source"])
                if imported and imported in custom_names:
                    table, how = imported, "custom"
        if how == "custom":
            schema_ctx = custom_tables.docs_for(con, table)
        elif how != "rag":
            # Tabelle eindeutig bestimmt -> vollstaendige Schema-Docs dieser Tabelle.
            schema_ctx = rag.fetch_sources(con, TABLE_DOCS[table])
    finally:
        con.close()
    is_custom = how == "custom"
    business_ctx = [] if is_custom else _business_notes(table, question, q_vec)
    timings["RAG-Suche"] = time.perf_counter() - t

    # Warum-/Zusammenhangsfrage auf den realen Daten: Treiberanalyse statt Einzelabfrage.
    if table == "procurement" and driver_analysis.is_driver_question(question):
        return _answer_driver_question(question, schema_ctx, timings)

    warning = None
    sql_prompt_kwargs = dict(extra_tables=custom_names)
    if is_custom:
        sql_prompt_kwargs["system_prompt"] = SQL_SYSTEM_PROMPT + CUSTOM_SQL_NOTE
    try:
        sql, result_df = _attempt(question, schema_ctx, timings, **sql_prompt_kwargs)
    except ValueError as e:
        return AssistantAnswer(
            answer="Die generierte Abfrage wurde aus Sicherheitsgruenden abgelehnt.",
            sql=None, sql_result_preview="", sources=schema_ctx + business_ctx,
            warning=str(e), timings=timings, table=table,
        )
    except Exception as e:
        return AssistantAnswer(
            answer="Die generierte SQL-Abfrage konnte nicht ausgefuehrt werden.",
            sql=getattr(e, "sql", None), sql_result_preview="",
            sources=schema_ctx + business_ctx, warning=str(e), timings=timings, table=table,
        )

    # Selbstkorrektur: leeres Ergebnis -> einmal mit der jeweils anderen Tabelle versuchen
    # (z. B. Frage zu 2022: kpi hat nur 2024-2025, procurement deckt 2022-2024 ab).
    # Nicht bei erzwungener Datenquelle und nicht bei importierten Tabellen.
    if _is_empty(result_df) and not is_custom and not force_table:
        other = "procurement" if table == "kpi" else "kpi"
        con = get_connection()
        try:
            ctx2 = rag.fetch_sources(con, TABLE_DOCS[other])
        finally:
            con.close()
        try:
            sql2, df2 = _attempt(question, ctx2, timings, tag=" (Tabellenwechsel)",
                                 extra_tables=custom_names)
        except Exception:
            sql2, df2 = None, None
        if df2 is not None and not _is_empty(df2):
            warning = (
                f"Die erste Abfrage auf '{table}' lieferte kein Ergebnis; der Assistent hat "
                f"automatisch auf die Tabelle '{other}' gewechselt."
            )
            table, sql, result_df, schema_ctx = other, sql2, df2, ctx2
            business_ctx = _business_notes(table, question, q_vec)

    result_preview = result_df.head(20).to_string(index=False)
    no_data_hint = ""
    if _is_empty(result_df):
        if is_custom:
            no_data_hint = (
                "\n\nHinweis: Das Abfrageergebnis enthaelt keine Zeilen oder nur NULL/NaN-Werte. "
                "Das deutet in aller Regel auf einen zu engen oder fehlerhaften Filter in der SQL-"
                "Abfrage hin oder darauf, dass der gefragte Wert bzw. Zeitraum in der importierten "
                "Tabelle nicht vorkommt, NICHT auf einen Datenbankfehler. Weise in der Antwort darauf hin."
            )
        else:
            no_data_hint = (
                "\n\nHinweis: Das Abfrageergebnis enthaelt keine Zeilen oder nur NULL/NaN-Werte. "
                "Das deutet in aller Regel auf einen zu engen oder fehlerhaften Filter in der SQL-"
                "Abfrage hin (z. B. beim Datum) oder darauf, dass der gefragte Zeitraum nicht in den "
                "Daten liegt (kpi: 2024-2025, procurement: 2022-2024), NICHT auf einen "
                "Datenbankfehler. Weise in der Antwort darauf hin, statt einen Fehler in der "
                "Datenbank zu vermuten."
            )
    if table == "procurement":
        no_data_hint += PROCUREMENT_ANSWER_NOTE
    if is_custom:
        no_data_hint += (
            f"\n\nHinweis: Die Tabelle {table} stammt aus einer vom Nutzer importierten Datei; es "
            "liegt kein weiterer Kontext vor. Beschreibe nur, was die Zahlen zeigen, und nenne "
            "Ursachen hoechstens als vorsichtige Hypothese."
        )
    business_text = (
        "\n\n".join(f"[{c['source']}]\n{c['content']}" for c in business_ctx)
        if business_ctx
        else "Keine passenden Geschaeftsnotizen (Datensatz ohne dokumentierte Ursachen)."
    )

    answer_prompt = (
        f"Frage: {question}\n\n"
        f"SQL-Abfrageergebnis:\n{result_preview}{no_data_hint}\n\n"
        f"Relevante interne Geschaeftsnotizen:\n{business_text}"
    )
    t = time.perf_counter()
    final_answer = llm.chat(ANSWER_SYSTEM_PROMPT, answer_prompt, temperature=0.2, max_tokens=350)
    timings["Antwort-Synthese (LLM)"] = time.perf_counter() - t

    # Quellen fuer die UI: Schema-Doc (Nachvollziehbarkeit der SQL-Generierung)
    # + ggf. Geschaeftsnotizen (Nachvollziehbarkeit der Ursachenbegruendung).
    return AssistantAnswer(
        answer=final_answer,
        sql=sql,
        sql_result_preview=result_preview,
        sources=schema_ctx + business_ctx,
        warning=warning,
        timings=timings,
        table=table,
    )
