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
