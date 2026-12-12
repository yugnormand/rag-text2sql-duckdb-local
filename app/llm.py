"""
Duenner Client fuer die Ollama HTTP-API (lokales LLM).

Verwendet nur die Standard-Endpunkte der Ollama-API:
  GET  /api/tags        -> welche Modelle sind bereits lokal vorhanden
  POST /api/pull         -> ein Modell herunterladen (streaming NDJSON)
  POST /api/embeddings   -> Embedding-Vektor fuer einen Text
  POST /api/chat          -> Chat-Vervollstaendigung

Konfiguration ueber Umgebungsvariablen (siehe docker-compose.yml):
  OLLAMA_HOST        (Standard: http://localhost:11434)
  OLLAMA_MODEL        (Standard: llama3.2)  Modell fuer die Antwortformulierung
  OLLAMA_SQL_MODEL    (Standard: wie OLLAMA_MODEL)  Modell fuer die SQL-Generierung
  OLLAMA_EMBED_MODEL  (Standard: nomic-embed-text)
  OLLAMA_WARMUP       (Standard: 1)  Modelle beim Appstart vorladen
"""

import json
import os
import time

import requests

OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
CHAT_MODEL = os.environ.get("OLLAMA_MODEL") or "llama3.2"
# Die SQL-Generierung kann ein anderes (kleineres/schnelleres oder auf Code
# spezialisiertes) Modell nutzen als die sprachliche Antwort. Leer = gleiches Modell.
SQL_MODEL = os.environ.get("OLLAMA_SQL_MODEL") or CHAT_MODEL
EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")

# Chat-Vervollstaendigungen auf der CPU (kein/kein nutzbares GPU-Offload)
# koennen bei einem 8B-Modell mehrere Minuten dauern, besonders beim ersten
# Aufruf (Modell wird dabei erstmals ins RAM geladen — "Cold Start"). 120s
# reichten in der Praxis nicht immer; per OLLAMA_TIMEOUT ueberschreibbar,
# falls es auf einer bestimmten Maschine noch laenger dauert.
REQUEST_TIMEOUT = int(os.environ.get("OLLAMA_TIMEOUT", "300"))

# Haelt Chat- und Embedding-Modell nach dem Aufruf im RAM (Ollama-Standard waere
# nur 5 Min.). Vermeidet das erneute Laden zwischen zwei Fragen — ein Hauptgrund
# fuer sehr lange erste Antworten.
KEEP_ALIVE = os.environ.get("OLLAMA_KEEP_ALIVE", "30m")


class OllamaError(RuntimeError):
    pass


def list_models() -> list[str]:
    r = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=10)
    r.raise_for_status()
    return [m["name"] for m in r.json().get("models", [])]


def _model_present(name: str, installed: list[str]) -> bool:
    # Ollama-Tags haben oft ein ":latest" Suffix — Vergleich ohne Tag-Zwang.
    return any(m == name or m.startswith(name + ":") or m == f"{name}:latest" for m in installed)


def pull_model(name: str, on_progress=None) -> None:
    with requests.post(f"{OLLAMA_HOST}/api/pull", json={"name": name}, stream=True, timeout=None) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if on_progress:
                on_progress(data)
            if data.get("error"):
                raise OllamaError(data["error"])


def ensure_models(on_status=None) -> None:
    """Stellt sicher, dass Chat- und Embedding-Modell lokal vorhanden sind.
    Wird beim Start der App einmalig aufgerufen (mit kurzer Wartezeit, falls
    der Ollama-Container noch hochfaehrt)."""
    last_err = None
    for _ in range(30):
        try:
            installed = list_models()
            break
        except Exception as e:  # Ollama-Container evtl. noch nicht bereit
            last_err = e
            time.sleep(2)
    else:
        raise OllamaError(f"Ollama unter {OLLAMA_HOST} nicht erreichbar: {last_err}")

    for model in dict.fromkeys((CHAT_MODEL, SQL_MODEL, EMBED_MODEL)):
        if not _model_present(model, installed):
            if on_status:
                on_status(f"Lade Modell '{model}' herunter (einmalig, kann einige Minuten dauern)...")
            pull_model(model)


def embed(text: str) -> list[float]:
    r = requests.post(
        f"{OLLAMA_HOST}/api/embeddings",
         json={"model": EMBED_MODEL, "prompt": text, "keep_alive": KEEP_ALIVE},
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    return r.json()["embedding"]


def chat(system: str, user: str, temperature: float = 0.1, max_tokens: int | None = None,
         model: str | None = None) -> str:
    """max_tokens begrenzt die Antwortlaenge (num_predict): auf CPU ist die
    Generierungszeit ungefaehr proportional zur Zahl erzeugter Tokens.
    model: optionaler Modellname (Standard: CHAT_MODEL, zur Laufzeit gelesen)."""
    options = {"temperature": temperature}
    if max_tokens:
        options["num_predict"] = max_tokens
    r = requests.post(
        f"{OLLAMA_HOST}/api/chat",
        json={
            "model": model or CHAT_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": options,
            "keep_alive": KEEP_ALIVE,
            "stream": False,
        },
        timeout=REQUEST_TIMEOUT,
    )
    r.raise_for_status()
    return r.json()["message"]["content"]


def warmup(on_status=None) -> dict:
    """Laedt Embedding- und Chat-Modell(e) vorab in den Arbeitsspeicher (Ollama
    "Cold Start" kostet sonst bei der ersten Frage oft mehr als eine Minute).
    Wirft nie eine Ausnahme: Rueckgabe {Modell: Sekunden | 'Fehler: ...'}."""
    result: dict = {}

    def timed(label, fn):
        t = time.perf_counter()
        try:
            fn()
            result[label] = round(time.perf_counter() - t, 1)
        except Exception as e:  # Ollama nicht erreichbar, Modell fehlt, ...
            result[label] = f"Fehler: {e}"
        if on_status:
            on_status(f"Warmup {label}: {result[label]}")

    timed(EMBED_MODEL, lambda: embed("Aufwaermen"))
    for model in dict.fromkeys((CHAT_MODEL, SQL_MODEL)):
        timed(model, lambda m=model: chat("Antworte mit einem Wort.", "Hallo", max_tokens=1, model=m))
    return result
