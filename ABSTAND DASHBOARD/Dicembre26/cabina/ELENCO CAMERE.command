#!/bin/bash
# Dice quali camere vede il Mac (numero e risoluzione). Il numero giusto va scritto in camera.txt (una riga, es. 1).
cd "$(dirname "$0")" || exit 1
PY="$(pwd)/.venv/bin/python3"; [ -x "$PY" ] || PY=python3
"$PY" - <<'PYEOF'
import cv2
for i in range(6):
    c = cv2.VideoCapture(i)
    ok, f = c.read() if c.isOpened() else (False, None)
    print(f"camera {i}: " + (f"FUNZIONA {f.shape[1]}x{f.shape[0]}" if ok else "non disponibile"))
    c.release()
PYEOF
echo; echo "Scrivi il numero della camera dell'iPad (OBS Virtual Camera) in camera.txt e rilancia AVVIA.command."
read -p "Invio per chiudere"
