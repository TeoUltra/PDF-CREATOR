# AeroDoc

Webapp che, a partire da PDF tecnici, produce documenti di formazione aeronautica (EASA Part-66/147)
con controlli automatici di completezza, accuratezza, lingua e originalità, più una revisione umana obbligatoria.

**Stato: MVP-1 completato.** Funzionano lo Step 1 (estrazione a doppio canale, nativo e OCR) e
lo Step 2 (verifica di completezza con flag per pagina), con interfaccia web in italiano, esecuzione
in background e confronto con un gold set. Gli step 3-10 arrivano nelle fasi MVP-2 … MVP-7.
Risultati misurati in [`docs/metriche.md`](docs/metriche.md).

## Avvio sul proprio PC

Serve [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env
```

Genera la chiave master e incollala in `.env` alla voce `AERODOC_MASTER_KEY`:

```bash
docker run --rm python:3.12-slim python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

Poi avvia:

```bash
docker compose up -d --build
```

Apri <http://localhost:8000> nel browser. Il servizio `worker` esegue gli step in background
(300 pagine: circa 4 minuti su 4 core).

> **Conserva una copia della chiave master.** Senza la chiave i documenti salvati non sono più leggibili.

## Sviluppo e test

```bash
cd backend
uv sync
uv run pytest -q        # richiede Postgres (database aerodoc_test) e Tesseract installati
```

Campione di sviluppo (manuale FAA, pubblico dominio) e misura contro il gold set:

```bash
uv run python ../scripts/scarica_campione_faa.py ../samples
uv run python -m aerodoc.evaluate ../goldset/campione-faa-airframe.json step1.json step2.json
```

I report `step1.json` e `step2.json` si scaricano dalla pagina di ciascuno step.
La cartella `samples/` è esclusa da git: **non caricare mai su GitHub documenti protetti da diritti.**

## Struttura

| Percorso | Contenuto |
|---|---|
| `backend/aerodoc/pipeline.py` | Definizione dei 10 step e regole di avanzamento |
| `backend/aerodoc/extraction.py` | Step 1: canale nativo (PDFium + pdfplumber) e canale OCR (Tesseract + OpenCV) |
| `backend/aerodoc/completeness.py` | Step 2: confronto dei canali e flag per pagina |
| `backend/aerodoc/worker.py`, `steps.py` | Coda dei lavori nel database ed esecuzione degli step |
| `backend/aerodoc/web.py`, `templates/` | Interfaccia web |
| `backend/aerodoc/evaluate.py` | Misura contro il gold set |
| `backend/aerodoc/audit.py` | Log append-only con catena di hash e verifica |
| `backend/aerodoc/crypto.py`, `storage.py` | Cifratura AES-256-GCM a riposo, archivio blob |
| `backend/aerodoc/api.py` | API HTTP |
| `backend/alembic/` | Migrazioni del database, con i trigger che rendono il log e la modalità non modificabili |
| `goldset/` | Schema del gold set e un esempio |
| `docs/` | Decisioni di progetto, metriche, guida all'annotazione |
