"""
Treiberanalyse fuer "Warum"-Fragen auf der Tabelle `procurement`.

Hintergrund: Der reale Kaggle-Datensatz enthaelt keinen externen Kontext
(keine Ereignisprotokolle, keine Geschaeftsnotizen). Trotzdem lassen sich
Veraenderungen *innerhalb der Daten* erklaeren, weil die Variablen
voneinander abhaengen (Volumen = Menge x Preis). Diese Analyse liefert dem
Sprachmodell dafuer eine belastbare, vollstaendig per SQL berechnete
Faktenbasis:

  1. Vergleich zweier Zeitraeume (z. B. 2023 gegenueber 2022) fuer die
     gefragte Kennzahl.
  2. Zerlegung der Veraenderung in Mengen- und Preiseffekt (nur Volumen).
  3. Beitrag einzelner Lieferanten, Warengruppen und Bestellstatus.
  4. Korrelationen zwischen den numerischen Spalten (Pearson-r).

Die Berechnung ist bewusst deterministisch (kein LLM): Zahlen und SQL sind
reproduzierbar und pruefbar. Das LLM formuliert danach nur noch die Antwort
und bewertet, ob ein Zusammenhang plausibel kausal ist oder nur eine
Korrelation (siehe DRIVER_ANSWER_SYSTEM_PROMPT in assistant.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Stichwoerter, die eine Erklaerungs-/Zusammenhangsfrage kennzeichnen.
DRIVER_TERMS = (
    "warum", "weshalb", "wieso", "ursache", "grund", "gesunken", "gestiegen",
    "eingebrochen", "rueckgang", "rückgang", "anstieg", "sank", "stieg",
    "korrelat", "zusammenhang", "treiber", "einfluss", "abhaeng", "abhäng",
)

# Kennzahl-Erkennung (erster Treffer gewinnt, Standard: Beschaffungsvolumen).
METRICS = {
    "lead": {
        "terms": ("lieferzeit", "liefer", "lead_time"),
        "label": "durchschnittliche Lieferzeit (Tage)",
        "expr": "AVG(lead_time_days)",
        "unit": "Tage", "additive": False, "decimals": 1,
    },
    "defect": {
        "terms": ("defekt", "fehlerquote", "ausschuss"),
        "label": "Defektquote (defekte Einheiten je 100 bestellte Einheiten)",
        "expr": "100.0 * SUM(defective_units) / NULLIF(SUM(quantity), 0)",
        "unit": "%", "additive": False, "decimals": 2,
    },
    "saving": {
        "terms": ("einsparung", "verhandl", "cost_saving"),
        "label": "durchschnittliche Einsparung durch Preisverhandlung (%)",
        "expr": "AVG(cost_saving_pct)",
        "unit": "%", "additive": False, "decimals": 2,
    },
    "spend": {
        "terms": (),
        "label": "Beschaffungsvolumen (Menge x verhandelter Preis, USD)",
        "expr": "SUM(quantity * negotiated_price)",
        "unit": "USD", "additive": True, "decimals": 0,
    },
}

DIMENSIONS = (
    ("supplier", "Lieferant"),
    ("item_category", "Warengruppe"),
    ("order_status", "Bestellstatus"),
)

# Numerische Spalten fuer die Korrelationsanalyse. Paare, die rechnerisch
# voneinander abgeleitet sind (z. B. Einsparung aus Listen- und verhandeltem
# Preis), werden ausgeschlossen — dort waere r trivial und nichtssagend.
CORR_COLUMNS = ("quantity", "unit_price", "negotiated_price", "defective_units",
                "lead_time_days", "cost_saving_pct")
DERIVED_PAIRS = {
    frozenset(("unit_price", "negotiated_price")),
    frozenset(("cost_saving_pct", "unit_price")),
    frozenset(("cost_saving_pct", "negotiated_price")),
}

MIN_N_SEGMENT = 5  # nicht-additive Kennzahlen: kleinere Gruppen sind zu verrauscht


@dataclass
class DriverAnalysis:
    text: str   # Faktenbasis fuer das LLM (und Vorschau in der UI)
    sql: str    # alle ausgefuehrten Abfragen, zur Nachvollziehbarkeit
    base_year: int
    comp_year: int
    metric: str


def _has(words: list[str], terms) -> bool:
    return any((w.startswith(t) if len(t) <= 5 else t in w) for w in words for t in terms)


def _words(question: str) -> list[str]:
    return re.findall(r"[\wäöüß]+", question.lower())


def is_driver_question(question: str) -> bool:
    return _has(_words(question), DRIVER_TERMS)


def detect_metric(question: str) -> str:
    w = _words(question)
    for key, cfg in METRICS.items():
        if cfg["terms"] and _has(w, cfg["terms"]):
            return key
    return "spend"


def _de(x: float, decimals: int = 0) -> str:
    """Deutsche Zahlendarstellung (1.234,5)."""
    if x is None or x != x:
        return "n/a"
    s = f"{x:,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(new: float, old: float) -> str:
    if not old or old != old or new != new:
        return "n/a"
    return f"{(new - old) / abs(old) * 100:+.1f} %".replace(".", ",")


def _signed(x: float, decimals: int = 0) -> str:
    if round(x, decimals) == 0:
        return _de(0, decimals)
    return ("+" if x > 0 else "-") + _de(abs(x), decimals)


def _periods(question: str, con) -> tuple[int, int, int, list[str]]:
    """Waehlt Basis- und Vergleichsjahr und die gemeinsame Monatsgrenze."""
    notes: list[str] = []
    rows = con.execute(
        "SELECT EXTRACT(YEAR FROM order_date)::INT AS y, MAX(EXTRACT(MONTH FROM order_date))::INT AS m "
        "FROM procurement GROUP BY 1 ORDER BY 1"
    ).fetchall()
    if len(rows) < 2:
        raise ValueError("Fuer einen Zeitraumvergleich werden mindestens zwei Jahre in procurement benoetigt.")
    max_month = {y: m for y, m in rows}
    avail = sorted(max_month)
    asked = sorted({int(y) for y in re.findall(r"\b(20\d{2})\b", question)} & set(avail))

    if len(asked) >= 2:
        base, comp = asked[0], asked[-1]
    elif len(asked) == 1:
        y = asked[0]
        if y - 1 in max_month:
            base, comp = y - 1, y
        else:
            base, comp = y, y + 1
            notes.append(f"Fuer {y} gibt es kein Vorjahr in den Daten; verglichen wird mit {y + 1}.")
    else:
        full = [y for y in avail if max_month[y] == 12]
        base, comp = (full[-2], full[-1]) if len(full) >= 2 else (avail[0], avail[1])
        notes.append(f"Die Frage nennt kein Jahr; verglichen werden {base} und {comp} "
                     "(die letzten beiden vollstaendigen Jahre).")

    m = min(max_month[base], max_month[comp])
    if m < 12:
        notes.append(f"Die Daten reichen nicht fuer alle Monate beider Jahre; fairer Vergleich nur "
                     f"fuer die Monate 1-{m} beider Jahre.")
    return base, comp, m, notes


def analyze(con, question: str) -> DriverAnalysis:
    """con: (read-only) DuckDB-Verbindung."""
    key = detect_metric(question)
    cfg = METRICS[key]
    base, comp, m, notes = _periods(question, con)
    expr, dec = cfg["expr"], cfg["decimals"]
    where = (f"EXTRACT(YEAR FROM order_date) IN ({base}, {comp}) "
             f"AND EXTRACT(MONTH FROM order_date) <= {m}")
    queries: list[str] = []

    def run(label: str, sql: str):
        queries.append(f"-- {label}\n{sql.strip()}")
        return con.execute(sql).df()

    # 1) Gesamtvergleich ------------------------------------------------------
    tot = run("Gesamtvergleich der beiden Zeitraeume", f"""
SELECT EXTRACT(YEAR FROM order_date)::INT AS year, COUNT(*) AS n, SUM(quantity) AS qty,
       {expr} AS value
FROM procurement WHERE {where} GROUP BY 1 ORDER BY 1""").set_index("year")
    if base not in tot.index or comp not in tot.index:
        raise ValueError("Fuer den Vergleich fehlen Daten in einem der beiden Zeitraeume.")
    b, c = tot.loc[base], tot.loc[comp]
    delta = c["value"] - b["value"]
    unit = cfg["unit"]
    sep = " " if unit == "USD" else (" " if unit == "Tage" else "")
    lines = [
        f"Vergleichsanalyse (ausschliesslich Daten der Tabelle procurement): {comp} gegenueber {base}, "
        f"Monate 1-{m}.",
        f"Kennzahl: {cfg['label']}.",
        f"Gesamt: {base}: {_de(b['value'], dec)}{sep}{unit} (n={int(b['n'])} Bestellungen) -> "
        f"{comp}: {_de(c['value'], dec)}{sep}{unit} (n={int(c['n'])}); "
        f"Veraenderung: {_signed(delta, dec)}{sep}{unit} ({_pct(c['value'], b['value'])}).",
    ]
    if min(b["n"], c["n"]) < 30:
        notes.append(f"Kleine Stichprobe (n={int(min(b['n'], c['n']))} in einem Zeitraum): "
                     "Ergebnisse sind nur eingeschraenkt belastbar.")

    # 2) Mengen-/Preiseffekt (nur Volumen) -----------------------------------
    if cfg["additive"]:
        q0, q1 = float(b["qty"]), float(c["qty"])
        p0 = b["value"] / q0 if q0 else float("nan")
        p1 = c["value"] / q1 if q1 else float("nan")
        vol_eff = (q1 - q0) * p0
        price_eff = (p1 - p0) * q1
        lines.append(
            f"Zerlegung der Veraenderung: Mengeneffekt {_signed(vol_eff)} USD "
            f"(bestellte Menge {_de(q0)} -> {_de(q1)} Einheiten, {_pct(q1, q0)}); "
            f"Preiseffekt {_signed(price_eff)} USD (Durchschnittspreis je Einheit "
            f"{_de(p0, 2)} -> {_de(p1, 2)} USD, {_pct(p1, p0)}). "
            "Beide Effekte zusammen ergeben die Gesamtveraenderung."
        )
        lines.append(f"Anzahl Bestellungen: {int(b['n'])} -> {int(c['n'])} ({_pct(c['n'], b['n'])}).")

    # 3) Beitraege je Dimension ---------------------------------------------
    for dim, dim_label in DIMENSIONS:
        seg = run(f"Beitrag je {dim_label}", f"""
SELECT {dim} AS segment, EXTRACT(YEAR FROM order_date)::INT AS year, COUNT(*) AS n,
       SUM(quantity) AS qty, {expr} AS value
FROM procurement WHERE {where} GROUP BY 1, 2 ORDER BY 1, 2""")
        rows = []
        for name, g in seg.groupby("segment"):
            g = g.set_index("year")
            r0 = g.loc[base] if base in g.index else None
            r1 = g.loc[comp] if comp in g.index else None
            n0 = int(r0["n"]) if r0 is not None else 0
            n1 = int(r1["n"]) if r1 is not None else 0
            if cfg["additive"]:
                v0 = float(r0["value"]) if r0 is not None else 0.0
                v1 = float(r1["value"]) if r1 is not None else 0.0
            else:
                if n0 < MIN_N_SEGMENT or n1 < MIN_N_SEGMENT:
                    continue
                v0, v1 = float(r0["value"]), float(r1["value"])
            rows.append({
                "name": name, "v0": v0, "v1": v1, "d": v1 - v0, "n0": n0, "n1": n1,
                "q0": float(r0["qty"]) if r0 is not None else 0.0,
                "q1": float(r1["qty"]) if r1 is not None else 0.0,
            })
        if not rows:
            continue
        rows.sort(key=lambda r: abs(r["d"]), reverse=True)
        lines.append(f"Beitraege nach {dim_label} (groesste Veraenderungen zuerst):")
        for r in rows[:4]:
            if cfg["additive"]:
                share = f", {r['d'] / delta * 100:.0f} % der Gesamtveraenderung".replace(".", ",") if delta else ""
                pp0 = r["v0"] / r["q0"] if r["q0"] else float("nan")
                pp1 = r["v1"] / r["q1"] if r["q1"] else float("nan")
                lines.append(
                    f"- {r['name']}: {_signed(r['d'])} USD{share}; Menge {_de(r['q0'])} -> {_de(r['q1'])} "
                    f"({_pct(r['q1'], r['q0'])}), Durchschnittspreis {_de(pp0, 2)} -> {_de(pp1, 2)} USD; "
                    f"Bestellungen {r['n0']} -> {r['n1']}."
                )
            else:
                lines.append(
                    f"- {r['name']}: {_de(r['v0'], dec)} -> {_de(r['v1'], dec)} {unit} "
                    f"({_signed(r['d'], dec)}); Bestellungen {r['n0']} -> {r['n1']}."
                )

    # 4) Korrelationen --------------------------------------------------------
    pairs = [(a, bcol) for i, a in enumerate(CORR_COLUMNS) for bcol in CORR_COLUMNS[i + 1:]
             if frozenset((a, bcol)) not in DERIVED_PAIRS]
    sel = ",\n       ".join(
        f"CORR({a}, {bcol}) AS r{i}, "
        f"COUNT(*) FILTER (WHERE {a} IS NOT NULL AND {bcol} IS NOT NULL) AS n{i}"
        for i, (a, bcol) in enumerate(pairs)
    )
    cor = run("Korrelationen (Pearson-r) ueber beide Zeitraeume", f"SELECT {sel}\nFROM procurement WHERE {where}").iloc[0]
    found = []
    for i, (a, bcol) in enumerate(pairs):
        r, n = cor[f"r{i}"], int(cor[f"n{i}"])
        if r == r and n >= 10:
            found.append((abs(r), r, n, a, bcol))
    found.sort(reverse=True)
    lines.append("Zusammenhaenge zwischen Spalten in den Daten (Pearson-r ueber beide Zeitraeume; "
                 "eine Korrelation allein ist KEIN Beleg fuer Kausalitaet; rechnerisch abgeleitete "
                 "Spaltenpaare wurden ausgeschlossen):")
    for _, r, n, a, bcol in found[:5]:
        lines.append(f"- {a} und {bcol}: r={r:.2f} (n={n})".replace(".", ","))
    if not found:
        lines.append("- keine auswertbaren Korrelationen")

    notes.append("Es liegen keine externen Informationen (Ereignisse, Marktdaten, Notizen) vor; "
                 "Aussagen zu Ursachen sind daher Hypothesen aus den Daten.")
    lines.append("Hinweise: " + " ".join(notes))
    return DriverAnalysis(text="\n".join(lines), sql="\n\n".join(queries),
                          base_year=base, comp_year=comp, metric=key)
