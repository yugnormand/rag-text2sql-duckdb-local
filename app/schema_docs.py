"""
Technische Schema-Dokumentation — der zweite Teil des RAG-Korpus.

Diese kurzen Textbausteine beschreiben die Tabelle `kpi` in natuerlicher
Sprache und werden vom KI-Assistenten per Vektorsuche abgerufen, um die
Text-zu-SQL-Generierung zu erden (welche Spalten gibt es, welche Werte
kommen darin vor, was bedeuten sie).
"""

SCHEMA_DOCS = [
    (
        "Schema — Tabelle kpi (Uebersicht)",
        "Die Tabelle 'kpi' enthaelt monatliche Unternehmenskennzahlen pro Region "
        "und Produktkategorie. Spalten: date (Monat, Typ DATE, erster Tag des "
        "Monats), region (Typ VARCHAR), category (Typ VARCHAR), orders (Anzahl "
        "Bestellungen, INTEGER), revenue (Umsatz in Euro, DOUBLE), costs (Kosten "
        "in Euro, DOUBLE), profit (Gewinn in Euro, DOUBLE, = revenue - costs). "
        "Eine Zeile entspricht einem Monat fuer eine Region-Kategorie-Kombination.",
    ),
    (
        "Schema — Werte der Spalte region",
        "Die Spalte 'region' der Tabelle kpi enthaelt genau vier moegliche Werte: "
        "'Nord', 'Sued', 'Ost', 'West'. Schreibweise beachten: 'Sued' ohne "
        "Umlaut (nicht 'Süd').",
    ),
    (
        "Schema — Werte der Spalte category",
        "Die Spalte 'category' der Tabelle kpi enthaelt genau vier moegliche "
        "Werte: 'Hardware', 'Software', 'Consulting', 'Zubehoer'. Schreibweise "
        "beachten: 'Zubehoer' ohne Umlaut (nicht 'Zubehör').",
    ),
    (
        "Schema — Zeitraum der Daten",
        "Die Tabelle kpi enthaelt monatliche Daten von Januar 2024 (2024-01-01) "
        "bis Dezember 2025 (2025-12-01), also 24 Monate.",
    ),
    (
        "Schema — Tabelle procurement (Uebersicht)",
        "Die Tabelle 'procurement' enthaelt einen realen, oeffentlichen "
        "Kaggle-Datensatz mit 777 Bestellungen (Purchase Orders), Zeitraum "
        "2022-01 bis 2024-01. Spalten: po_id (Bestellnummer, VARCHAR), "
        "supplier (Lieferant, VARCHAR), order_date (Bestelldatum, DATE), "
        "delivery_date (Lieferdatum, DATE, NULL bei nicht gelieferten "
        "Bestellungen), item_category (Warengruppe, VARCHAR), order_status "
        "(Bestellstatus, VARCHAR), quantity (Menge, INTEGER), unit_price "
        "(Listenpreis pro Einheit in USD, DOUBLE), negotiated_price "
        "(verhandelter Preis pro Einheit in USD, DOUBLE), defective_units "
        "(Anzahl defekter Einheiten, DOUBLE, kann NULL sein), compliance "
        "('Yes'/'No', ob die Bestellung Compliance-Vorgaben erfuellt), "
        "lead_time_days (Lieferzeit in Tagen, DOUBLE, = delivery_date minus "
        "order_date), cost_saving_pct (Einsparung durch Preisverhandlung in "
        "Prozent, DOUBLE, = (unit_price - negotiated_price) / unit_price * "
        "100). Eine Zeile entspricht einer Bestellung.",
    ),
    (
        "Schema — Werte der Spalten in procurement",
        "Spalte supplier (5 Werte): 'Alpha_Inc', 'Beta_Supplies', 'Gamma_Co', "
        "'Delta_Logistics', 'Epsilon_Group'. Spalte item_category (5 Werte): "
        "'Office Supplies', 'MRO', 'Packaging', 'Raw Materials', "
        "'Electronics'. Spalte order_status (4 Werte): 'Delivered', "
        "'Pending', 'Partially Delivered', 'Cancelled'. Spalte compliance: "
        "'Yes' oder 'No'.",
    ),
    (
        "Hinweis — procurement ist ein realer Datensatz ohne bekannte Ursachen",
        "Im Gegensatz zur Tabelle kpi ist procurement ein echter, oeffentlicher "
        "Kaggle-Datensatz OHNE dokumentierten externen Kontext (keine Ereignisse, "
        "keine Notizen) und ohne bekannte Ground Truth. Antworten zu procurement-"
        "Fragen stuetzen sich ausschliesslich auf die Zahlen aus der Datenbank. "
        "Veraenderungen duerfen aus den Daten selbst erklaert werden (Mengen- und "
        "Preiseffekt, Beitrag einzelner Lieferanten oder Warengruppen, Korrelationen "
        "zwischen Spalten), aber nur als Hypothese und mit Hinweis, dass eine "
        "Korrelation keine Kausalitaet beweist. Die Geschaeftsnotizen (business_notes) "
        "beziehen sich ausschliesslich auf die Szenarien der Tabelle kpi und duerfen "
        "NICHT als Ursache fuer procurement-Beobachtungen genannt werden.",
    ),
    (
        "Hinweis — Umsatz/Volumen in procurement",
        "Die Tabelle procurement hat KEINE Umsatzspalte, da es Einkaufsdaten sind. "
        "Fragen nach Umsatz, Gesamtumsatz, Volumen oder Ausgaben zu procurement werden "
        "als Beschaffungsvolumen beantwortet: SUM(quantity * negotiated_price) in USD "
        "(zum Listenpreis alternativ SUM(quantity * unit_price)). Zeitfilter ueber "
        "order_date, z. B. EXTRACT(YEAR FROM order_date) = 2022. Die Daten decken "
        "2022-01 bis 2024-01 ab (kpi dagegen 2024-2025).",
    ),
]
