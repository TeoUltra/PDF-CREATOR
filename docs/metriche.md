# Metriche di qualità

Misurate su ogni fase con il documento campione e il suo gold set (`goldset/`).

| Metrica | Definizione | Step | Obiettivo MVP |
|---|---|---|---|
| Discrepanze di estrazione | Pagine con differenza tra parser nativo e OCR oltre la tolleranza (parole ±3%, tabelle e immagini esatte) | 2 | Tutte segnalate (0 non segnalate) |
| Blocchi persi senza flag | Tabelle, immagini e avvertenze del gold set assenti dall'estrazione **e** senza flag | 1-2 | 0 |
| Recall frasi campione | Frasi campione del gold set ritrovate nell'estrazione | 1 | 100% |
| Recall avvertenze | WARNING/CAUTION/NOTE del gold set rilevate con il tipo corretto | 1 | 100% |
| Recall mappa concetti | Concetti del gold set presenti nella mappa riconciliata (nome o sinonimo) | 3 | ≥ 95%; 100% sui concetti critici |
| Copertura | Concetti della mappa trattati nella guida | 5 | ≥ 98% |
| Valori vietati trapelati | Voci di `valori_vietati` presenti nella guida | 4 | 0 |
| Disaccordo fact-check | Affermazioni su cui i due verificatori non concordano / affermazioni verificate | 6 | Solo misurata (tasso troppo basso = verificatori poco indipendenti) |
| Passaggi sopra soglia | Passaggi con similarità semantica ≥ 0,80 oppure con 8-gram condivisi > 0 | 7 | 0 all'export |
| Similarità di struttura | Kendall tau tra l'ordine dei concetti nel sorgente e nella guida | 7 | ≤ 0,5 |
| Immagini del sorgente nell'output | Corrispondenze pHash | 7 | 0 |
| Errori del revisore | Correzioni del revisore umano ogni 10 pagine, per tipo | 9 | Misurata; obiettivo da fissare dopo il primo campione |
| Costo per documento | Consuntivo in $ delle API | tutti | ≤ $25 per 300 pagine |

## Risultati MVP-1 (Step 1-2)

Campione: FAA-H-8083-31B *Airframe*, pagine 41-340 (300 pagine, 24 MB, nativo digitale, inglese).
Gold set: 12 pagine annotate a mano, 58 elementi (`goldset/campione-faa-airframe.json`, bozza da far verificare all'utente).
Macchina: 4 core.

| Metrica | Risultato |
|---|---|
| Tempo Step 1 (300 pagine, doppio canale) | 217 s |
| Pagine estratte / pagine del documento | 300 / 300, entrambi i motori PDF concordano |
| Parole nativo / OCR | 155.054 / 154.284 (differenza 0,5%) |
| **Elementi del gold set mancanti senza flag** | **0 su 58** |
| Elementi estratti correttamente | 53 su 58 (91,4%); i 5 restanti sono tutti segnalati |
| Recall frasi campione | 21 su 23 estratte; 2 segnalate (modulo FAA 337, presente solo come immagine) |
| Recall tabelle (nativo) | 7 su 9; 2 segnalate (pagina 156: tabelle senza bordi, viste solo dall'OCR) |
| Recall avvertenze | 2 su 2 (NOTE in tabella, CAUTION dentro una figura) |
| Recall didascalie | 23 su 23 |
| Flag totali | 40 su 33 pagine (29 errori, 11 avvisi) |
| Precisione flag "tabella vista solo dall'OCR" | 15 su 18 sono tabelle vere (controllo visivo) |

Evoluzione dei falsi allarmi durante la taratura: 263 → 87 → 40 flag su 300 pagine.

### Limiti noti
- Il canale nativo (pdfplumber) non riconosce come tabelle quelle senza bordi o con righe colorate: il testo
  viene estratto ma la struttura a tabella si perde. Sono tutte segnalate (TABELLA_SOLO_OCR).
  Da migliorare prima dello Step 4, che deve sapere cosa è una tabella.
- Il campione FAA contiene pochissime avvertenze WARNING/CAUTION (2 su 300 pagine): il riconoscimento è
  coperto dai test sintetici, ma va misurato anche sul tuo manuale.
- Il gold set è stato annotato da Claude leggendo le immagini delle pagine: va verificato da una persona.
