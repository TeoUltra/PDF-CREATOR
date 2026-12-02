# Decisioni di progetto

| # | Decisione | Motivo |
|---|---|---|
| D1 | Backend Python/FastAPI, PostgreSQL | Ecosistema PDF, OCR e NLP; un solo database per dati, coda e log |
| D2 | Pipeline come macchina a stati persistente (`pipeline.py`) | Impossibile saltare uno step; rieseguire uno step invalida quelli a valle |
| D3 | Accettazione manuale solo con nota di almeno 20 caratteri, registrata nel log | Requisito: "accettati manualmente con nota motivata" |
| D4 | Log con catena di hash + trigger DB che bloccano UPDATE, DELETE e TRUNCATE | Doppia protezione: il DB impedisce la modifica e la catena rende rilevabile una manomissione da superutente |
| D5 | Nel log solo identificativi e hash, mai il contenuto dei documenti | Compatibilità tra log immutabile e cancellazione GDPR |
| D6 | Cifratura applicativa AES-256-GCM con chiave per blob (envelope) | Funziona uguale su disco locale e su S3; lo storage non vede mai il contenuto in chiaro |
| D7 | Modalità del progetto bloccata anche a livello DB (trigger) | Requisito: "non modificabile dopo" |
| D8 | MVP: solo Modalità B, abilitata da configurazione (`AERODOC_ENABLED_MODES`) | Vincolo di progetto; la Modalità A si attiva in Fase 2 senza toccare lo schema |
| D9 | Librerie PDF con licenza permissiva (pypdfium2, pdfplumber); niente PyMuPDF o Ghostscript (AGPL) | Evitare vincoli di licenza in Fase 3 (vendita) |
| D10 | Secondo parere AI (Step 3B e 6B) da un fornitore diverso da quello principale | Errori meno correlati, quindi verifica più indipendente; scelta del fornitore all'MVP-2 |
| D11 | Hosting MVP sul PC dell'utente con Docker Compose, API esposta solo su 127.0.0.1 | Uso personale; passaggio a un server UE in Fase 2 |
| D12 | Sorgente EN → guida EN; interfaccia IT | Scelta dell'utente; gli n-gram funzionano bene nella stessa lingua |
| D13 | Utente indicato dall'header `X-Utente` (nessun login nell'MVP) | Uso personale; autenticazione e ruoli in Fase 2 |
