#!/bin/bash
# Prova completa SENZA sensori e SENZA webcam: persona finta (profilo a caso), video veri.
# Nella cabina: F = volto (assente / non centrato / centrato), H = mani sui sensori on/off, Spazio = salta.
cd "$(dirname "$0")" && exec ./AVVIA.command sim
