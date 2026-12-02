# Come preparare il gold set

Il gold set è l'annotazione manuale di **circa 30 pagine rappresentative** del documento campione.
Serve a misurare in modo oggettivo ogni step: senza un riferimento umano non c'è modo di sapere
se l'estrazione ha perso qualcosa o se la mappa dei concetti è completa.

## Come scegliere le pagine
Scegli un tratto continuo (per esempio un capitolo intero) che contenga:
- almeno 3 tabelle, 5 figure (di cui alcune con etichette di testo), 3 WARNING/CAUTION;
- una pagina intenzionalmente bianca, se il documento ne ha;
- valori numerici, limiti e part number (servono a verificare che la guida non li riporti).

## Cosa annotare
Il formato è definito in `goldset/schema.json`; `goldset/esempio.json` è un modello.
- **pagine**: per ogni pagina, il numero di tabelle e immagini, le avvertenze (tipo + prime parole) e 2-3 frasi copiate esattamente.
- **concetti**: tutti i concetti tecnici del tratto, con pagine di riferimento; `critico: true` per quelli che una guida non può omettere.
- **valori_vietati**: ogni valore, limite, coppia di serraggio o P/N presente nel tratto.

## Verifica
```bash
cd backend && uv run python -m aerodoc.goldset ../goldset/campione.json
```

Posso preparare io una prima bozza a partire dal PDF, da far correggere a te: l'annotazione resta tua,
perché è il metro con cui misuriamo l'AI.
