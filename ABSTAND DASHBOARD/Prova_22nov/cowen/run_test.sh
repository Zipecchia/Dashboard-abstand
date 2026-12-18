#!/bin/bash
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    echo "Virtual environment (.venv) non trovato."
    echo "Creazione ambiente virtuale e installazione dipendenze in corso..."
    python3 -m venv .venv
    ./.venv/bin/pip install --upgrade pip
    ./.venv/bin/pip install -r requirements.txt
    echo "Installazione completata con successo!"
    echo ""
fi

echo "Esecuzione Test Client & Benchmark (macOS)..."
echo ""
./.venv/bin/python3 test_client.py
