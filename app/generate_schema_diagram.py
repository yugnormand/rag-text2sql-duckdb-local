"""Erzeugt ein Datenbankschema-Diagramm (ER-artig) fuer die hybride DuckDB
(kennzahlen.duckdb): 3 unabhaengige Tabellen ohne Fremdschluessel — kpi
(synthetisch, Ground Truth), procurement (real, Kaggle) und doc_chunks
(RAG-Korpus). doc_chunks ist nur semantisch (per Vektorsuche) mit den
Schema-Docs beider anderen Tabellen verknuepft, nicht relational.

Nuetzlich zur Dokumentation der Datenbankstruktur.

Usage:
    python3 generate_schema_diagram.py
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
from pathlib import Path

NAVY = "#21295C"
DEEPBLUE = "#065A82"
TEAL = "#1C7293"
AMBER = "#E8A33D"
MUTED = "#5B6B87"
WHITE = "#FFFFFF"
ROWBG = "#F5F7FA"

# (Spaltenname, Typ, Hinweis)
KPI_COLS = [
    ("date", "DATE", "PK-artig, 1. d. Monats"),
    ("region", "VARCHAR", "Nord/Sued/Ost/West"),
    ("category", "VARCHAR", "Hardware/Software/…"),
    ("orders", "INTEGER", ""),
    ("revenue", "DOUBLE", "€"),
    ("costs", "DOUBLE", "€"),
    ("profit", "DOUBLE", "= revenue - costs"),
]

PROCUREMENT_COLS = [
    ("po_id", "VARCHAR", "PK"),
    ("supplier", "VARCHAR", "5 Lieferanten"),
    ("order_date", "DATE", ""),
    ("delivery_date", "DATE", "NULL moeglich"),
    ("item_category", "VARCHAR", "5 Warengruppen"),
    ("order_status", "VARCHAR", "Delivered/Pending/…"),
    ("quantity", "INTEGER", ""),
    ("unit_price", "DOUBLE", "USD"),
    ("negotiated_price", "DOUBLE", "USD"),
    ("defective_units", "DOUBLE", "NULL moeglich"),
    ("compliance", "VARCHAR", "Yes/No"),
    ("lead_time_days", "DOUBLE", "abgeleitet"),
    ("cost_saving_pct", "DOUBLE", "abgeleitet"),
]

DOC_CHUNKS_COLS = [
    ("id", "INTEGER", "PK"),
    ("doc_type", "VARCHAR", "business_note/schema_doc"),
    ("source", "VARCHAR", "Titel/Referenz"),
    ("content", "TEXT", ""),
    ("embedding", "FLOAT[768]", "nomic-embed-text"),
]


def table_box(ax, x, y, w, header_h, row_h, title, subtitle, cols, header_color):
    n = len(cols)
    total_h = header_h + n * row_h

    outer = FancyBboxPatch((x, y - total_h), w, total_h,
                            boxstyle="round,pad=0.015,rounding_size=0.08",
                            linewidth=1.1, edgecolor=header_color, facecolor=WHITE, zorder=2)
    ax.add_patch(outer)

    head = FancyBboxPatch((x, y - header_h), w, header_h,
                           boxstyle="round,pad=0.015,rounding_size=0.08",
                           linewidth=0, facecolor=header_color, zorder=3)
    ax.add_patch(head)
    # Ecken unten der Kopfzeile eckig wirken lassen (Overlay)
    ax.add_patch(plt.Rectangle((x, y - header_h), w, header_h * 0.35,
                                facecolor=header_color, edgecolor="none", zorder=3))

    ax.text(x + w / 2, y - header_h * 0.42, title, ha="center", va="center",
            color=WHITE, fontsize=11.5, fontweight="bold", zorder=4)
    ax.text(x + w / 2, y - header_h * 0.82, subtitle, ha="center", va="center",
            color=WHITE, fontsize=7.8, zorder=4, alpha=0.92)

    for i, (name, typ, note) in enumerate(cols):
        ry = y - header_h - (i + 1) * row_h
        if i % 2 == 1:
            ax.add_patch(plt.Rectangle((x, ry), w, row_h, facecolor=ROWBG,
                                        edgecolor="none", zorder=2.5))
        ax.text(x + 0.12, ry + row_h / 2, name, ha="left", va="center",
                color=NAVY, fontsize=8.3, fontweight="bold", zorder=4, family="monospace")
        ax.text(x + w * 0.46, ry + row_h / 2, typ, ha="left", va="center",
                color=DEEPBLUE, fontsize=7.6, zorder=4, family="monospace")
        if note:
            ax.text(x + w - 0.12, ry + row_h / 2, note, ha="right", va="center",
                    color=MUTED, fontsize=6.8, zorder=4, style="italic")

    return total_h


def dashed_arrow(ax, x1, y1, x2, y2, color=MUTED, label=None):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11,
                         linewidth=1.3, color=color, linestyle=(0, (4, 3)), zorder=1,
                         shrinkA=0, shrinkB=0)
    ax.add_patch(a)
    if label:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        ax.text(mx, my + 0.08, label, ha="center", va="bottom", color=color,
                fontsize=6.8, style="italic", zorder=4)


fig, ax = plt.subplots(figsize=(11.5, 7.3), dpi=200)
ax.set_xlim(0, 11.5)
ax.set_ylim(0.65, 8.6)
ax.axis("off")
fig.patch.set_facecolor(WHITE)
ax.set_facecolor(WHITE)

ax.text(0.1, 8.35, "Datenbankschema — kennzahlen.duckdb (hybrid: synthetisch + real + RAG)",
        ha="left", va="top", fontsize=13.5, fontweight="bold", color=NAVY)
ax.text(0.1, 8.05, "3 unabhaengige Tabellen, keine Fremdschluessel — doc_chunks ist nur "
                    "semantisch (Vektorsuche) mit den Schema-Docs von kpi/procurement verknuepft.",
        ha="left", va="top", fontsize=8.5, color=MUTED)

row_h = 0.235
header_h = 0.62

h_kpi = table_box(ax, 0.3, 7.55, 4.9, header_h, row_h,
                   "kpi", "synthetisch · Ground Truth · 384 Zeilen", KPI_COLS, NAVY)
h_proc = table_box(ax, 5.6, 7.55, 5.6, header_h, row_h,
                    "procurement", "real (Kaggle) · ohne Ursachen · 777 Zeilen", PROCUREMENT_COLS, TEAL)

doc_y_top = 7.55 - max(h_kpi, h_proc) - 0.55
h_doc = table_box(ax, 2.6, doc_y_top, 5.6, header_h, row_h,
                   "doc_chunks", "RAG-Korpus · Geschaeftsnotizen + Schema-Docs · 13 Zeilen",
                   DOC_CHUNKS_COLS, AMBER)

dashed_arrow(ax, 5.4, doc_y_top + 0.15, 2.9, 7.55 - h_kpi - 0.08, AMBER, "beschreibt (semantisch)")
dashed_arrow(ax, 5.9, doc_y_top + 0.15, 8.3, 7.55 - h_proc - 0.08, AMBER, "beschreibt (semantisch)")

ax.text(0.1, doc_y_top - h_doc - 0.35,
        "Hinweis: kpi und procurement sind bewusst getrennt (unterschiedliche Domaenen/Grains). "
        "Der KI-Assistent waehlt die Zieltabelle je Frage anhand des per RAG gefundenen Schema-Docs.",
        ha="left", va="top", fontsize=7.6, color=MUTED, style="italic")

plt.tight_layout()

out_dir = Path(__file__).parent / "assets"
out_dir.mkdir(exist_ok=True)
fig.savefig(out_dir / "database_schema.png", dpi=200, bbox_inches="tight", facecolor=WHITE)
fig.savefig(out_dir / "database_schema.svg", bbox_inches="tight", facecolor=WHITE)

print(f"OK: database_schema.(png|svg) geschrieben nach {out_dir}")
