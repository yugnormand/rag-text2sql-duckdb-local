"""
Prototyp — KI-gestuetzte Analyse von Unternehmenskennzahlen
=============================================================
4 Seiten: Systemuebersicht, BI-Dashboard (klassisch, synthetische Testdaten
mit Ground Truth), Reale Daten (Kaggle-Datensatz und importierte Tabellen, ohne
bekannte Ursachen), KI-Assistent (RAG + Text-zu-SQL + lokales LLM ueber
Ollama, arbeitet auf beiden Tabellen). Einzige Datenquelle: DuckDB
(kennzahlen.duckdb) — siehe db.py.

Lokaler Start ohne Docker:
    pip install -r requirements.txt
    export OLLAMA_HOST=http://localhost:11434   # falls Ollama lokal laeuft
    python3 generate_data.py
    python3 load_procurement_data.py
    python3 generate_architecture_diagram.py
    python3 seed_rag_corpus.py                  # braucht erreichbares Ollama
    streamlit run app.py

Mit Docker:
    docker compose up --build
"""

import hashlib
import os
import threading
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

from db import get_connection, table_row_count, kpi_dataframe, procurement_dataframe
import llm

# ---------------------------------------------------------------- Farben ---
NAVY = "#21295C"
DEEPBLUE = "#065A82"
TEAL = "#1C7293"
AMBER = "#E8A33D"
ICE = "#CADCFC"
OFFWHITE = "#F5F7FA"
MUTED = "#5B6B87"

PALETTE = [DEEPBLUE, TEAL, AMBER, NAVY]

BASE_DIR = Path(__file__).parent

st.set_page_config(
    page_title="KI-Kennzahlenanalyse — Prototyp",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(f"""
<style>
    .stApp {{ background-color: {OFFWHITE}; }}
    section[data-testid="stSidebar"] {{ background-color: {NAVY}; }}
    section[data-testid="stSidebar"] * {{ color: {ICE} !important; }}
    div[data-testid="stMetric"] {{
        background-color: white; border-radius: 10px; padding: 14px 18px;
        border: 1px solid #DCE3EC;
    }}
    div[data-testid="stMetricLabel"] {{ color: {MUTED}; }}
    h1, h2, h3 {{ color: {NAVY}; }}
    .phase-note {{
        background-color: #FFF6E8; border: 1px solid {AMBER}; border-radius: 8px;
        padding: 10px 16px; color: {NAVY}; font-size: 0.92rem;
    }}
    .ai-answer {{
        background-color: white; border: 1px solid #DCE3EC; border-radius: 10px;
        padding: 16px 20px; color: {NAVY}; font-size: 1.02rem; line-height: 1.5;
    }}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=30)
def load_kpi() -> pd.DataFrame:
    try:
        con = get_connection(read_only=True)
    except Exception:
        return pd.DataFrame()  # DuckDB-Datei existiert noch nicht
    try:
        n = table_row_count(con, "kpi")
        df = kpi_dataframe(con) if n else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()  # Tabelle existiert noch nicht
    finally:
        con.close()
    return df


@st.cache_data(ttl=30)
def load_procurement() -> pd.DataFrame:
    try:
        con = get_connection(read_only=True)
    except Exception:
        return pd.DataFrame()
    try:
        n = table_row_count(con, "procurement")
        df = procurement_dataframe(con) if n else pd.DataFrame()
    except Exception:
        df = pd.DataFrame()
    finally:
        con.close()
    return df


@st.cache_data(ttl=30)
def rag_corpus_size() -> int:
    try:
        con = get_connection(read_only=True)
    except Exception:
        return 0
    try:
        n = table_row_count(con, "doc_chunks")
    except Exception:
        n = 0
    finally:
        con.close()
    return n


@st.cache_resource
def start_warmup() -> bool:
    """Laedt die Modelle im Hintergrund in den Speicher (kein Kaltstart bei der ersten Frage).
    Abschaltbar mit OLLAMA_WARMUP=0. Fehler werden ignoriert (Ollama evtl. noch nicht bereit)."""
    if os.environ.get("OLLAMA_WARMUP", "1") == "0":
        return False
    threading.Thread(target=lambda: llm.warmup(), daemon=True, name="ollama-warmup").start()
    return True


start_warmup()

df = load_kpi()
df_proc = load_procurement()
n_docs = rag_corpus_size()

# --------------------------------------------------------------- Sidebar ---
st.sidebar.markdown("### KI-Kennzahlenanalyse")
st.sidebar.caption("Prototyp — AI Engineering")
page = st.sidebar.radio(
    "Navigation",
    ["Systemuebersicht", "BI-Dashboard", "Reale Daten", "KI-Assistent", "Daten importieren"],
    label_visibility="collapsed",
)
st.sidebar.markdown("---")
status_kpi = "OK" if not df.empty else "keine Daten (generate_data.py ausfuehren)"
status_proc = "OK" if not df_proc.empty else "keine Daten (load_procurement_data.py ausfuehren)"
status_rag = f"{n_docs} Chunks" if n_docs else "kein Korpus (seed_rag_corpus.py ausfuehren)"
st.sidebar.markdown(
    f"<span style='font-size:0.78rem;'>DuckDB — kpi: {status_kpi}<br>"
    f"DuckDB — procurement: {status_proc}<br>"
    f"DuckDB — doc_chunks: {status_rag}<br>"
    f"Ollama-Host: {llm.OLLAMA_HOST}</span>",
    unsafe_allow_html=True,
)

# ============================================================ ÜBERSICHT ===
if page == "Systemuebersicht":
    st.title("KI-gestuetzte Analyse von Unternehmenskennzahlen")
    st.caption("Konzeption und Evaluation eines KI-gestuetzten Systems zur Analyse betrieblicher Kennzahlen")

    col1, col2 = st.columns([1.3, 1])
    with col1:
        st.markdown("#### Motivation")
        st.write(
            "Generative KI haelt zunehmend Einzug in BI-Werkzeuge (z. B. Power BI Copilot), "
            "meist cloudbasiert, kostenpflichtig und mit Datenschutzfragen verbunden. Diese "
            "Arbeit vergleicht einen klassischen BI-Ansatz mit einem lokal betriebenen, "
            "generativen KI-Assistenten (Ollama, mit RAG und Text-zu-SQL auf DuckDB) bei der "
            "Analyse betrieblicher Kennzahlen."
        )
        st.markdown("#### Forschungsfragen")
        st.markdown(
            "1. Inwieweit kann generative KI die Analyse und Interpretation betrieblicher "
            "Kennzahlen im Vergleich zu klassischen BI-Ansaetzen unterstuetzen?\n"
            "2. Wie zuverlaessig koennen Nutzer Unternehmensdaten mittels natuerlicher Sprache abfragen?"
        )
    with col2:
        st.markdown("#### Aktueller Stand (dieser Prototyp)")
        st.markdown(
            "- Synthetische Daten mit bekannter Ground Truth &#10003;\n"
            "- Klassisches BI-Dashboard (Streamlit + Plotly) &#10003;\n"
            "- Reale Kaggle-Daten als zusaetzliche Demo-Ansicht &#10003;\n"
            "- DuckDB als einzige Datenquelle (strukturiert + Vektorsuche) &#10003;\n"
            "- KI-Assistent: RAG + Text-zu-SQL + Ollama &#10003;\n"
            "- Vergleichende Evaluation &mdash; **in Vorbereitung**"
        )
        with st.expander("Ground Truth der Testdaten anzeigen"):
            st.markdown(
                "**Szenario A — Wettbewerbseinbruch Sued** (ab 03/2025): -25% Bestellungen\n\n"
                "**Szenario B — Kostenschock Hardware** (ab 06/2025): +30% Stueckkosten\n\n"
                "**Szenario C — Saisonalitaet** (Nov/Dez, jaehrlich): +38% Bestellungen "
                "(normales Muster, keine Anomalie)\n\n"
                "**Szenario D — Logistikstoerung Ost** (nur 08/2025): -40% Bestellungen, "
                "danach wieder normal (voruebergehendes Einzelereignis)\n\n"
                "Diese vier Szenarien sind sowohl in den Zahlen (`generate_data.py`) als auch "
                "in den Geschaeftsnotizen des RAG-Korpus (`business_notes.py`) hinterlegt."
            )

    st.markdown("#### Systemuebersicht (Architektur)")
    diagram = BASE_DIR / "assets" / "architecture_overview.png"
    if diagram.exists():
        st.image(str(diagram), use_container_width=True)
    else:
        st.warning("Diagramm nicht gefunden — bitte generate_architecture_diagram.py ausfuehren.")

    st.markdown(
        "<div class='phase-note'>DuckDB ist die einzige Datenquelle der Anwendung: die "
        "Tabelle <code>kpi</code> speist das BI-Dashboard, die Tabelle <code>doc_chunks</code> "
        "(Geschaeftsnotizen + Schema-Dokumentation, mit Embedding-Vektor) speist die RAG-Suche "
        "des KI-Assistenten. Beide Komponenten laufen containerisiert (Docker Compose) "
        "zusammen mit einem Ollama-Dienst fuer das lokale LLM.</div>",
        unsafe_allow_html=True,
    )

# ============================================================ DASHBOARD ===
elif page == "BI-Dashboard":
    st.title("BI-Dashboard — Unternehmenskennzahlen")

    if df.empty:
        st.warning("Keine Daten in DuckDB gefunden. Bitte `python3 generate_data.py` ausfuehren.")
        st.stop()

    st.sidebar.markdown("### Filter")
    years = sorted(df["date"].apply(lambda d: d.year).unique())
    regions = sorted(df["region"].unique())
    categories = sorted(df["category"].unique())

    sel_years = st.sidebar.multiselect("Jahr", years, default=years)
    sel_regions = st.sidebar.multiselect("Region", regions, default=regions)
    sel_categories = st.sidebar.multiselect("Kategorie", categories, default=categories)

    fdf = df[
        df["date"].apply(lambda d: d.year).isin(sel_years)
        & df["region"].isin(sel_regions)
        & df["category"].isin(sel_categories)
    ]
    if fdf.empty:
        st.warning("Keine Daten fuer die gewaehlten Filter.")
        st.stop()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Gesamtumsatz", f"{fdf['revenue'].sum():,.0f} €".replace(",", "."))
    c2.metric("Gesamtkosten", f"{fdf['costs'].sum():,.0f} €".replace(",", "."))
    c3.metric("Gesamtgewinn", f"{fdf['profit'].sum():,.0f} €".replace(",", "."))
    c4.metric("Bestellungen", f"{fdf['orders'].sum():,.0f}".replace(",", "."))

    st.markdown("&nbsp;")

    ts = fdf.groupby("date", as_index=False)[["revenue", "costs", "profit"]].sum()
    fig_ts = go.Figure()
    fig_ts.add_trace(go.Scatter(x=ts["date"], y=ts["revenue"], name="Umsatz", line=dict(color=DEEPBLUE, width=2.5)))
    fig_ts.add_trace(go.Scatter(x=ts["date"], y=ts["costs"], name="Kosten", line=dict(color=AMBER, width=2.5)))
    fig_ts.add_trace(go.Scatter(x=ts["date"], y=ts["profit"], name="Gewinn", line=dict(color=TEAL, width=2.5, dash="dot")))
    fig_ts.update_layout(title="Entwicklung ueber Zeit", template="plotly_white",
                          legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
                          margin=dict(l=10, r=10, t=60, b=10), height=380, colorway=PALETTE)
    st.plotly_chart(fig_ts, use_container_width=True)

    col_a, col_b = st.columns(2)
    with col_a:
        by_region = fdf.groupby("region", as_index=False)["revenue"].sum().sort_values("revenue")
        fig_r = px.bar(by_region, x="revenue", y="region", orientation="h",
                        title="Umsatz nach Region", color_discrete_sequence=[DEEPBLUE])
        fig_r.update_layout(template="plotly_white", margin=dict(l=10, r=10, t=60, b=10), height=320,
                             xaxis_title=None, yaxis_title=None)
        st.plotly_chart(fig_r, use_container_width=True)
    with col_b:
        by_cat = fdf.groupby("category", as_index=False)["revenue"].sum()
        fig_c = px.pie(by_cat, names="category", values="revenue", hole=0.55,
                        title="Umsatzanteil nach Kategorie", color_discrete_sequence=PALETTE)
        fig_c.update_layout(margin=dict(l=10, r=10, t=60, b=10), height=320)
        st.plotly_chart(fig_c, use_container_width=True)

    with st.expander("Rohdaten anzeigen"):
        st.dataframe(fdf.sort_values("date"), use_container_width=True, hide_index=True)

# ======================================================== REALE DATEN ===
elif page == "Reale Daten":
    import custom_tables
    import bi_context

    KAGGLE_LABEL = "Procurement KPI (Kaggle)"
    imported_sets = custom_tables.table_names()
    dataset = KAGGLE_LABEL
    if imported_sets:
        dataset = st.selectbox(
            "Datensatz", [KAGGLE_LABEL] + imported_sets, key="real_dataset",
            help="Der mitgelieferte Kaggle-Datensatz oder eine ueber „Daten importieren“ geladene Tabelle.")

    if dataset != KAGGLE_LABEL:
        # ---- generische Ansicht fuer importierte Tabellen --------------------------------
        tname = dataset
        info = bi_context.custom_columns(tname)
        numeric = [c for c in info["numeric"]
                   if not (c.startswith("unnamed") or c == "id" or c.endswith("_id") or c.endswith("_nr"))]
        date_col = info["dates"][0] if info["dates"] else None
        st.title(f"Reale Daten — {tname}")
        _con = get_connection(read_only=True)
        try:
            _src = _con.execute("SELECT source_file, row_count, col_count FROM user_tables WHERE name = ?",
                                [tname]).fetchone()
        finally:
            _con.close()
        st.caption(
            f"Importierte Tabelle (Quelle: {_src[0]}, {_src[1]:,} Zeilen, {_src[2]} Spalten). ".replace(",", ".")
            if _src else "Importierte Tabelle."
        )
        st.markdown(
            "<div class='phase-note'>Diese Tabelle wurde ueber <b>Daten importieren</b> geladen und hat "
            "<b>keine bekannte Ground Truth</b>. Die Ansicht dient dem Vergleich mit den Antworten des "
            "KI-Assistenten (Datenquelle = diese Tabelle).</div>", unsafe_allow_html=True)
        st.markdown("&nbsp;")

        st.sidebar.markdown("### Filter")
        where = []
        spec_filters = {}
        date_range = None
        for col, vals in list(info["cats"].items())[:6]:
            sel = st.sidebar.multiselect(col, vals, default=[], key=f"rf_{tname}_{col}",
                                         help="Leer = alle Werte")
            if sel:
                spec_filters[col] = sel
                where.append(bi_context._in_list(col, sel))
        if date_col:
            _con = get_connection(read_only=True)
            try:
                dmin, dmax = _con.execute(f'SELECT MIN("{date_col}"), MAX("{date_col}") FROM "{tname}"').fetchone()
            finally:
                _con.close()
            if dmin and dmax and dmin != dmax:
                rng = st.sidebar.date_input(f"Zeitraum ({date_col})", value=(dmin, dmax), min_value=dmin,
                                            max_value=dmax, key=f"rd_{tname}")
                if isinstance(rng, (list, tuple)) and len(rng) == 2:
                    date_range = (str(rng[0]), str(rng[1]))
                    where.append(f"\"{date_col}\" BETWEEN DATE '{rng[0]}' AND DATE '{rng[1]}'")
        wsql = f"WHERE {' AND '.join(where)} " if where else ""

        _con = get_connection(read_only=True)
        try:
            n_rows = _con.execute(f'SELECT COUNT(*) FROM "{tname}" {wsql}').fetchone()[0]
            kpis = []
            if n_rows and numeric:
                # Kennzahlen mit "Summen"-Charakter (Umsatz, Gewinn, Menge, ...) zuerst; Raten/Bewertungen/
                # Preise werden als Durchschnitt gezeigt (eine Summe waere dort bedeutungslos).
                AVG_HINTS = ("avg", "rating", "discount", "price", "days", "distance", "rate", "pct", "ratio")
                SUM_HINTS = ("sales", "revenue", "profit", "value", "amount", "cost", "quantity", "umsatz")
                ranked = sorted(numeric, key=lambda c: (0 if any(h in c for h in SUM_HINTS) else
                                                         2 if any(h in c for h in AVG_HINTS) else 1))
                top = ranked[:4]
                agg = _con.execute(
                    "SELECT " + ", ".join(f'SUM("{c}"), AVG("{c}")' for c in top) + f' FROM "{tname}" {wsql}'
                ).fetchone()
                kpis = [(c, agg[2 * i], agg[2 * i + 1], any(h in c for h in AVG_HINTS) and
                         not any(h in c for h in SUM_HINTS)) for i, c in enumerate(top)]
        finally:
            _con.close()
        if n_rows == 0:
            st.warning("Keine Daten fuer die gewaehlten Filter.")
            st.stop()

        def _fmt(v):
            return "–" if v is None else f"{v:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")

        cols = st.columns(1 + len(kpis))
        cols[0].metric("Zeilen", f"{n_rows:,}".replace(",", "."))
        for col, (name, total, mean, as_avg) in zip(cols[1:], kpis):
            if as_avg:
                col.metric(f"Ø {name}", _fmt(mean), help=f"Summe: {_fmt(total)}")
            else:
                col.metric(f"Σ {name}", _fmt(total), help=f"Durchschnitt: {_fmt(mean)}")
        st.markdown("&nbsp;")

        mc1, mc2, mc3 = st.columns(3)
        metrics = ["__rows__"] + numeric
        metric = mc1.selectbox("Kennzahl", metrics, key=f"rm_{tname}",
                               format_func=lambda k: "Anzahl Zeilen" if k == "__rows__" else k)
        agg_kind = mc2.selectbox("Aggregation", ["sum", "avg"], key=f"ra_{tname}",
                                 format_func=lambda k: "Summe" if k == "sum" else "Durchschnitt")
        groups = ["none"] + list(info["cats"])
        group = mc3.selectbox("Gruppierung", groups, key=f"rg_{tname}",
                              format_func=lambda k: "Gesamt" if k == "none" else k)
        base = {"kind": "custom", "table": tname, "metric": metric, "agg": agg_kind, "filters": spec_filters,
                "breakdown": group, "highlight": [], "marker": None, "marker_kind": None, "bands": [],
                "date_range": date_range}
        if date_col:
            fig_t, _d, _l = bi_context.build_figure({**base, "date_col": date_col})
            if fig_t is not None:
                st.plotly_chart(fig_t, use_container_width=True)
        cat_for_bar = group if group != "none" else next(iter(info["cats"]), None)
        if cat_for_bar:
            fig_b, _d, _l = bi_context.build_figure({**base, "date_col": None, "breakdown": cat_for_bar})
            if fig_b is not None:
                st.plotly_chart(fig_b, use_container_width=True)
        if not date_col:
            st.caption("Hinweis: Keine Datumsspalte erkannt (z. B. weil das Datum als Text vorliegt) — "
                       "daher kein Zeitverlauf.")

        with st.expander("Spalten und erkannte Typen"):
            _con = get_connection(read_only=True)
            try:
                st.dataframe(_con.execute(f'DESCRIBE "{tname}"').df()[["column_name", "column_type"]],
                             use_container_width=True, hide_index=True)
            finally:
                _con.close()
        with st.expander("Rohdaten anzeigen (erste 1.000 Zeilen der Auswahl)"):
            _con = get_connection(read_only=True)
            try:
                st.dataframe(_con.execute(f'SELECT * FROM "{tname}" {wsql}LIMIT 1000').df(),
                             use_container_width=True, hide_index=True)
            finally:
                _con.close()
        st.stop()

    st.title("Reale Daten — Procurement KPI Analysis Dataset (Kaggle)")
    st.caption(
        "Oeffentlicher, realer Datensatz (777 Bestellungen, 2022–2024) — dient einer "
        "realistischeren Demo/Praesentation zusaetzlich zu den synthetischen Testdaten."
    )
    st.markdown(
        "<div class='phase-note'>Dieser Datensatz hat <b>keine bekannte Ground Truth</b> "
        "fuer Ursachen (im Gegensatz zur Tabelle <code>kpi</code>). Er dient dem "
        "<b>Test auf realen Daten</b> (Korrektheit der Zahlen, Flexibilitaet, Zeit); Ursachen "
        "werden hier nur als Zusammenhaenge in den Daten erklaert. Quelle: "
        "<a href='https://www.kaggle.com/datasets/shahriarkabir/procurement-kpi-analysis-dataset' "
        "target='_blank'>Kaggle — Procurement KPI Analysis Dataset</a> (Lizenz vor "
        "Weiterverwendung pruefen).</div>",
        unsafe_allow_html=True,
    )
    st.markdown("&nbsp;")

    if df_proc.empty:
        st.warning("Keine Daten in DuckDB gefunden. Bitte `python3 load_procurement_data.py` ausfuehren.")
        st.stop()

    st.sidebar.markdown("### Filter")
    suppliers = sorted(df_proc["supplier"].unique())
    categories_p = sorted(df_proc["item_category"].unique())
    sel_suppliers = st.sidebar.multiselect("Lieferant", suppliers, default=suppliers)
    sel_categories_p = st.sidebar.multiselect("Warengruppe", categories_p, default=categories_p)

    fdp = df_proc[df_proc["supplier"].isin(sel_suppliers) & df_proc["item_category"].isin(sel_categories_p)]
    if fdp.empty:
        st.warning("Keine Daten fuer die gewaehlten Filter.")
        st.stop()

    delivered = fdp[fdp["order_status"] == "Delivered"]
    defect_rate = (
        delivered["defective_units"].sum() / delivered["quantity"].sum() * 100
        if delivered["quantity"].sum() else 0
    )
    compliance_rate = (fdp["compliance"] == "Yes").mean() * 100

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Bestellungen", f"{len(fdp):,}".replace(",", "."))
    c2.metric("Ø Lieferzeit", f"{fdp['lead_time_days'].mean():.1f} d",
              help="Tage zwischen Bestell- und Lieferdatum")
    c3.metric("Ø Fehlerquote", f"{defect_rate:.1f} %")
    c4.metric("Ø Einsparung", f"{fdp['cost_saving_pct'].mean():.1f} %",
              help="Einsparung durch Preisverhandlung gegenueber dem Listenpreis")
    c5.metric("Compliance", f"{compliance_rate:.1f} %")

    st.markdown("&nbsp;")

    col_a, col_b = st.columns(2)
    with col_a:
        status_counts = fdp["order_status"].value_counts().reset_index()
        status_counts.columns = ["order_status", "count"]
        fig_s = px.pie(status_counts, names="order_status", values="count", hole=0.55,
                        title="Bestellstatus-Verteilung", color_discrete_sequence=PALETTE)
        fig_s.update_layout(margin=dict(l=10, r=10, t=60, b=10), height=340)
        st.plotly_chart(fig_s, use_container_width=True)
    with col_b:
        by_supplier = fdp.groupby("supplier", as_index=False)["cost_saving_pct"].mean().sort_values("cost_saving_pct")
        fig_sup = px.bar(by_supplier, x="cost_saving_pct", y="supplier", orientation="h",
                          title="Ø Einsparung durch Verhandlung nach Lieferant (%)",
                          color_discrete_sequence=[DEEPBLUE])
        fig_sup.update_layout(template="plotly_white", margin=dict(l=10, r=10, t=60, b=10), height=340,
                               xaxis_title=None, yaxis_title=None)
        st.plotly_chart(fig_sup, use_container_width=True)

    orders_by_month = fdp.copy()
    orders_by_month["month"] = pd.to_datetime(orders_by_month["order_date"]).values.astype("datetime64[M]")
    ts_p = orders_by_month.groupby("month", as_index=False).size()
    fig_ts_p = go.Figure()
    fig_ts_p.add_trace(go.Scatter(x=ts_p["month"], y=ts_p["size"], name="Bestellungen",
                                   line=dict(color=DEEPBLUE, width=2.5)))
    fig_ts_p.update_layout(title="Bestellungen pro Monat", template="plotly_white",
                            margin=dict(l=10, r=10, t=60, b=10), height=340)
    st.plotly_chart(fig_ts_p, use_container_width=True)

    with st.expander("Rohdaten anzeigen"):
        st.dataframe(fdp.sort_values("order_date"), use_container_width=True, hide_index=True)

# ============================================================== IMPORT ===
elif page == "Daten importieren":
    import custom_tables

    st.title("Eigene Daten importieren (CSV / Excel)")
    st.caption(
        "Die Datei wird als Tabelle in dieselbe lokale DuckDB geladen. Spalten und Datentypen "
        "werden erkannt, aus der Struktur entsteht automatisch eine Schema-Beschreibung, die der "
        "KI-Assistent wie die eingebauten Tabellen nutzt. Die Daten verlassen den Rechner nicht."
    )
    up = st.file_uploader("Datei waehlen", type=["csv", "xlsx", "xls"])
    if up is not None:
        data = up.getvalue()
        sheet = None
        try:
            if up.name.lower().endswith((".xlsx", ".xls")):
                sheets = custom_tables.excel_sheets(data)
                sheet = st.selectbox("Tabellenblatt", sheets) if len(sheets) > 1 else sheets[0]
            raw = custom_tables.read_table_file(up.name, data, sheet)
            order_choice = st.selectbox(
                "Datumsformat bei mehrdeutigen Werten (z. B. 05-02-2014)",
                ["Automatisch erkennen", "Tag zuerst (TT-MM-JJJJ)", "Monat zuerst (MM-TT-JJJJ)"],
                help="Eindeutige Formate (JJJJ-MM-TT oder ein Tag > 12) werden immer automatisch erkannt. "
                     "Die Auswahl gilt nur, wenn Tag und Monat nicht unterscheidbar sind.")
            day_first = {"Automatisch erkennen": None, "Tag zuerst (TT-MM-JJJJ)": True,
                         "Monat zuerst (MM-TT-JJJJ)": False}[order_choice]
            typed = custom_tables.infer_types(custom_tables.clean_columns(raw), day_first=day_first)
        except Exception as e:
            st.error(f"Datei konnte nicht gelesen werden: {e}")
            typed = None
        if typed is not None:
            default_name = custom_tables.sanitize_table_name(Path(up.name).stem)
            tname = st.text_input("Tabellenname", value=default_name)
            overwrite = st.checkbox("Vorhandene Tabelle mit diesem Namen ersetzen", value=False)
            st.markdown(f"**Vorschau** — {len(typed)} Zeilen, {typed.shape[1]} Spalten")
            st.dataframe(typed.head(10), use_container_width=True, hide_index=True)
            st.caption("Erkannte Typen: " + ", ".join(f"{c} ({t})" for c, t in
                                                      zip(typed.columns, typed.dtypes.astype(str))))
            for _c, _note in typed.attrs.get("date_info", {}).items():
                if "MEHRDEUTIG" in _note:
                    st.warning(f"Datumsspalte „{_c}“: {_note}. Bitte die Vorschau pruefen oder oben das Format waehlen.")
                else:
                    st.caption(f"Datumsspalte „{_c}“ erkannt: {_note}")
            if st.button("Importieren", type="primary"):
                box = st.empty()
                try:
                    res = custom_tables.import_dataframe(
                        raw, tname, up.name, overwrite=overwrite, day_first=day_first,
                        on_status=lambda m: box.info(m))
                    box.success(f"Tabelle „{res['name']}“ importiert: {res['rows']} Zeilen, "
                                f"{res['cols']} Spalten, {res['docs']} Schema-Beschreibungen indiziert.")
                    rag_corpus_size.clear()
                except Exception as e:
                    box.error(f"Import fehlgeschlagen: {e}")

    st.markdown("### Importierte Tabellen")
    try:
        _con = get_connection(read_only=True)
        try:
            imported = custom_tables.list_tables(_con)
        finally:
            _con.close()
    except Exception:
        imported = []
    if not imported:
        st.caption("Noch keine Tabellen importiert.")
    for t in imported:
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"**{t['name']}** — {t['rows']} Zeilen, {t['cols']} Spalten · Quelle: {t['source_file']}")
        if c2.button("Entfernen", key=f"drop_{t['name']}"):
            custom_tables.drop_table(t["name"])
            rag_corpus_size.clear()
            st.rerun()
    st.markdown(
        "<div class='phase-note'>Hinweis: Die KI-Abfragen laufen in einer Sandbox (nur SELECT, "
        "kein Dateizugriff). Fuer den Assistenten werden nur Spaltennamen, Typen und wenige "
        "Beispielwerte als Beschreibung gespeichert.</div>", unsafe_allow_html=True)

# ============================================================ ASSISTENT ===
elif page == "KI-Assistent":
    import custom_tables
    import bi_context

    st.title("KI-Assistent — Fragen in natuerlicher Sprache")
    st.caption(
        "RAG (Geschaeftsnotizen + Schema-Docs) + Text-zu-SQL + Ollama, alles lokal auf DuckDB. "
        "Beantwortet Fragen zu den synthetischen Testdaten (Tabelle kpi, mit Ground Truth), zu "
        "den realen Kaggle-Daten (Tabelle procurement, Warum-Fragen ueber Zusammenhaenge in den "
        "Daten) und zu importierten CSV/Excel-Tabellen. Rechts siehst du zur Frage die passende "
        "BI-Ansicht zum direkten Vergleich."
    )

    if df.empty and df_proc.empty:
        st.warning(
            "Keine Daten in DuckDB — bitte `python3 generate_data.py` und/oder "
            "`python3 load_procurement_data.py` ausfuehren."
        )
    if n_docs == 0:
        st.warning("Kein RAG-Korpus indiziert — bitte `python3 seed_rag_corpus.py` ausfuehren.")

    example = "Warum ist der Umsatz in der Region Sued seit Maerz 2025 gesunken?"
    example2 = "Welcher Lieferant hat die hoechste durchschnittliche Fehlerquote?"

    imported_names = custom_tables.table_names()
    source_options = ["Automatisch", "kpi", "procurement"] + imported_names
    source_choice = st.selectbox(
        "Datenquelle", source_options,
        help="„Automatisch“ erkennt die Tabelle aus der Frage; sonst wird die Tabelle fest vorgegeben.")
    force_table = None if source_choice == "Automatisch" else source_choice

    # Frage + Ergebnis liegen in st.session_state: so bleibt die letzte Antwort
    # erhalten, wenn man zum BI-Dashboard wechselt (Vergleich) und zurueckkehrt.
    def run_question(q: str) -> None:
        with st.spinner("Der Assistent denkt nach (RAG-Suche, SQL-Generierung, Ausfuehrung, Antwortsynthese)..."):
            try:
                import assistant
                st.session_state["ai_result"] = assistant.answer_question(q, force_table=force_table)
                st.session_state["ai_error"] = None
            except Exception as e:
                st.session_state["ai_result"] = None
                st.session_state["ai_error"] = f"Fehler bei der Verarbeitung: {e}"
        st.session_state["ai_last_question"] = q

    # Auswahl einer Rueckfrage-Option (Button) -> Frage direkt ausfuehren
    # Das Eingabefeld hat einen festen key und liegt in einem Formular: Der eingefuegte Text wird erst
    # bei Enter / "Fragen" uebernommen. Ohne key+Formular setzte Streamlit das Feld beim Klick auf den
    # Button auf die vorherige Frage zurueck.
    if "ai_question_input" not in st.session_state:
        st.session_state["ai_question_input"] = st.session_state.get("ai_last_question", "")
    pending = st.session_state.pop("ai_pending_q", None)
    if pending:
        st.session_state["ai_question_input"] = pending
        run_question(pending)

    with st.form("ai_ask_form", border=False):
        question = st.text_input("Deine Frage", key="ai_question_input", placeholder=example)
        st.caption(f"Beispiel zu realen Daten: „{example2}“")
        ask = st.form_submit_button("Fragen", type="primary",
                                    disabled=((df.empty and df_proc.empty) or n_docs == 0))
    if ask and question.strip():
        run_question(question.strip())

    if st.session_state.get("ai_error"):
        st.error(st.session_state["ai_error"])
    result = st.session_state.get("ai_result")

    def render_bi_panel(res) -> None:
        """Rechte Spalte: BI-Diagramm mit aus der Frage abgeleiteten Filtern (anpassbar)."""
        st.markdown("#### BI-Ansicht")
        try:
            q_used = st.session_state.get("ai_last_question", "")
            spec = bi_context.derive_view(q_used, getattr(res, "table", None), getattr(res, "periods", None))
            if spec is None:
                st.caption("Fuer diese Frage ist keine BI-Ansicht verfuegbar.")
                return
            key = hashlib.md5(f"{q_used}|{spec['table']}".encode()).hexdigest()[:8]
            opts = bi_context.options_for(spec)
            st.caption("Aus der Frage abgeleitet: " + bi_context.describe_filters(spec))
            if spec["kind"] == "kpi":
                m = list(bi_context.KPI_METRICS)
                spec["metric"] = st.selectbox("Kennzahl", m, index=m.index(spec["metric"]), key=f"m_{key}",
                                              format_func=lambda k: bi_context.KPI_METRICS[k][0])
                spec["regions"] = st.multiselect("Region", opts["regions"], key=f"r_{key}")
                spec["categories"] = st.multiselect("Kategorie", opts["categories"],
                                                    default=spec["categories"], key=f"c_{key}")
                spec["years"] = st.multiselect("Jahr", opts["years"], key=f"y_{key}")
                bd = list(bi_context.BREAKDOWNS["kpi"])
                spec["breakdown"] = st.selectbox("Aufteilung", bd, index=bd.index(spec["breakdown"]),
                                                 key=f"b_{key}", format_func=lambda k: bi_context.BREAKDOWNS["kpi"][k])
            elif spec["kind"] == "procurement":
                m = list(bi_context.PROC_METRICS)
                spec["metric"] = st.selectbox("Kennzahl", m, index=m.index(spec["metric"]), key=f"m_{key}",
                                              format_func=lambda k: bi_context.PROC_METRICS[k][0])
                spec["suppliers"] = st.multiselect("Lieferant", opts["suppliers"], key=f"s_{key}")
                spec["item_categories"] = st.multiselect("Warengruppe", opts["item_categories"],
                                                         default=spec["item_categories"], key=f"w_{key}")
                spec["years"] = st.multiselect("Jahr", opts["years"], key=f"y_{key}")
                bd = list(bi_context.BREAKDOWNS["procurement"])
                spec["breakdown"] = st.selectbox("Aufteilung", bd, index=bd.index(spec["breakdown"]),
                                                 key=f"b_{key}",
                                                 format_func=lambda k: bi_context.BREAKDOWNS["procurement"][k])
            else:
                nums = ["__rows__"] + opts["numeric"]
                cur = spec["metric"] if spec["metric"] in nums else "__rows__"
                spec["metric"] = st.selectbox("Kennzahl", nums, index=nums.index(cur), key=f"m_{key}",
                                              format_func=lambda k: "Anzahl Zeilen" if k == "__rows__" else k)
                spec["agg"] = st.selectbox("Aggregation", ["sum", "avg"], key=f"a_{key}",
                                           format_func=lambda k: "Summe" if k == "sum" else "Durchschnitt")
                for col, vals in opts["cats"].items():
                    spec["filters"][col] = st.multiselect(col, vals, default=spec["filters"].get(col, []),
                                                          key=f"f_{col}_{key}")
                cats = ["none"] + list(opts["cats"])
                cur = spec["breakdown"] if spec["breakdown"] in cats else "none"
                spec["breakdown"] = st.selectbox("Aufteilung", cats, index=cats.index(cur), key=f"b_{key}",
                                                 format_func=lambda k: "Gesamt" if k == "none" else k)
            fig, data, label = bi_context.build_figure(spec)
            if fig is None:
                st.info(label)
            else:
                st.plotly_chart(fig, use_container_width=True)
            if spec.get("mentioned_years") and spec["kind"] != "custom" and not spec.get("years"):
                st.caption("Tipp: Mit dem Jahr-Filter kannst du den Zeitraum der Frage eingrenzen.")
        except Exception as e:  # die Vergleichsansicht darf die Antwort nie blockieren
            st.caption(f"BI-Ansicht nicht verfuegbar ({e}).")

    if result and result.clarification:
        st.warning(result.clarification["message"])
        for i, opt in enumerate(result.clarification["options"]):
            if st.button(opt["label"], key=f"clar_{i}"):
                st.session_state["ai_pending_q"] = opt["question"]
                st.rerun()
    elif result:
        col_ai, col_bi = st.columns([1, 1], gap="large")
        with col_ai:
            st.markdown("#### Antwort des KI-Assistenten")
            st.markdown(f"<div class='ai-answer'>{result.answer}</div>", unsafe_allow_html=True)
            if result.warning:
                st.info(f"Hinweis: {result.warning}")
            if result.timings:
                parts = " · ".join(f"{k}: {v:.1f} s" for k, v in result.timings.items())
                st.caption(f"Dauer — {parts} · gesamt: {sum(result.timings.values()):.1f} s")

            with st.expander("Generierte SQL-Abfrage (Nachvollziehbarkeit)"):
                if result.sql:
                    st.code(result.sql, language="sql")
                if result.sql_result_preview:
                    st.text(result.sql_result_preview)

            if result.sources:
                with st.expander("Verwendete Quellen (RAG)"):
                    for s in result.sources:
                        dist = "fest zugeordnet" if s["distance"] is None else f"Distanz: {s['distance']:.3f}"
                        st.markdown(f"**{s['source']}** _({dist})_")
                        st.write(s["content"])
                        st.markdown("---")
        with col_bi:
            render_bi_panel(result)

    st.markdown(
        f"<div class='phase-note'>Beispiel: „{example}“ — der Assistent sucht per Vektorsuche "
        "passende interne Notizen, generiert daraus und aus der Schema-Dokumentation eine "
        "DuckDB-Abfrage, fuehrt sie schreibgeschuetzt aus und formuliert die Antwort.</div>",
        unsafe_allow_html=True,
    )
