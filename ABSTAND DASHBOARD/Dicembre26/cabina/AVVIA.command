#!/bin/bash
# ABSTAND · CABINA — doppio clic per far partire tutto:
#   1) muting.py (Arduino + sessione + dati)  2) server delle emozioni  3) webcam (face_ws.py)
#   4) la cabina a schermo intero in Chrome, con l'audio già sbloccato.
# Per chiudere tutto: Cmd+Q su Chrome, poi chiudi questa finestra (o Ctrl+C qui).
#
# Usato anche da "PROVA simulazione.command" e "PROVA veloce.command" (stesso file, opzioni diverse).

cd "$(dirname "$0")" || exit 1
DIR="$(pwd)"
MODE="${1:-vero}"          # vero | sim | veloce
LOG="$DIR/data/log"; mkdir -p "$LOG"
PORT=8000

titolo() { printf '\n\033[1m%s\033[0m\n' "$1"; }
ok()     { printf '  \033[32m✓\033[0m %s\n' "$1"; }
no()     { printf '  \033[31m✗\033[0m %s\n' "$1"; }

titolo "ABSTAND · cabina ($MODE)"

# --- chiude eventuali programmi rimasti aperti da una prova precedente ---
for p in $PORT 8765; do lsof -ti tcp:$p 2>/dev/null | xargs kill 2>/dev/null; done
pkill -f "face_ws.py" 2>/dev/null
sleep 0.5

PIDS=()
chiudi() {
  echo; echo "Chiudo tutto..."
  kill "${PIDS[@]}" 2>/dev/null
  pkill -f "face_ws.py" 2>/dev/null
  exit 0
}
trap chiudi INT TERM HUP

# --- Python di sistema per muting.py ---
PY=python3
if ! $PY -c "import serial" 2>/dev/null; then
  echo "  installo pyserial (una volta sola)..."
  $PY -m pip install --user pyserial >/dev/null 2>&1 || $PY -m pip install --user --break-system-packages pyserial >/dev/null 2>&1
fi

# --- ambiente Python con opencv / mediapipe (si crea da solo la prima volta: 3-5 minuti, serve internet) ---
VENV="$DIR/.venv"
REQ="$DIR/../../Prova_22nov/cowen/requirements.txt"
if [ "$MODE" = "vero" ] && ! "$VENV/bin/python3" -c "import cv2, mediapipe, websockets, hsemotion_onnx, serial" 2>/dev/null; then
  titolo "Preparo l'ambiente Python (una volta sola)..."
  BASEPY=""
  for c in python3.12 python3.11 python3.10 python3; do command -v "$c" >/dev/null 2>&1 && { BASEPY="$c"; break; }; done
  echo "  uso $($BASEPY --version 2>&1)"
  rm -rf "$VENV"
  if "$BASEPY" -m venv "$VENV" && "$VENV/bin/pip" install --upgrade pip -q && "$VENV/bin/pip" install -r "$REQ" pyserial; then
    ok "ambiente pronto"
  else
    no "installazione fallita (internet? Python troppo nuovo?). Copia qui sopra l'errore."
    read -p "Invio per chiudere"; exit 1
  fi
fi

# --- 1) muting.py ---
case "$MODE" in
  sim)    ARGS=(--sim $((RANDOM % 4 + 1))) ;;
  veloce) ARGS=(--sim $((RANDOM % 4 + 1)) --fast) ;;
  *)      ARGS=() ;;
esac
$PY -u muting.py --no-browser "${ARGS[@]}" > "$LOG/muting.log" 2>&1 &
PIDS+=($!)
for i in $(seq 1 40); do curl -s -o /dev/null "http://localhost:$PORT/state" && break; sleep 0.25; done
if curl -s -o /dev/null "http://localhost:$PORT/state"; then ok "muting.py acceso"; else no "muting.py non parte: guarda data/log/muting.log"; tail -15 "$LOG/muting.log"; read -p "Invio per chiudere"; chiudi; fi

if [ "$MODE" = "vero" ]; then
  # Arduino
  sleep 2.5
  if grep -q "\[seriale\] aperta" "$LOG/muting.log"; then ok "Arduino collegato ($(grep -o 'aperta .*' "$LOG/muting.log" | head -1 | cut -d' ' -f2))"
  else no "Arduino non trovato: collega il cavo USB e riavvia (dettagli in data/log/muting.log)"; fi

  # --- 2) server delle emozioni (cartella del compagno, NON viene modificata) ---
  SERVER_DIR=""
  if [ -f "$DIR/percorso_server.txt" ]; then SERVER_DIR="$(head -1 "$DIR/percorso_server.txt")"; fi
  for c in "$SERVER_DIR" "$DIR/../../Prova_22nov/cowen" "$DIR/../../Prova_22nov/SERVER" "$HOME/Desktop/cowen" "$HOME/Desktop/SERVER"; do
    [ -n "$c" ] || continue
    f=$(find "$c" -maxdepth 3 -name scientific_emotion_server.py -not -path "*/.venv/*" 2>/dev/null | head -1)
    if [ -n "$f" ]; then SERVER_DIR="$(cd "$(dirname "$f")" && pwd)"; break; fi
    SERVER_DIR=""
  done
  if [ -z "$SERVER_DIR" ]; then
    no "server delle emozioni non trovato. Scrivi il percorso della sua cartella nel file percorso_server.txt (accanto a questo) e riavvia."
    SPY=""
  else
    SPY="$VENV/bin/python3"; [ -x "$SPY" ] || SPY="$SERVER_DIR/.venv/bin/python3"; [ -x "$SPY" ] || SPY="$(dirname "$SERVER_DIR")/.venv/bin/python3"; [ -x "$SPY" ] || SPY=python3
    (cd "$SERVER_DIR" && exec "$SPY" -u scientific_emotion_server.py) > "$LOG/server_emozioni.log" 2>&1 &
    PIDS+=($!)
    ok "server delle emozioni avviato ($SERVER_DIR)"
  fi

  # --- 3) webcam -> posizione del volto + espressioni ---
  FPY="${SPY:-$VENV/bin/python3}"
  CAMARG=()
[ -f "$DIR/camera.txt" ] && CAMARG=(--cam "$(head -1 "$DIR/camera.txt" | tr -d '[:space:]')")   # numero della camera (vedi ELENCO CAMERE.command)
  "$FPY" -u "$DIR/face_ws.py" "${CAMARG[@]}" > "$LOG/volto.log" 2>&1 &
  FPID=$!; PIDS+=($FPID)
  sleep 3
  if kill -0 "$FPID" 2>/dev/null; then ok "webcam accesa (il server delle emozioni si collega da solo quando è pronto)"
  else no "webcam non partita:"; tail -5 "$LOG/volto.log"; echo "  (Impostazioni > Privacy > Fotocamera: abilita il Terminale)"; fi
else
  ok "SIMULAZIONE: niente Arduino né webcam. Nella cabina: F = volto, H = mani, Spazio = salta"
fi

# --- 4) cabina a schermo intero ---
URL="http://localhost:$PORT/"
CHROME="/Applications/Google Chrome.app"
if [ -d "$CHROME" ]; then
  open -na "$CHROME" --args --kiosk --autoplay-policy=no-user-gesture-required \
    --user-data-dir="$HOME/.abstand-chrome" --no-first-run --disable-session-crashed-bubble \
    --disable-features=Translate --overscroll-history-navigation=0 "$URL"
  ok "cabina aperta in Chrome a schermo intero (Cmd+Q per uscire)"
else
  open "$URL"
  no "Chrome non trovato: aperta nel browser predefinito. Metti a schermo intero e fai un clic per l'audio."
fi

titolo "Tutto acceso."
echo "  Per chiudere: Cmd+Q su Chrome, poi chiudi questa finestra."
echo "  Dashboard operatore (vecchia): http://localhost:$PORT/dashboard.html"
echo "  Messaggi di muting.py qui sotto:"
echo
tail -n 0 -f "$LOG/muting.log" &
PIDS+=($!)
wait "${PIDS[0]}"
chiudi
