"""
Import eigener Dateien (CSV / Excel) als zusaetzliche Tabellen in DuckDB.

Warum: Der KI-Assistent soll nicht nur auf den beiden mitgelieferten Tabellen
(`kpi`, `procurement`) arbeiten, sondern auf beliebigen tabellarischen Daten
des Nutzers — das ist der Kern der geforderten Flexibilitaet. Ablauf:

  1. Datei einlesen, Spalten bereinigen, Typen erkennen (Zahlen, Datum, Text).
  2. Aus der Tabelle automatisch Schema-Dokumentation erzeugen (Spalten, Typen,
     Wertebereiche, erlaubte Textwerte, Beispielzeile) — analog zu schema_docs.py.
  3. Die Beschreibungen per Ollama einbetten und in `doc_chunks` ablegen; die
     Tabelle selbst wird in DuckDB angelegt und in `user_tables` registriert.

Importierte Tabellen haben keine Geschaeftsnotizen und keine Treiberanalyse:
Der Assistent beantwortet Fragen dort per Text-zu-SQL und formuliert die
Antwort aus dem Abfrageergebnis.

Alles bleibt lokal (DuckDB-Datei, lokales Ollama).
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import duckdb
import pandas as pd

from db import EMBED_DIM, get_connection, init_schema

REGISTRY = "user_tables"
# Praefix der automatisch erzeugten Schema-Docs in doc_chunks. Der RAG-Seed
# (seed_corpus) und der Entrypoint lassen Eintraege mit diesem Praefix unangetastet.
IMPORT_PREFIX = "Schema — Import "
RESERVED_NAMES = {"kpi", "procurement", "doc_chunks", REGISTRY}
# SQL-Woerter, die als Tabellenname unquoted Probleme machen wuerden.
RISKY_NAMES = {"select", "from", "where", "group", "order", "table", "index", "user", "date",
               "values", "limit", "union", "join", "having", "case", "when", "end", "by", "as",
               "all", "null", "true", "false", "default", "primary", "key", "view"}
MAX_ROWS = 500_000
MAX_COLUMNS = 80
COLUMNS_PER_DOC = 30
MAX_DISTINCT_LISTED = 15

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "ae", "Ö": "oe", "Ü": "ue", "ß": "ss"})


# --------------------------------------------------------------- Namen ------
def sanitize_identifier(text: str, fallback: str = "spalte") -> str:
    """Wandelt beliebigen Text in einen sicheren SQL-Bezeichner ([a-z0-9_])."""
    s = str(text).translate(_UMLAUTS).lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = f"{fallback}_{s}"
    return s[:50]


def sanitize_table_name(name: str) -> str:
    base = sanitize_identifier(Path(str(name)).stem, fallback="tabelle")[:40]
    if base in RESERVED_NAMES or base in RISKY_NAMES:
        base = f"{base}_daten"
    return base


def clean_columns(df: pd.DataFrame) -> pd.DataFrame:
    seen: dict[str, int] = {}
    new = []
    for c in df.columns:
        ident = sanitize_identifier(c)
        seen[ident] = seen.get(ident, 0) + 1
        new.append(ident if seen[ident] == 1 else f"{ident}_{seen[ident]}")
    out = df.copy()
    out.columns = new
    return out


# ------------------------------------------------------- Einlesen / Typen ---
def excel_sheets(data: bytes) -> list[str]:
    return pd.ExcelFile(io.BytesIO(data)).sheet_names


def read_table_file(filename: str, data: bytes, sheet: str | int | None = None) -> pd.DataFrame:
    """Liest CSV (Trennzeichen automatisch) oder Excel (.xlsx/.xls, ein Blatt)."""
    ext = Path(filename).suffix.lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(io.BytesIO(data), sheet_name=sheet if sheet is not None else 0, dtype=object)
    elif ext in (".csv", ".txt", ".tsv"):
        text = None
        for enc in ("utf-8-sig", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        first = text.splitlines()[0] if text and text.strip() else ""
        counts = {s: first.count(s) for s in (";", ",", "\t", "|")}
        sep = max(counts, key=counts.get) if any(counts.values()) else ","
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False,
                         na_values=["", "NA", "N/A", "NaN", "nan", "null", "NULL", "None"])
    else:
        raise ValueError(f"Dateityp '{ext}' wird nicht unterstuetzt (erlaubt: .csv, .xlsx, .xls).")
    df = df.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if df.shape[1] == 0 or df.shape[0] == 0:
        raise ValueError("Die Datei enthaelt keine Daten.")
    return df


_DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S",
                 "%d.%m.%Y %H:%M", "%d.%m.%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
_NUM_STRIP = re.compile(r"(?i)\s|€|\$|eur$|usd$|%")


def _to_number(series: pd.Series) -> pd.Series | None:
    """Wandelt Textspalten mit Zahlen (auch deutsches Format 1.234,56) um; sonst None."""
    t = series.astype("string").str.strip()
    nn = t.dropna()
    if nn.empty:
        return None
    c = nn.str.replace(_NUM_STRIP, "", regex=True)
    german_dec = c.str.fullmatch(r"-?\d{1,3}(\.\d{3})*,\d+|-?\d+,\d+")
    german_thou = c.str.fullmatch(r"-?\d{1,3}(\.\d{3}){2,}|-?\d{1,3}\.\d{3}")
    plain = c.str.fullmatch(r"-?\d+(\.\d+)?")
    ok = german_dec | plain | german_thou
    if not bool(ok.all()):
        return None
    use_german = bool(german_dec.any()) or bool(c.str.count(r"\.").gt(1).any())
    full = t.str.replace(_NUM_STRIP, "", regex=True)
    if use_german:
        full = full.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    num = pd.to_numeric(full, errors="coerce")
    if num.notna().sum() != len(nn):
        return None
    if (num.dropna() % 1 == 0).all() and num.abs().max() < 2**53:
        return num.astype("Int64")
    return num.astype("float64")


# Zahl(en) mit gleichem Trenner (. / -) und optionaler Uhrzeit: 23.03.2024, 3/23/2024, 2024-03-23 12:00:00
_NUMERIC_DATE_RE = re.compile(
    r"^(\d{1,4})([./-])(\d{1,2})\2(\d{1,4})(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?)?$")
_MONTH_NAME_FORMATS = ("%d %b %Y", "%d %B %Y", "%d. %B %Y", "%b %d, %Y", "%B %d, %Y", "%d-%b-%Y", "%d-%b-%y")


def _decide_order(a: pd.Series, b: pd.Series, day_first: bool | None) -> tuple[str, str] | None:
    """Entscheidet bei Werten wie 05-02-2014, ob die erste Zahl der Tag (DMY) oder der Monat (MDY)
    ist. Reihenfolge der Entscheidung: (1) manuelle Vorgabe, (2) ein Wert > 12 verraet den Tag,
    (3) Spalte ist nach Datum sortiert: die Zahl, die sich seltener aendert, ist der Monat,
    (4) sonst Tag zuerst (deutsche Konvention) und als "mehrdeutig" markieren.
    Rueckgabe: ("DMY"|"MDY", Begruendung) oder None (keine gueltige Datumsspalte)."""
    if day_first is not None:
        return ("DMY" if day_first else "MDY"), "manuell vorgegeben"
    a_big, b_big = bool((a > 12).any()), bool((b > 12).any())
    if a_big and b_big:
        return None
    if a_big:
        return "DMY", "eindeutig, da erste Zahl > 12"
    if b_big:
        return "MDY", "eindeutig, da zweite Zahl > 12"
    ca, cb = int((a != a.shift()).sum()), int((b != b.shift()).sum())
    if ca * 2 <= cb:
        return "MDY", "aus der Zeilenreihenfolge abgeleitet (erste Zahl wechselt seltener = Monat)"
    if cb * 2 <= ca:
        return "DMY", "aus der Zeilenreihenfolge abgeleitet (zweite Zahl wechselt seltener = Monat)"
    return "DMY", "MEHRDEUTIG, Tag zuerst angenommen"


def _to_date(series: pd.Series, name_hint: bool, day_first: bool | None = None):
    """Erkennt Datumsspalten in Text. Rueckgabe (Zeitreihe, Format-Hinweis) oder None.
    Unterstuetzt: ISO, TT.MM.JJJJ, TT-MM-JJJJ, MM/TT/JJJJ (Reihenfolge wird aus den Daten abgeleitet),
    2-stellige Jahre (nur bei Spaltennamen wie 'datum'), Uhrzeit, Monatsnamen, JJJJMMTT (nur mit Namenshinweis)."""
    t = series.astype("string").str.strip()
    nn = t.dropna()
    if nn.empty:
        return None
    need = 0.9 * len(nn)

    def accept(parsed: pd.Series) -> bool:
        ok = int(parsed.notna().sum())
        return ok >= need and (name_hint or ok == len(nn))

    m = nn.str.extract(_NUMERIC_DATE_RE)
    hit = m[0].notna()
    if int(hit.sum()) >= need:
        mm = m[hit]
        n1, n2, n3 = (pd.to_numeric(mm[0]), pd.to_numeric(mm[2]), pd.to_numeric(mm[3]))
        if (mm[0].str.len() == 4).all():  # JJJJ-MM-TT
            year, month, day, note = n1, n2, n3, "JJJJ-MM-TT — eindeutig"
        else:
            if (mm[3].str.len() == 4).all():
                year = n3
            elif name_hint and (mm[3].str.len() == 2).all():
                year = n3.where(n3 > 68, n3 + 2000).where(n3 <= 68, n3 + 1900)
            else:
                year = None
            if year is not None:
                dec = _decide_order(n1, n2, day_first)
                if dec is None:
                    return None
                order, why = dec
                day, month = (n1, n2) if order == "DMY" else (n2, n1)
                note = ("TT-MM-JJJJ" if order == "DMY" else "MM-TT-JJJJ") + f" — {why}"
            else:
                year = None
        if year is not None:
            hh = pd.to_numeric(mm[4]).fillna(0)
            mi = pd.to_numeric(mm[5]).fillna(0)
            ss = pd.to_numeric(mm[6]).fillna(0)
            frame = pd.DataFrame({"year": year, "month": month, "day": day, "hour": hh, "minute": mi,
                                  "second": ss}).astype("int64")
            parsed = pd.Series(pd.NaT, index=t.index, dtype="datetime64[ns]")
            parsed.loc[mm.index] = pd.to_datetime(frame, errors="coerce")
            if accept(parsed):
                return parsed, note
    for fmt in _DATE_FORMATS + _MONTH_NAME_FORMATS:
        parsed = pd.to_datetime(t, format=fmt, errors="coerce")
        if accept(parsed):
            return parsed, (fmt.replace("%Y", "JJJJ").replace("%y", "JJ").replace("%d", "TT").replace("%m", "MM")
                          .replace("%B", "Monat").replace("%b", "Mon") + " — eindeutig")
    if name_hint:  # JJJJMMTT als Text, z. B. 20240323
        parsed = pd.to_datetime(t.where(t.str.fullmatch(r"\d{8}")), format="%Y%m%d", errors="coerce")
        if accept(parsed):
            return parsed, "JJJJMMTT — eindeutig"
    try:  # ISO 8601 mit Zeitzone / Bruchteilen (2024-03-23T10:00:00Z)
        parsed = pd.to_datetime(t, format="ISO8601", errors="coerce", utc=True).dt.tz_localize(None)
        if accept(parsed):
            return parsed, "ISO 8601 — eindeutig"
    except Exception:
        pass
    return None


_DATE_NAME = re.compile(r"(date|datum|tag|monat|month|day|zeit|time|periode|period)")


def infer_types(df: pd.DataFrame, day_first: bool | None = None) -> pd.DataFrame:
    """Erkennt Zahlen und Datumswerte in Textspalten (CSV bzw. Excel-Text).
    day_first: None = automatisch, True = Tag zuerst, False = Monat zuerst (nur bei mehrdeutigen Daten).
    Erkannte Datumsformate stehen in out.attrs["date_info"] = {Spalte: Hinweis}."""
    out = df.copy()
    date_info: dict = {}
    for col in out.columns:
        s = out[col]
        if pd.api.types.is_datetime64_any_dtype(s) or pd.api.types.is_bool_dtype(s):
            continue
        if pd.api.types.is_numeric_dtype(s):
            continue
        if s.map(lambda v: isinstance(v, (pd.Timestamp,)) or hasattr(v, "isoformat")).where(s.notna(), True).all():
            out[col] = pd.to_datetime(s, errors="coerce")  # Excel liefert echte Datumsobjekte
            continue
        if s.map(lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)).where(s.notna(), True).all():
            out[col] = pd.to_numeric(s, errors="coerce")
            continue
        s = s.astype("string").str.strip().replace("", pd.NA)
        hint = bool(_DATE_NAME.search(str(col)))
        found = _to_date(s, hint, day_first)
        num = None if (hint and found is not None) else _to_number(s)
        if num is not None:
            out[col] = num
            continue
        if found is not None:
            out[col], date_info[col] = found
        else:
            out[col] = s.astype("object").where(s.notna(), None)
    out.attrs["date_info"] = date_info
    return out


# --------------------------------------------------- Beschreibung (Docs) ----
def _typed_table(df: pd.DataFrame) -> tuple[duckdb.DuckDBPyConnection, str]:
    """Legt die typisierte Tabelle in einer In-Memory-DuckDB an (Datumsspalten ohne
    Uhrzeit werden zu DATE) und gibt (Verbindung, SELECT-Ausdruck fuer die Zieltabelle) zurueck."""
    m = duckdb.connect()
    m.register("src", df)
    exprs = []
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            nn = s.dropna()
            midnight = bool((nn == nn.dt.normalize()).all()) if len(nn) else True
            exprs.append(f'CAST("{col}" AS DATE) AS "{col}"' if midnight else f'"{col}"')
        else:
            exprs.append(f'"{col}"')
    select = ", ".join(exprs)
    m.execute(f"CREATE TABLE t AS SELECT {select} FROM src")
    return m, select


def _short(v, n: int = 30) -> str:
    s = "NULL" if v is None or (isinstance(v, float) and v != v) else str(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def build_docs(name: str, filename: str, df: pd.DataFrame) -> tuple[list[tuple[str, str]], str]:
    """Erzeugt die Schema-Dokumentation (source, content) und liefert den SELECT-Ausdruck."""
    m, select = _typed_table(df)
    try:
        n_rows = m.execute("SELECT count(*) FROM t").fetchone()[0]
        cols = m.execute("DESCRIBE t").fetchall()  # (name, type, ...)
        first = m.execute("SELECT * FROM t LIMIT 1").fetchone()
        descs: list[str] = []
        value_lists: list[str] = []
        for (col, typ, *_), ex in zip(cols, first or [None] * len(cols)):
            up = str(typ).upper()
            if up.startswith(("INT", "BIGINT", "SMALLINT", "TINYINT", "HUGEINT", "UBIGINT", "DOUBLE",
                              "FLOAT", "DECIMAL", "REAL")):
                lo, hi, n_null, n_dist = m.execute(
                    f'SELECT min("{col}"), max("{col}"), count(*) - count("{col}"), count(DISTINCT "{col}") FROM t').fetchone()
                info = f"Typ {typ}, Wertebereich {_short(lo)} bis {_short(hi)}"
                if (lo is not None and hi is not None and 0 <= lo and hi <= 1 and hi > 0 and n_dist > 2
                        and not up.startswith(("INT", "BIGINT", "SMALLINT", "TINYINT", "HUGEINT", "UBIGINT"))):
                    info += (", Anteil als Bruchteil zwischen 0 und 1, kein Prozentwert "
                             "(50 Prozent entspricht 0.5)")
                if n_null:
                    info += (f", {n_null} fehlende Werte (NULL); bei Summen, Addition oder Quoten "
                             f"COALESCE(\"{col}\", 0) verwenden")
            elif up.startswith(("DATE", "TIMESTAMP")):
                lo, hi = m.execute(f'SELECT min("{col}"), max("{col}") FROM t').fetchone()
                info = f"Typ {typ}, von {_short(lo)} bis {_short(hi)}"
            else:
                nd = m.execute(f'SELECT count(DISTINCT "{col}") FROM t').fetchone()[0]
                info = f"Typ {typ}, {nd} verschiedene Werte"
                if 0 < nd <= MAX_DISTINCT_LISTED:
                    vals = [r[0] for r in m.execute(
                        f'SELECT DISTINCT "{col}" FROM t WHERE "{col}" IS NOT NULL ORDER BY 1').fetchall()]
                    value_lists.append(
                        f"Spalte {col} ({typ}) enthaelt genau diese Werte: "
                        + ", ".join(f"'{_short(v, 40)}'" for v in vals) + ". Schreibweise exakt beachten.")
            descs.append(f"{col} ({info}; Beispiel: {_short(ex)})")
    finally:
        m.close()

    docs: list[tuple[str, str]] = []
    chunks = [descs[i:i + COLUMNS_PER_DOC] for i in range(0, len(descs), COLUMNS_PER_DOC)]
    for i, chunk in enumerate(chunks):
        title = "(Uebersicht)" if i == 0 else f"(Spalten {i * COLUMNS_PER_DOC + 1}-{i * COLUMNS_PER_DOC + len(chunk)})"
        head = (f"Die Tabelle '{name}' wurde vom Nutzer aus der Datei '{filename}' importiert und enthaelt "
                f"{n_rows} Zeilen und {len(descs)} Spalten. Eine Zeile entspricht einem Datensatz der "
                f"Quelldatei. Tabellen- und Spaltennamen exakt so verwenden. " if i == 0 else
                f"Tabelle '{name}', weitere Spalten: ")
        docs.append((f"{IMPORT_PREFIX}{name} {title}", head + "Spalten: " + "; ".join(chunk) + "."))
    if value_lists:
        docs.append((f"{IMPORT_PREFIX}{name} (Werte)",
                     f"Textwerte der Tabelle '{name}': " + " ".join(value_lists)))
    return docs, select


# -------------------------------------------------------------- Registry ----
def ensure_registry(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {REGISTRY} (
            name VARCHAR PRIMARY KEY, source_file VARCHAR, row_count BIGINT,
            col_count INTEGER, imported_at TIMESTAMP
        )""")


def list_tables(con: duckdb.DuckDBPyConnection) -> list[dict]:
    try:
        rows = con.execute(
            f"SELECT name, source_file, row_count, col_count, imported_at FROM {REGISTRY} ORDER BY imported_at"
        ).fetchall()
    except Exception:
        return []
    return [dict(name=r[0], source_file=r[1], rows=r[2], cols=r[3], imported_at=r[4]) for r in rows]


def table_names() -> list[str]:
    """Namen aller importierten Tabellen ([] wenn keine oder DB nicht lesbar)."""
    try:
        con = get_connection(read_only=True)
    except Exception:
        return []
    try:
        return [t["name"] for t in list_tables(con)]
    finally:
        con.close()


def docs_for(con: duckdb.DuckDBPyConnection, name: str) -> list[dict]:
    rows = con.execute(
        "SELECT source, content FROM doc_chunks WHERE starts_with(source, ?) ORDER BY id",
        [f"{IMPORT_PREFIX}{name} ("],
    ).fetchall()
    return [{"source": r[0], "content": r[1], "distance": None} for r in rows]


def table_from_source(source: str) -> str | None:
    m = re.match(re.escape(IMPORT_PREFIX) + r"(\S+) \(", source)
    return m.group(1) if m else None


def match_question(question: str, names: list[str]) -> str | None:
    """Erkennt, ob die Frage eine importierte Tabelle ausdruecklich nennt
    ('... in der Tabelle verkaeufe' oder der Tabellenname als Wort)."""
    if not names:
        return None
    q = question.translate(_UMLAUTS).lower()
    words = set(re.findall(r"[a-z0-9_]+", q))
    for name in sorted(names, key=len, reverse=True):
        if name in words:
            return name
    return None


# ----------------------------------------------------------------- Import ---
def import_dataframe(df: pd.DataFrame, name: str, filename: str, overwrite: bool = False,
                     embed_fn=None, on_status=None, day_first: bool | None = None) -> dict:
    """Importiert df als Tabelle `name`. Reihenfolge: erst Beschreibung erzeugen und
    einbetten (braucht Ollama), erst danach in die Datenbank schreiben — so bleibt bei
    einem Fehler keine halb importierte Tabelle zurueck."""
    import llm
    embed_fn = embed_fn or llm.embed

    ident = sanitize_identifier(name, fallback="tabelle")
    if ident in RESERVED_NAMES or ident in RISKY_NAMES:
        raise ValueError(f"Der Tabellenname '{ident}' ist reserviert — bitte einen anderen Namen waehlen.")
    if len(df) == 0:
        raise ValueError("Die Datei enthaelt keine Zeilen.")
    if len(df) > MAX_ROWS:
        raise ValueError(f"Zu viele Zeilen ({len(df)}); erlaubt sind maximal {MAX_ROWS}.")
    if df.shape[1] > MAX_COLUMNS:
        raise ValueError(f"Zu viele Spalten ({df.shape[1]}); erlaubt sind maximal {MAX_COLUMNS}.")

    typed = infer_types(clean_columns(df), day_first=day_first)
    docs, select = build_docs(ident, filename, typed)

    vectors = []
    for i, (source, content) in enumerate(docs):
        if on_status:
            on_status(f"Beschreibe und indiziere ({i + 1}/{len(docs)}): {source}")
        vec = embed_fn(content)
        if len(vec) != EMBED_DIM:
            raise ValueError(f"Embedding-Dimension {len(vec)} != erwartet {EMBED_DIM}.")
        vectors.append(vec)

    con = get_connection()
    try:
        init_schema(con)
        ensure_registry(con)
        existing = {t["name"] for t in list_tables(con)}
        if ident in existing and not overwrite:
            raise ValueError(f"Die Tabelle '{ident}' existiert bereits (zum Ersetzen 'ueberschreiben' waehlen).")
        con.execute("BEGIN")
        try:
            if ident in existing:
                con.execute(f'DROP TABLE IF EXISTS "{ident}"')
                con.execute("DELETE FROM doc_chunks WHERE starts_with(source, ?)", [f"{IMPORT_PREFIX}{ident} ("])
                con.execute(f"DELETE FROM {REGISTRY} WHERE name = ?", [ident])
            con.register("df_view", typed)
            con.execute(f'CREATE TABLE "{ident}" AS SELECT {select} FROM df_view')
            con.unregister("df_view")
            next_id = con.execute("SELECT COALESCE(MAX(id), -1) + 1 FROM doc_chunks").fetchone()[0]
            for j, ((source, content), vec) in enumerate(zip(docs, vectors)):
                con.execute("INSERT INTO doc_chunks VALUES (?, 'schema_doc', ?, ?, ?::FLOAT[%d])" % EMBED_DIM,
                            [next_id + j, source, content, vec])
            con.execute(f"INSERT INTO {REGISTRY} VALUES (?, ?, ?, ?, now()::TIMESTAMP)",
                        [ident, filename, len(typed), typed.shape[1]])
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    finally:
        con.close()
    return {"name": ident, "rows": len(typed), "cols": typed.shape[1], "docs": len(docs),
            "date_info": typed.attrs.get("date_info", {})}


def drop_table(name: str) -> None:
    """Entfernt eine IMPORTIERTE Tabelle samt Beschreibung (nur Eintraege aus user_tables)."""
    con = get_connection()
    try:
        ensure_registry(con)
        if name not in {t["name"] for t in list_tables(con)}:
            raise ValueError(f"'{name}' ist keine importierte Tabelle.")
        con.execute(f'DROP TABLE IF EXISTS "{name}"')
        con.execute("DELETE FROM doc_chunks WHERE starts_with(source, ?)", [f"{IMPORT_PREFIX}{name} ("])
        con.execute(f"DELETE FROM {REGISTRY} WHERE name = ?", [name])
    finally:
        con.close()
