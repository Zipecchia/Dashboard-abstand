#!/bin/bash
# Mostra solo il resoconto finale con dati finti: niente sensori, webcam o video.
# Tasti nella pagina: 1 Absolute · 2 Disguised · 3 Dramatic · 4 Exposed · Spazio ricomincia
cd "$(dirname "$0")" || exit 1
URL="http://localhost:8010/cabina.html?demo"
python3 -m http.server 8010 --bind 127.0.0.1 >/dev/null 2>&1 &
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT
sleep 1
open -a "Google Chrome" "$URL" || open "$URL"
echo "Dashboard di prova aperta nel browser."
echo "Per chiudere: chiudi questa finestra (o Ctrl+C)."
wait $SRV
