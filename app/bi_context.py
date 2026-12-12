"""
Vergleichsansicht: zeigt neben der Antwort des KI-Assistenten das passende
BI-Diagramm, mit Filtern, die deterministisch aus der Frage abgeleitet werden
(Kennzahl, Region/Kategorie/Lieferant, Jahre, Monatsmarker). Es wird kein LLM
benoetigt: Der Nutzer kann Antwort und klassische BI-Sicht direkt vergleichen
und die Filter anschliessend selbst anpassen.

Die Funktionen sind frei von Streamlit-Code (testbar):
  derive_view(question, table, periods)  -> spec (dict)
  options_for(spec)                      -> moegliche Filterwerte
  build_figure(spec)                     -> (Plotly-Figur | None, DataFrame, Beschriftung)
"""

from __future__ import annotations

import re

import pandas as pd
import plotly.graph_objects as go

from db import get_connection

NAVY, DEEPBLUE, TEAL, AMBER, MUTED = "#21295C", "#065A82", "#1C7293", "#E8A33D", "#5B6B87"
PALETTE = [DEEPBLUE, AMBER, TEAL, NAVY, "#8E5AA8", "#C0504D", "#7A9A3A"]

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
MONTHS = {"januar": 1, "jaenner": 1, "februar": 2, "maerz": 3, "april": 4, "mai": 5, "juni": 6,
          "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12}

# Kennzahlen: key -> (Anzeigename, SQL-Ausdruck, Suchbegriffe in der Frage)
KPI_METRICS = {
    "revenue": ("Umsatz (€)", "SUM(revenue)", ("umsatz", "revenue", "erloes")),
    "orders": ("Bestellungen", "SUM(orders)", ("bestell", "auftrag", "order")),
    "costs": ("Kosten (€)", "SUM(costs)", ("kosten", "costs")),
    "profit": ("Gewinn (€)", "SUM(profit)", ("gewinn", "profit", "marge")),
}
PROC_METRICS = {
    "spend": ("Beschaffungsvolumen (USD)", "SUM(quantity * negotiated_price)",
              ("volumen", "beschaffung", "ausgaben", "umsatz", "einkauf")),
    "orders": ("Bestellungen", "COUNT(*)", ("bestell", "anzahl")),
    "lead": ("Ø Lieferzeit (Tage)", "AVG(lead_time_days)", ("lieferzeit", "lead")),
    "defect": ("Fehlerquote (%)", "100.0 * SUM(defective_units) / NULLIF(SUM(quantity), 0)",
               ("defekt", "fehler")),
    "saving": ("Ø Einsparung (%)", "AVG(cost_saving_pct)", ("einsparung", "verhandl")),
}
BREAKDOWNS = {
    "kpi": {"region": "Region", "category": "Kategorie", "none": "Gesamt"},
    "procurement": {"none": "Gesamt", "supplier": "Lieferant", "item_category": "Warengruppe",
                    "order_status": "Bestellstatus"},
}


def _norm(text: str) -> str:
    return text.lower().translate(_UMLAUTS)


def _first_metric(q: str, metrics: dict, default: str) -> str:
    best, best_pos = default, 10**9
    for key, (_label, _expr, terms) in metrics.items():
        for t in terms:
            pos = q.find(t)
            if pos != -1 and pos < best_pos:
                best, best_pos = key, pos
    return best


def _mentioned(q: str, values: list[str]) -> list[str]:
    """Werte, die in der Frage vorkommen (ganzes Wort, Umlaut-/Gross-Klein-tolerant). Fuer
    Lieferanten ('Alpha_Inc') genuegt der erste Namensteil ('alpha')."""
    found = []
    for v in values:
        full = _norm(str(v))
        tokens = {full, re.split(r"[_\s]", full)[0]} if len(full) > 3 else {full}
        if any(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", q) for t in tokens if t):
            found.append(v)
    return found


def _marker(q: str, years: list[int]) -> tuple[str | None, str | None]:
    m = re.search(r"(?:(seit|ab|von|im|in)\s+)?(" + "|".join(MONTHS) + r")(?:\s+(20\d{2}))?", q)
    if not m:
        return None, None
    year = int(m.group(3)) if m.group(3) else (years[0] if len(years) == 1 else None)
    if year is None:
        return None, None
    kind = "since" if m.group(1) in ("seit", "ab", "von") else "in"
    return f"{year}-{MONTHS[m.group(2)]:02d}-01", kind


def _distinct(table: str, col: str) -> list:
    con = get_connection(read_only=True)
    try:
        return [r[0] for r in con.execute(
            f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL ORDER BY 1').fetchall()]
    finally:
        con.close()


def custom_columns(table: str) -> dict:
    """Spalten einer importierten Tabelle: numeric, dates, cats {Spalte: [Werte]} (<= 15 Werte)."""
    con = get_connection(read_only=True)
    try:
        cols = con.execute(f'DESCRIBE "{table}"').fetchall()
        info = {"numeric": [], "dates": [], "cats": {}}
        for name, typ, *_ in cols:
            up = str(typ).upper()
            if up.startswith(("DATE", "TIMESTAMP")):
                info["dates"].append(name)
            elif up.startswith(("INT", "BIGINT", "SMALLINT", "TINYINT", "HUGEINT", "DOUBLE", "FLOAT", "DECIMAL", "REAL")):
                info["numeric"].append(name)
            else:
                n = con.execute(f'SELECT count(DISTINCT "{name}") FROM "{table}"').fetchone()[0]
                if 0 < n <= 15:
                    info["cats"][name] = [r[0] for r in con.execute(
                        f'SELECT DISTINCT "{name}" FROM "{table}" WHERE "{name}" IS NOT NULL ORDER BY 1').fetchall()]
        return info
    finally:
        con.close()


# --------------------------------------------------------------- Spezifikation
def derive_view(question: str, table: str | None, periods: tuple | None = None) -> dict | None:
    """Leitet aus Frage + Zieltabelle die BI-Filter ab. None, wenn keine Ansicht moeglich."""
    if not table:
        return None
    q = _norm(question)
    years = sorted({int(y) for y in re.findall(r"\b(20\d{2})\b", q)})
    marker, marker_kind = _marker(q, years)

    if table == "kpi":
        return {
            "kind": "kpi", "table": "kpi",
            "metric": _first_metric(q, KPI_METRICS, "revenue"),
            "regions": [], "categories": _mentioned(q, _distinct("kpi", "category")),
            "highlight": _mentioned(q, _distinct("kpi", "region")),
            "years": [], "breakdown": "region", "marker": marker, "marker_kind": marker_kind,
            "bands": [], "mentioned_years": years,
        }
    if table == "procurement":
        suppliers = _mentioned(q, _distinct("procurement", "supplier"))
        bands = []
        if periods:
            bands = [(f"{periods[0]}-01-01", f"{periods[0]}-12-31", f"Basis {periods[0]}"),
                     (f"{periods[1]}-01-01", f"{periods[1]}-12-31", f"Vergleich {periods[1]}")]
        elif years:
            bands = [(f"{y}-01-01", f"{y}-12-31", str(y)) for y in years]
        return {
            "kind": "procurement", "table": "procurement",
            "metric": _first_metric(q, PROC_METRICS, "spend"),
            "suppliers": [], "item_categories": _mentioned(q, _distinct("procurement", "item_category")),
            "highlight": suppliers, "years": [],
            "breakdown": "supplier" if (suppliers or "lieferant" in q) else "none",
            "marker": marker, "marker_kind": marker_kind, "bands": bands, "mentioned_years": years,
        }
    # importierte Tabelle
    info = custom_columns(table)
    words = set(re.findall(r"[a-z0-9_]+", q))
    metric = next((c for c in info["numeric"] if c in words), info["numeric"][0] if info["numeric"] else None)
    filters = {}
    for col, vals in info["cats"].items():
        hit = _mentioned(q, [str(v) for v in vals])
        if hit:
            filters[col] = hit
    breakdown = next(iter(filters), None)
    return {
        "kind": "custom", "table": table, "metric": metric or "__rows__",
        "agg": "sum", "date_col": info["dates"][0] if info["dates"] else None,
        "filters": filters, "breakdown": breakdown or "none",
        "highlight": [v for vs in filters.values() for v in vs],
        "marker": marker, "marker_kind": marker_kind, "bands": [], "mentioned_years": years,
    }


def options_for(spec: dict) -> dict:
    """Moegliche Werte der Filter-Steuerelemente."""
    if spec["kind"] == "kpi":
        con = get_connection(read_only=True)
        try:
            y = [r[0] for r in con.execute("SELECT DISTINCT EXTRACT(YEAR FROM date)::INT FROM kpi ORDER BY 1").fetchall()]
        finally:
            con.close()
        return {"regions": _distinct("kpi", "region"), "categories": _distinct("kpi", "category"), "years": y}
    if spec["kind"] == "procurement":
        con = get_connection(read_only=True)
        try:
            y = [r[0] for r in con.execute(
                "SELECT DISTINCT EXTRACT(YEAR FROM order_date)::INT FROM procurement ORDER BY 1").fetchall()]
        finally:
            con.close()
        return {"suppliers": _distinct("procurement", "supplier"),
                "item_categories": _distinct("procurement", "item_category"), "years": y}
    return custom_columns(spec["table"])


# ---------------------------------------------------------------------- Figur
def _in_list(col: str, values: list) -> str:
    esc = ", ".join("'" + str(v).replace("'", "''") + "'" for v in values)
    return f'"{col}" IN ({esc})'


def _decorate(fig: go.Figure, spec: dict, title: str) -> go.Figure:
    fig.update_layout(title=title, template="plotly_white", height=380, margin=dict(l=10, r=10, t=60, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
    for i, (x0, x1, label) in enumerate(spec.get("bands") or []):
        fig.add_shape(type="rect", xref="x", yref="paper", x0=x0, x1=x1, y0=0, y1=1,
                      fillcolor=[ "#CADCFC", "#FFE9C7"][i % 2], opacity=0.35, line_width=0, layer="below")
        fig.add_annotation(x=x0, y=1, yref="paper", text=label, showarrow=False, xanchor="left",
                           yanchor="bottom", font=dict(size=11, color=MUTED))
    if spec.get("marker"):
        label = ("ab " if spec.get("marker_kind") == "since" else "") + spec["marker"][:7]
        if spec.get("marker_kind") == "in":
            end = (pd.Timestamp(spec["marker"]) + pd.offsets.MonthBegin(1)).strftime("%Y-%m-%d")
            fig.add_shape(type="rect", xref="x", yref="paper", x0=spec["marker"], x1=end, y0=0, y1=1,
                          fillcolor=AMBER, opacity=0.25, line_width=0, layer="below")
        else:
            fig.add_shape(type="line", xref="x", yref="paper", x0=spec["marker"], x1=spec["marker"],
                          y0=0, y1=1, line=dict(color=AMBER, width=2, dash="dash"))
        fig.add_annotation(x=spec["marker"], y=0, yref="paper", text=label, showarrow=False,
                           xanchor="left", yanchor="bottom", font=dict(size=11, color=AMBER))
    return fig


def _lines(df: pd.DataFrame, xcol: str, gcol: str | None, highlight: list) -> go.Figure:
    fig = go.Figure()
    groups = [(None, df)] if not gcol else list(df.groupby(gcol, sort=True))
    for i, (g, part) in enumerate(groups):
        strong = (not highlight) or (str(g) in [str(h) for h in highlight]) or g is None
        fig.add_trace(go.Scatter(
            x=part[xcol], y=part["value"], name="Gesamt" if g is None else str(g), mode="lines",
            line=dict(color=PALETTE[i % len(PALETTE)], width=3.5 if strong else 1.5),
            opacity=1.0 if strong else 0.45))
    return fig


def build_figure(spec: dict) -> tuple[go.Figure | None, pd.DataFrame, str]:
    kind = spec["kind"]
    con = get_connection(read_only=True)  # eigene Abfragen, kein LLM-SQL -> keine Sandbox noetig
    try:
        if kind == "kpi":
            label, expr, _ = KPI_METRICS[spec["metric"]]
            where = []
            if spec.get("regions"):
                where.append(_in_list("region", spec["regions"]))
            if spec.get("categories"):
                where.append(_in_list("category", spec["categories"]))
            if spec.get("years"):
                where.append("EXTRACT(YEAR FROM date) IN (" + ", ".join(str(int(y)) for y in spec["years"]) + ")")
            g = {"region": "region", "category": "category"}.get(spec.get("breakdown"))
            sel_g = f'"{g}" AS grp, ' if g else ""
            grp = f"1, 2" if g else "1"
            df = con.execute(
                f'SELECT date AS x, {sel_g}{expr} AS value FROM kpi '
                f'{"WHERE " + " AND ".join(where) if where else ""} GROUP BY {grp} ORDER BY {grp}').df()
            if df.empty:
                return None, df, "Keine Daten fuer diese Filter."
            fig = _lines(df, "x", "grp" if g else None, spec.get("highlight") if g == "region" else [])
            return _decorate(fig, spec, f"{label} im Zeitverlauf"), df, label
        if kind == "procurement":
            label, expr, _ = PROC_METRICS[spec["metric"]]
            where = []
            if spec.get("suppliers"):
                where.append(_in_list("supplier", spec["suppliers"]))
            if spec.get("item_categories"):
                where.append(_in_list("item_category", spec["item_categories"]))
            if spec.get("years"):
                where.append("EXTRACT(YEAR FROM order_date) IN (" + ", ".join(str(int(y)) for y in spec["years"]) + ")")
            g = spec.get("breakdown") if spec.get("breakdown") in ("supplier", "item_category", "order_status") else None
            sel_g = f'"{g}" AS grp, ' if g else ""
            grp = "1, 2" if g else "1"
            df = con.execute(
                f"SELECT CAST(date_trunc('month', order_date) AS DATE) AS x, {sel_g}{expr} AS value FROM procurement "
                f'{"WHERE " + " AND ".join(where) if where else ""} GROUP BY {grp} ORDER BY {grp}').df()
            if df.empty:
                return None, df, "Keine Daten fuer diese Filter."
            fig = _lines(df, "x", "grp" if g else None, spec.get("highlight") if g == "supplier" else [])
            return _decorate(fig, spec, f"{label} pro Monat"), df, label
        # importierte Tabelle
        t = spec["table"]
        info = custom_columns(t)
        where = [_in_list(c, v) for c, v in (spec.get("filters") or {}).items() if v]
        if spec.get("date_range") and spec.get("date_col"):
            a, b = spec["date_range"]
            where.append(f'"{spec["date_col"]}" BETWEEN DATE \'{a}\' AND DATE \'{b}\'')
        metric, agg = spec.get("metric"), spec.get("agg", "sum")
        fn = {"sum": "SUM", "avg": "AVG"}.get(agg, "SUM")
        expr = "COUNT(*)" if metric in (None, "__rows__") or agg == "count" else f'{fn}("{metric}")'
        label = ("Anzahl Zeilen" if expr == "COUNT(*)" else f'{"Summe" if fn == "SUM" else "Ø"} {metric}')
        g = spec.get("breakdown") if spec.get("breakdown") in info["cats"] else None
        sel_g = f'"{g}" AS grp, ' if g else ""
        w = f'WHERE {" AND ".join(where)} ' if where else ""
        dc = spec.get("date_col")
        if dc:
            grp = "1, 2" if g else "1"
            df = con.execute(
                f"SELECT CAST(date_trunc('month', \"{dc}\") AS DATE) AS x, {sel_g}{expr} AS value "
                f'FROM "{t}" {w}GROUP BY {grp} ORDER BY {grp}').df()
            if df.empty:
                return None, df, "Keine Daten fuer diese Filter."
            fig = _lines(df, "x", "grp" if g else None, spec.get("highlight") if g else [])
            return _decorate(fig, spec, f"{label} pro Monat"), df, label
        cat = g or next(iter(info["cats"]), None)
        if cat:
            df = con.execute(f'SELECT "{cat}" AS x, {expr} AS value FROM "{t}" {w}GROUP BY 1 ORDER BY 2 DESC').df()
            if df.empty:
                return None, df, "Keine Daten fuer diese Filter."
            fig = go.Figure(go.Bar(x=df["x"], y=df["value"], marker_color=DEEPBLUE))
            return _decorate(fig, {"bands": []}, f"{label} nach {cat}"), df, label
        return None, con.execute(f'SELECT * FROM "{t}" LIMIT 20').df(), "Vorschau"
    finally:
        con.close()


def describe_filters(spec: dict) -> str:
    """Kurze Erklaerung, welche Filter aus der Frage abgeleitet wurden."""
    parts = []
    if spec["kind"] == "kpi":
        parts.append(f"Kennzahl: {KPI_METRICS[spec['metric']][0]}")
        if spec.get("highlight"):
            parts.append("hervorgehoben: " + ", ".join(spec["highlight"]))
        if spec.get("categories"):
            parts.append("Kategorie: " + ", ".join(spec["categories"]))
    elif spec["kind"] == "procurement":
        parts.append(f"Kennzahl: {PROC_METRICS[spec['metric']][0]}")
        if spec.get("highlight"):
            parts.append("hervorgehoben: " + ", ".join(spec["highlight"]))
        if spec.get("item_categories"):
            parts.append("Warengruppe: " + ", ".join(spec["item_categories"]))
    else:
        parts.append("Kennzahl: " + ("Anzahl Zeilen" if spec["metric"] == "__rows__" else spec["metric"]))
        for c, v in (spec.get("filters") or {}).items():
            parts.append(f"{c}: {', '.join(v)}")
    if spec.get("marker"):
        parts.append(("ab " if spec.get("marker_kind") == "since" else "im ") + spec["marker"][:7])
    return " · ".join(parts)
