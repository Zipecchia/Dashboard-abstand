# Abstand · cabina (dicembre 2026)

Tutto quello che serve sta in questa cartella. La cartella vecchia (`Prova_22nov/muting_gsr_volto`) non è stata toccata: qui ci sono delle copie, modificate per la cabina.

## Far partire tutto

**Doppio clic su `AVVIA.command`.** Il programma:

1. accende `muting.py` (Arduino, sessione, salvataggio dei dati in `data/` e su Supabase);
2. accende il server delle emozioni del compagno. Lo cerca da solo in `Prova_22nov/cowen`, non lo modifica e non serve copiarlo;
3. accende la webcam (`face_ws.py`), che dice alla cabina se c'è un volto, dov'è e che espressione ha;
4. apre la cabina in Chrome a schermo intero, con l'audio già sbloccato.

Nella finestra del Terminale compare una spunta verde per ogni parte accesa e una croce rossa, con la spiegazione, per quella che non parte.
**Per chiudere:** Cmd+Q su Chrome, poi chiudi la finestra del Terminale.

Da lì in poi non si tocca niente: quando una persona si siede davanti alla camera, lo schermo si accende da solo.
Non ci sono comandi a schermo: ogni persona riceve un numero progressivo, si usa solo la tastiera.

## Provare senza sensori

- **`PROVA simulazione.command`**: giro completo con i video veri. Niente Arduino né webcam: i dati sono di una persona finta, con un profilo a caso.
- **`PROVA veloce.command`**: come sopra, ma ogni video dura 10 secondi (il giro completo dura circa 3 minuti).

Nella cabina, in simulazione:

| Tasto | Cosa fa |
|---|---|
| **F** | volto: assente → presente ma non centrato → centrato |
| **H** | mani sui sensori: sì / no (togliendole durante un video compare l'errore e il test va in pausa) |
| **Spazio** | salta allo step o al video successivo |

## Tasti dell'operatore (sempre)

**Spazio** salta · **P** pausa · **R** reset · **D** pannello di controllo (cosa vede la cabina) · **M** mostra il mouse.


## Se qualcosa non va

| Problema | Cosa fare |
|---|---|
| Croce rossa su "Arduino" | collega il cavo USB e rilancia; chiudi Arduino IDE (Plotter/Monitor seriale) |
| Croce rossa su "server delle emozioni" | scrivi il percorso della sua cartella in un file `percorso_server.txt` qui accanto e rilancia |
| Croce rossa su "webcam" | Impostazioni di Sistema → Privacy → Fotocamera → abilita Terminale |
| Lo schermo non si accende | premi **D**: se il volto non risulta trovato, controlla la camera; intanto **Spazio** fa partire a mano |
| Il test si ferma subito con "Sensor contact lost" | dita ben appoggiate sulle strisce; con **D** vedi `contact` |
| "Facial alignment lost" troppo facile o troppo difficile | in `cabina.html`, blocco `CONFIG`: `centerTol` (più alto = più tollerante) |
| macOS dice che il file non si può aprire | tasto destro sul file → Apri → Apri |

I log di ogni parte sono in `data/log/`.

## Cosa è cambiato rispetto alla cartella vecchia

- `cabina.html` è la nuova pagina principale (`http://localhost:8000/`). La dashboard vecchia c'è ancora, su `/dashboard.html`.
- `muting.py` riceve anche la posizione del volto (`/facepos`), dice alla pagina quando è in simulazione e apre la cabina invece della dashboard. Tempi, soglie e calcolo del profilo sono gli stessi di prima (blocco `CFG`).
- `face_ws.py` manda anche la posizione del volto e una piccola anteprima della camera (solo in memoria, non viene salvata), e si ricollega da solo al server delle emozioni.
- La sessione la conduce sempre `muting.py`: la cabina mostra ogni video nella sua fase e mette in pausa `muting.py` quando si staccano le mani o il volto esce dal riquadro. I dati restano quindi coerenti.
- Il QR finale usa lo stesso formato di prima (webapp `davidzhou-polimi.github.io/abstand/app/`).
- `data/` è nuova e vuota: le sessioni vecchie restano nella cartella vecchia.

## Dashboard finale (11 dic 2026)

- Grafica nuova (griglia 8 × 5): `lib/finale.js`. Logo e simboli dei profili: `lib/svg-assets.js`. Sabbia: `abstand-sand.js` del 10 dic.
- Il QR apre `https://davidzhou-polimi.github.io/abstand/app/`. Porta le curve solo dell'area più sensibile (le uniche che l'app legge).
- Se il telefono fatica a leggerlo: in `cabina.html`, blocco `CONFIG`, metti `qrDark: false` (la dimensione è `qrSize`, ora 533 come nella grafica).
- I file di prima sono in `_backup_11dic/`.

## Vedere solo il resoconto

Doppio clic su **`PROVA dashboard.command`**: parte subito la dashboard finale con dati finti, in ciclo. Tasti 1–4 per cambiare profilo, Spazio per passare al passaggio successivo (dall'ultimo, ricomincia).
In `PROVA simulazione`, se salti i video con Spazio, il resoconto usa dati finti.

## Ordine e tempi del resoconto
Colonne e spicchi seguono i video: 1 euphoria, 2 rage, 3 despair, 4 revulsion, 5 panic (l'ordine degli spicchi è la riga `SLICES` di `abstand-sand.js`: se sostituisci il file, ricontrollala).
Ogni colonna va dall'inizio del suo video all'inizio del successivo. Tra due video passano 5 s.
Il grafico è il segnale vero e continuo: pelle (una scala per tutta la sessione) ed espressione del volto. I numeri nelle colonne in basso sono i punteggi rispetto al riposo di ogni video.
Il resoconto resta sullo schermo: dopo l'ultimo passaggio riparte con 8 s di fila senza volto; Reset (o tasto R) lo chiude in qualsiasi momento.

## Modifiche del 14 dic 2026

I file di prima sono in `_backup_14dic/`.

### Resoconto a passaggi (circa 18 s dopo la fine dei dati) · aggiornato il 15 dic 2026
Grafiche: cartella «Dashboard_con passaggi/prova 2». Codice: `lib/finale.js` (disegno) e `cabina.html` (tempi, `CONFIG.reveal`).

1. **Dashboard vuota → piena**: piatto in alto a sinistra, sopra i 5 riquadri «VIDEO 01 … 05», sotto le righe *Outer ring · Face* e *Inner ring · Skin* con miniatura, valori massimo e minimo (`Face max/min`, `Skin max/min` in µS) e curva. La curva è continua come un monitor: la parte non ancora rivelata prosegue piatta dall'ultimo punto (niente scalino). Il logo, piccolo, sta in alto a destra (lo stesso posto anche durante i video).
2. **Risultati, inizio** (dopo `data` 10 s): dati e grafici spariscono, il piatto si sposta e si ingrandisce, in basso compaiono i 4 profili spenti (Absolute, Disguised, Dramatic, Exposed). Resta così `hold` 5 s.
3. **Risultati, fine**: il profilo della persona si accende e compaiono «Your profile is …», «Scan the QR to learn more and start the training» e il QR in basso a destra (lato 538, centrato nel blocco 2×2 della griglia come nel mockup; le linee restano visibili tra i puntini, solo dietro il titolo manca la verticale). Tempi in `CONFIG.reveal`: dashboard piena 4 s, passaggio 1,2 s, risultati 3 s, profilo 1 s. Resta finché la persona è lì.

Spazio passa al passaggio successivo. Tempi: `CONFIG.reveal` = `{ data, move, hold, final }` (secondi).

### Allineamento ed errori

Niente schermate di conferma: quando la persona si sistema, si va avanti da sé.

- Mani: la richiesta resta almeno `handsReadSeconds` 5, poi servono `handsHold` 2 secondi di contatto.
- Volto: prima solo il testo (`faceReadSeconds` 4), poi il riquadro (almeno `faceFrameSeconds` 4, con il volto centrato per `faceHold` 2,5).
- Errore durante il video: resta almeno `errorSeconds` 4 e sparisce dopo `resumeHold` 2 secondi in posizione corretta.
- Tutti i valori sono nel blocco `CONFIG` di `cabina.html`; i testi nel blocco `TEXT`.

### Video

Riempiono sempre tutto il riquadro, ritagliando quello che avanza. In `CONFIG.videoFit`:

- `despair` è verticale: se ne vede circa un terzo in altezza, e `focus` dice cosa seguire (secondo, altezza). Se cambi il file, rifai o togli questi valori.
- `panic` ha due bordi neri sottili dentro il file: `zoom` li nasconde.

### QR (15 dic 2026)
Ora è grande come nella grafica (533 sul foglio 2464 × 1506) e va nell'angolo in basso a destra. I tre mirini sono pieni con gli angoli arrotondati (`qrFinder: 'blocks'`): i mirini a puntini del mockup (`'dots'`) li legge solo qualche app, quindi non sono il default.


## Schermate prima dei video (dic 2026, da `prova 2`)
Avviso, cuffie, mani, camera, errore volto, errore mani: testi, icone e posizioni come nelle grafiche (quote y sul foglio 2464 × 1506, in `LAYOUT` dentro `cabina.html`). Ogni schermata taglia la griglia attorno al testo (`cuts`: verticali e orizzontali tolte tra due righe/colonne, con le tacche ai capi). Il riquadro della camera occupa esattamente 2 × 1 celle (colonne 4-5, riga 2) ed e' a colori. Il logo e' piccolo, in alto a destra, in tutte le schermate e sui video.
