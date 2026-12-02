# AeroDoc

Webapp che, a partire da PDF tecnici, produce documenti di formazione aeronautica (EASA Part-66/147)
con controlli automatici di completezza, accuratezza, lingua e originalità, più una revisione umana obbligatoria.

**Stato: Fase 0 completata.** Infrastruttura pronta: database, log immutabile, archivio cifrato,
macchina a stati della pipeline, formato del gold set. Gli step 1-10 vengono implementati nelle fasi MVP-1 … MVP-7.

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

L'API si apre su <http://localhost:8000/docs>.

> **Conserva una copia della chiave master.** Senza la chiave i documenti salvati non sono più leggibili.

## Sviluppo e test

```bash
cd backend
uv sync
uv run pytest -q        # richiede un Postgres con il database aerodoc_test (vedi tests/conftest.py)
```

## Struttura

| Percorso | Contenuto |
|---|---|
| `backend/aerodoc/pipeline.py` | Definizione dei 10 step e regole di avanzamento |
| `backend/aerodoc/audit.py` | Log append-only con catena di hash e verifica |
| `backend/aerodoc/crypto.py`, `storage.py` | Cifratura AES-256-GCM a riposo, archivio blob |
| `backend/aerodoc/api.py` | API HTTP |
| `backend/alembic/` | Migrazioni del database, con i trigger che rendono il log e la modalità non modificabili |
| `goldset/` | Schema del gold set e un esempio |
| `docs/` | Decisioni di progetto, metriche, guida all'annotazione |
