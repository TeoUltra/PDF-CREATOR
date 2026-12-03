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
| D14 | Interfaccia generata dal server (Jinja2), niente framework frontend per ora | Uso personale, meno componenti; da rivalutare per la vista affiancata dello Step 9 |
| D15 | Coda dei lavori nel database (`SELECT … FOR UPDATE SKIP LOCKED`) invece di Procrastinate/Celery | Nessun servizio in più; lavori interrotti recuperati al riavvio del worker |
| D16 | Testo nativo da PDFium; pdfplumber usato per tabelle e come secondo motore di controllo | Misurato sul campione: pdfplumber unisce le righe di colonne diverse e in un caso ha perso un paragrafo intero |
| D17 | Tesseract con un thread per processo (`OMP_THREAD_LIMIT=1`), parallelismo sui processi | Con i thread condivisi: 6 minuti per pagina; così: meno di 1 secondo |
| D18 | Le griglie trovate nell'immagine vengono rilette dall'OCR una per una, dopo aver cancellato le linee | Tesseract ignora il testo dentro le tabelle: senza questa rilettura il contenuto delle tabelle avrebbe avuto un solo canale |
| D19 | Tabelle confrontate per area (sovrapposizione), non per numero; foto e grafici esclusi | Contare le tabelle generava 148 falsi allarmi su 300 pagine; ora 18, di cui 15 tabelle vere non riconosciute dal canale nativo |
| D20 | Didascalie segnalate solo se il numero di figura manca del tutto dall'altro canale | I due canali spezzano le righe in modo diverso; il criterio precedente dava 77 falsi allarmi |
| D21 | Campione di sviluppo: FAA-H-8083-31B, pagine 41-340 (pubblico dominio), riscaricabile con uno script | Nessun documento protetto nel repository, che è pubblico |
| D22 | MVP-2 in Modalità A invece che B; la B riprende dopo | Il materiale è dell'utente, che vuole una revisione fedele con parole diverse. Sostituisce D8 |
| D23 | Modalità A: dichiarazione di titolarità e file di licenza obbligatori per avviare lo Step 1, registrati nel log | Requisito: "dichiarazione licenza + upload licenza" |
| D24 | Step 3 in Modalità A = trascrizione della pagina in blocchi (dall'immagine, con il testo estratto come aiuto) più i concetti di ogni blocco | La trascrizione è il riferimento per la riscrittura e per i controlli; i concetti sono la lista di controllo per gli Step 5 e 6 |
| D25 | Trascrizione verificata in modo deterministico contro lo Step 1: un numero assente dal testo estratto è un errore; la copertura bassa è un avviso o un errore | Il modello non può inventare un valore senza che venga segnalato |
| D26 | Riscrittura solo dei blocchi di prosa; titoli, tabelle e didascalie restano identici | Struttura e valori del corso invariati, come richiesto ("concetti e cose importanti uguali") |
| D27 | Valori protetti (numeri, codici, sigle, nomi di spie e comandi) controllati carattere per carattere; in caso di problemi una seconda prova con l'elenco degli errori, poi flag bloccante | Fedeltà verificata dal codice, non affidata al modello |
| D28 | Claude Opus 5.5 con effort medio per entrambi gli step; output JSON con schema; ripiego automatico su un altro modello in caso di rifiuto per falso positivo | Qualità alta a costo contenuto; il JSON con schema elimina errori di formato; il modello che ha risposto è registrato |
| D29 | Il secondo modello di un altro fornitore (Step 3B) si aggiunge all'MVP-3 insieme al fact-check doppio | Stessa integrazione per i due step; nell'MVP-2 il controllo indipendente è il confronto deterministico con l'estrazione |
