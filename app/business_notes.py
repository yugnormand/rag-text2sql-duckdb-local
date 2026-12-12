"""
Synthetische Geschaeftsnotizen — der "narrative" Teil des RAG-Korpus.

Jede Notiz beschreibt in natuerlicher Sprache den geschaeftlichen Hintergrund
eines der drei in generate_data.py eingebauten kausalen Muster. Der
KI-Assistent soll bei einer Frage wie "Warum ist der Umsatz in Sued
gesunken?" diese Notizen per Vektorsuche finden und zur Begruendung
heranziehen — im Gegensatz zur reinen Zahlenanalyse eines klassischen
BI-Dashboards.

Jeder Eintrag ist ein (source, content) Tupel.
"""

BUSINESS_NOTES = [
    (
        "Interne Notiz — Vertrieb Region Sued (Maerz 2025)",
        "Seit Anfang Maerz 2025 verzeichnen wir in der Region Sued einen spuerbaren "
        "Rueckgang der Auftragseingaenge ueber alle Produktkategorien hinweg. "
        "Hintergrund ist der Markteintritt eines neuen Wettbewerbers, der seit "
        "Februar 2025 mit aggressiven Einstiegspreisen im Sueden aktiv ist. Erste "
        "Kundengespraeche bestaetigen einen Anbieterwechsel bei mehreren "
        "Bestandskunden. Die Bestellmengen liegen seither um schaetzungsweise ein "
        "Viertel unter dem bisherigen Trend. Andere Regionen (Nord, Ost, West) "
        "sind von diesem Effekt nicht betroffen.",
    ),
    (
        "Interne Notiz — Einkauf Hardware (Juni 2025)",
        "Aufgrund einer Stoerung in der Lieferkette fuer elektronische Bauteile "
        "(Engpaesse bei Halbleitern und gestiegene Frachtkosten) sind die "
        "Einkaufspreise fuer Hardware-Komponenten seit Juni 2025 spuerbar "
        "gestiegen. Die Stueckkosten in der Kategorie Hardware liegen seither rund "
        "30 Prozent ueber dem vorherigen Niveau, ueber alle Regionen hinweg. Der "
        "Umsatz ist davon kurzfristig nicht signifikant betroffen, da die "
        "Verkaufspreise unveraendert blieben — die Marge steht jedoch unter Druck. "
        "Andere Produktkategorien (Software, Consulting, Zubehoer) sind nicht "
        "betroffen.",
    ),
    (
        "Interne Notiz — Vertriebscontrolling (Jahresrueckblick)",
        "Wie bereits in den Vorjahren zeigt sich auch 2024 und 2025 ein deutlicher "
        "Anstieg der Bestellungen im November und Dezember, ueber alle Regionen "
        "und Kategorien hinweg. Dieses saisonale Muster ist auf das "
        "Jahresendgeschaeft zurueckzufuehren (u. a. Budgetausschoepfung bei "
        "Geschaeftskunden, verstaerkte private Einkaeufe im Zubehoerbereich zum "
        "Jahresende) und wiederholt sich zuverlaessig jedes Jahr. Es handelt sich "
        "nicht um ein Sonderereignis und sollte nicht mit einer strukturellen "
        "Veraenderung verwechselt werden.",
    ),
    (
        "Interne Notiz — Logistik Region Ost (August 2025)",
        "Im August 2025 kam es im Verteilzentrum der Region Ost zu einer mehrwoechigen "
        "Stoerung: Der Transportdienstleister streikte und gleichzeitig fiel das "
        "Lagerverwaltungssystem aus. Bestellungen konnten nur eingeschraenkt angenommen "
        "und ausgeliefert werden, die Auftragseingaenge in der Region Ost lagen im August "
        "ueber alle Produktkategorien hinweg um rund 40 Prozent unter dem ueblichen "
        "Niveau. Seit September 2025 laeuft der Betrieb wieder normal und die "
        "Bestellmengen haben sich vollstaendig erholt. Es handelt sich um ein "
        "voruebergehendes Einzelereignis, nicht um eine dauerhafte Veraenderung. Alle "
        "anderen Regionen waren nicht betroffen.",
    ),
]
