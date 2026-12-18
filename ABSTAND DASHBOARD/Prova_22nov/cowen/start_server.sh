#!/bin/bash
cd "$(dirname "$0")"

# Se l'ambiente virtuale non esiste, crealo e installa i pacchetti
if [ ! -d ".venv" ]; then
    echo "Virtual environment (.venv) non trovato."
    echo "Creazione ambiente virtuale e installazione dipendenze in corso..."
    python3 -m venv .venv
    ./.venv/bin/pip install --upgrade pip
    ./.venv/bin/pip install -r requirements.txt
    echo "Installazione completata con successo!"
    echo ""
fi

echo "Avvio del Server Scientific Emotion Recognition (macOS)..."
echo "Ascolto su ws://127.0.0.1:8765 per TouchDesigner"
echo "Premi Ctrl+C per fermare il server."
echo ""
./.venv/bin/python3 scientific_emotion_server.py
