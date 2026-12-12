"""Generates the updated architecture / system-overview diagram (Systemuebersicht)
reflecting the DuckDB + RAG + Docker architecture. Saved to ./assets/ (next to
this script) — used by the Systemuebersicht page and, via the docker-compose
volume mount on app/assets, also available on the host for reuse in slides.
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

fig, ax = plt.subplots(figsize=(11.5, 7.3), dpi=200)
ax.set_xlim(0, 11.5)
ax.set_ylim(0, 7.3)
ax.axis("off")
fig.patch.set_facecolor(WHITE)
ax.set_facecolor(WHITE)


def box(x, y, w, h, text, color, textcolor=WHITE, fontsize=11.5, sub=None):
    b = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                        linewidth=0, facecolor=color, zorder=3)
    ax.add_patch(b)
    if sub:
        ax.text(x + w / 2, y + h / 2 + 0.19, text, ha="center", va="center",
                 color=textcolor, fontsize=fontsize, fontweight="bold", zorder=4)
        ax.text(x + w / 2, y + h / 2 - 0.20, sub, ha="center", va="center",
                 color=textcolor, fontsize=fontsize - 3.3, zorder=4, alpha=0.9)
    else:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                 color=textcolor, fontsize=fontsize, fontweight="bold", zorder=4)


def dashed_frame(x, y, w, h, label, color=MUTED):
    b = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                        linewidth=1.6, edgecolor=color, facecolor="none",
                        linestyle=(0, (5, 3)), zorder=1)
    ax.add_patch(b)
    ax.text(x + 0.15, y + h - 0.05, label, ha="left", va="top", color=color,
            fontsize=9.5, fontweight="bold", style="italic", zorder=1)


def arrow(x1, y1, x2, y2, color=MUTED):
    a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=13,
                         linewidth=1.6, color=color, zorder=2, shrinkA=0, shrinkB=0)
    ax.add_patch(a)


# Top: sources feeding DuckDB
box(1.4, 6.05, 2.8, 0.85, "Synthetische\nKennzahlen", NAVY, fontsize=9.5,
    sub="generate_data.py → kpi")
box(4.35, 6.05, 2.8, 0.85, "Geschaeftsnotizen +\nSchema-Docs", NAVY, fontsize=9.5,
    sub="seed_rag_corpus.py → doc_chunks")
box(7.3, 6.05, 2.8, 0.85, "Reale Kaggle-Daten\n(Procurement)", NAVY, fontsize=9.5,
    sub="load_procurement_data.py → procurement")

arrow(2.8, 6.05, 2.8, 5.65, NAVY)
arrow(5.75, 6.05, 5.75, 5.65, NAVY)
arrow(8.7, 6.05, 8.7, 5.65, NAVY)

# DuckDB central box
box(2.1, 4.75, 7.3, 0.9, "DuckDB (kennzahlen.duckdb)", DEEPBLUE,
    sub="Strukturiert (kpi, procurement)  +  Vektor-Suche (doc_chunks, array_cosine_distance)",
    fontsize=11)

arrow(2.8, 4.75, 2.8, 4.15, MUTED)
arrow(8.7, 4.75, 8.7, 4.15, MUTED)
ax.plot([2.8, 8.7], [4.15, 4.15], color=MUTED, linewidth=1.4, zorder=2)
arrow(2.8, 4.15, 2.8, 3.7, MUTED)
arrow(8.7, 4.15, 8.7, 3.7, MUTED)

# Docker compose frame around app + ollama
dashed_frame(0.35, 1.55, 10.8, 2.15, "Docker Compose")

# Left: classic BI (in "app" container)
box(0.6, 1.75, 5.0, 1.55, "Klassisches BI-Dashboard", TEAL,
    sub="Streamlit + Plotly  —  Container: app")

# Right: AI assistant (in "app" container, calls "ollama" container)
box(6.0, 1.75, 5.0, 1.55, "KI-Assistent", AMBER, textcolor=NAVY,
    sub="RAG + Text-zu-SQL + Ollama (lokal)  —  Container: app + ollama")

arrow(3.1, 1.75, 3.1, 1.15, MUTED)
arrow(8.5, 1.75, 8.5, 1.15, MUTED)
ax.plot([3.1, 8.5], [1.15, 1.15], color=MUTED, linewidth=1.4, zorder=2)
arrow(5.8, 1.15, 5.8, 0.75, MUTED)

box(3.3, 0.05, 5.0, 0.7, "Vergleichende Evaluation", NAVY,
    sub="Genauigkeit • Time-to-Insight • Zuverlaessigkeit", fontsize=11)

plt.tight_layout()

out_dir = Path(__file__).parent / "assets"
out_dir.mkdir(exist_ok=True)
fig.savefig(out_dir / "architecture_overview.png", dpi=200, bbox_inches="tight", facecolor=WHITE)
fig.savefig(out_dir / "architecture_overview.svg", bbox_inches="tight", facecolor=WHITE)

print(f"OK: architecture_overview.(png|svg) geschrieben nach {out_dir}")
