# RAG + Text-to-SQL on DuckDB · 100 % local

> **English summary** · [Version française ci-dessous](#pourquoi-ce-prototype)

A fully local pipeline that turns natural-language questions into validated SQL on DuckDB. No cloud calls: all models run through Ollama.

- **Constrained SQL:** a single `SELECT` statement, no DDL/DML, known tables only, run on a read-only connection.
- **Traceable answers:** the interface shows the generated SQL and the RAG sources used, with their similarity distance.
- **Built for evaluation:** a synthetic KPI dataset with injected ground truth and a catalogue of 57 test questions, many with SQL-computed reference values, plus 7 robustness and security tests. Results are not published yet.
- **No external vector database:** embeddings are stored and searched directly in DuckDB.

**Quick start**

```bash
docker compose up --build
```

Then open http://localhost:8501. The first launch downloads about 2.3 GB of models.

The interface is currently labelled in German, and the detailed documentation is in French.

**License:** MIT

---

> Un pipeline conversationnel pour l'exploration de données d'entreprise : une question en langage naturel devient une requête SQL vérifiée, exécutée sur une base DuckDB, avec traçabilité RAG. Aucun appel cloud. Modèles locaux via Ollama.

[![License: MIT](https://img.shields.io/badge/License-MIT-black.svg)](LICENSE) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![DuckDB](https://img.shields.io/badge/DuckDB-native-yellow) ![Ollama](https://img.shields.io/badge/Ollama-local-black) ![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B)

Projet personnel de recherche appliquée AI Engineering — par [Yug Normand Ngangue Fosso](https://yugnormand.com).

---

## Pourquoi ce prototype

Beaucoup d'assistants « parle à tes données » dépendent d'une API payante, exposent des schémas internes à un tiers, et laissent le modèle écrire du SQL non contraint. Ce prototype explore l'autre chemin : **modèles de langue entièrement locaux** + **DuckDB comme source unique de vérité** + **sandbox SQL read-only** + **traçabilité RAG**.

Il répond à trois questions :

1. **Précision.** Un modèle local peut-il retrouver la vraie cause d'une variation d'indicateur quand on y injecte une vérité terrain connue ?
2. **Time-to-insight.** À quelle vitesse une question en langage naturel se transforme-t-elle en réponse chiffrée justifiée ?
3. **Fiabilité.** Combien de requêtes générées sont rejetées par la validation SQL, combien provoquent une hallucination, combien restent dans un format sûr ?

---

## Architecture

```
          ┌──────────────────────┐
          │  Streamlit UI        │
          │  (5 pages)           │
          └─────────┬────────────┘
                    │
     ┌──────────────┴──────────────┐
     │     Assistant orchestrator  │
     │  (RAG → SQL → execute)      │
     └──┬───────────────────────┬──┘
        │                       │
   ┌────▼──────┐          ┌─────▼──────┐
   │  Ollama   │          │   DuckDB   │
   │  llama3.2 │          │  kpi       │
   │  nomic-   │          │  procur… │
   │  embed    │          │  doc_chunks│
   └───────────┘          └────────────┘
```

**Pas de base vectorielle externe.** La table `doc_chunks` tient le corpus RAG (texte + vecteur), et la recherche sémantique utilise `array_cosine_distance` natif DuckDB — assez rapide sur un corpus d'une dizaine de documents et évite d'embarquer une extension supplémentaire (type `vss`) dans le conteneur. Si le corpus grossit, l'extension `vss` avec un index HNSW serait l'évolution naturelle.

**Deux sources de données.**
- `kpi` — jeu synthétique de 384 lignes (24 mois × 4 régions × 4 catégories) **avec vérité terrain injectée** : quatre scénarios causaux documentés (recul concurrentiel en région Sud, choc de coûts Hardware, saisonnalité de fin d'année, perturbation logistique temporaire en région Est). Permet d'évaluer objectivement si le pipeline retrouve la bonne cause.
- `procurement` — dataset Kaggle public *Procurement KPI Analysis Dataset*, 777 bons de commande, fournisseurs et catégories réels. Pas de vérité terrain : sert à la démo sur données réelles, pas à l'évaluation.

---

## Démarrage rapide (Docker)

```bash
docker compose up --build
```

Au premier lancement : Ollama télécharge `llama3.2` (~2 Go) et `nomic-embed-text` (~274 Mo), puis le service `app` génère les données, indexe le corpus RAG et démarre Streamlit sur **http://localhost:8501**.

Pour changer de modèle : copier `.env.example` en `.env` et modifier `OLLAMA_MODEL` (par exemple `llama3.2:1b` pour des tests plus rapides sur CPU).

Les données DuckDB persistent dans `./data/` (volume monté) : un redémarrage ne régénère rien d'inutile.

## Démarrage sans Docker

```bash
cd app
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# Ollama doit tourner localement (https://ollama.com)
export OLLAMA_HOST=http://localhost:11434

python3 generate_data.py                 # → ../data/kennzahlen.duckdb (table kpi)
python3 load_procurement_data.py         # → charge le dataset Kaggle (table procurement)
python3 seed_rag_corpus.py               # → télécharge les modèles, indexe le RAG

streamlit run app.py
```

## Les 5 pages

| Page | Rôle |
|---|---|
| **Systemübersicht** | Diagramme d'architecture, vérité terrain des scénarios, état des modèles |
| **BI-Dashboard** | Dashboard classique Streamlit + Plotly, filtres multiples |
| **Reale Daten** | Vue sur le dataset Kaggle `procurement` et tables importées |
| **KI-Assistent** | Question en langage naturel → SQL généré → résultat + narration + sources RAG |
| **Daten importieren** | Import CSV / Excel, détection de types (dates, nombres au format allemand, %, €) |

## Pipeline du KI-Assistent

1. **Recherche vectorielle** dans `doc_chunks` pour le doc de schéma le plus pertinent — guide la génération SQL, indique si la question vise `kpi` ou `procurement`.
2. **Questions `kpi` uniquement** : recherche supplémentaire de notices métier (justification causale). Pour `procurement`, aucune notice — ce sont des récits synthétiques propres aux scénarios de `kpi`, ils seraient trompeurs sur des données réelles.
3. **Génération SQL** par le LLM, contraint : une seule instruction `SELECT`, pas de mot-clé DDL/DML, référence obligatoire à `kpi` ou `procurement`.
4. **Exécution** sur une connexion DuckDB **read-only**.
5. **Réponse finale** formulée à partir du résultat et, le cas échéant, des notices métier récupérées.

L'UI affiche le SQL généré et les sources RAG utilisées (avec leur distance de similarité) pour la traçabilité.

---

## Évaluation

Le fichier [`EVALUATION_QUESTIONS.md`](EVALUATION_QUESTIONS.md) (en allemand) contient 57 questions sur `kpi`, `procurement` et trois jeux de données importés, dont une grande partie avec une valeur de référence calculée par SQL, ainsi que 7 tests de robustesse et de sécurité. Les résultats ne sont pas encore publiés. Trois critères :

- **Genauigkeit** — exactitude vs. vérité terrain
- **Time-to-Insight** — délai question → réponse
- **Zuverlässigkeit** — fiabilité, rejet des hallucinations

Benchmark de modèles disponible : `python3 benchmark_models.py --models llama3.2 llama3.2:1b mistral --runs 2 --pull`. Compare vitesse et justesse. Résultats dans `data/benchmark_results.csv` et `.md`.

---

## Choix techniques notables

- **Validation SQL stricte** : liste de mots-clés interdits, une seule instruction, obligation de référencer une table connue. Rejette `DROP TABLE`, les requêtes multi-instructions, les requêtes hors-sujet.
- **Routing kpi / procurement** : un seul doc RAG trouvé décide de la table cible — plus simple qu'un classifieur séparé, et vérifiable.
- **Pas d'extension vectorielle** : `array_cosine_distance` natif DuckDB. Tant que le corpus reste petit (< 100 chunks), c'est suffisant et il n'y a rien à installer.
- **Préchauffage des modèles** au démarrage (`OLLAMA_WARMUP=1`) pour éviter le cold-start sur la première question.
- **Modèle SQL séparable** du modèle de réponse (`OLLAMA_SQL_MODEL`) : on peut utiliser un petit modèle rapide pour générer le SQL et un plus gros pour la narration.

---

## Dépannage

- **`failed to connect to the docker API`** → Docker Desktop n'est pas lancé.
- **`Read timed out` sur la page KI-Assistent** → cold start du modèle sur CPU. Première solution : relancer la question. Seconde : passer à `OLLAMA_MODEL=llama3.2:1b`. Le timeout est à **300 s** par défaut (`OLLAMA_TIMEOUT` dans `.env`).

---

## Stack

Python 3.9+ · Streamlit · DuckDB · Ollama · llama3.2 · nomic-embed-text · Plotly · Docker Compose · pandas · openpyxl

## Licence

[MIT](LICENSE) — libre d'usage pour étude, démonstration ou dérivation personnelle.

## À propos

Projet personnel de recherche appliquée en AI Engineering par **Yug Normand Ngangue Fosso** — Full-Stack Developer, AI Engineer, auteur Flutter Pro.

- Portfolio : [yugnormand.com](https://yugnormand.com)
- GitHub : [@yugnormand](https://github.com/yugnormand)
