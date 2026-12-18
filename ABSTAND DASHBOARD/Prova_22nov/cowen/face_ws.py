#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ponte  webcam -> server emozioni (scientific_emotion_server.py, WebSocket)  ->  muting.py

Il server HSEmotion non manda niente da solo: aspetta frame JPEG e risponde con i punteggi.
Questo script fa da client: prende i fotogrammi dalla webcam, li manda al server, legge
Happiness / Sadness / Anger / Disgust / Fear e li passa a muting.py (POST /face).

DOVE LANCIARLO: nella cartella del server, con il suo ambiente (ha gia' opencv e websockets):

    Mac:      ./.venv/bin/python3 face_ws.py
    Windows:  .venv\\Scripts\\python.exe face_ws.py

Ordine di avvio (3 finestre del Terminale):
    1) start_server.sh            (il server delle emozioni)
    2) python3 muting.py          (nella cartella muting_gsr_volto)
    3) face_ws.py                 (questo)

Ferma con Ctrl+C. Non tenere aperto in contemporanea il progetto TouchDesigner (.toe) che si
collega allo stesso server: ogni nuova connessione azzera i filtri del server.
"""
import argparse
import json
import sys
import time
import urllib.request

import cv2
from websockets.sync.client import connect

# emozione del progetto  <-  canale del server HSEmotion
MAP = {'joy': 'Happiness', 'sadness': 'Sadness', 'anger': 'Anger', 'disgust': 'Disgust', 'fear': 'Fear'}

ap = argparse.ArgumentParser()
ap.add_argument('--ws', default='ws://127.0.0.1:8765', help='indirizzo del server emozioni')
ap.add_argument('--http', default='http://127.0.0.1:8000', help='indirizzo di muting.py')
ap.add_argument('--cam', default='0', help='numero della webcam (0, 1, ...) oppure un file video')
ap.add_argument('--fps', type=float, default=15)
ap.add_argument('--width', type=int, default=640, help='larghezza massima del frame inviato')
a = ap.parse_args()

cap = cv2.VideoCapture(int(a.cam) if str(a.cam).isdigit() else a.cam)
if not cap.isOpened():
    sys.exit('Webcam non trovata. Prova --cam 1, e controlla Impostazioni > Privacy > Fotocamera per il Terminale.')


def post(scores):
    req = urllib.request.Request(a.http.rstrip('/') + '/face', data=json.dumps(scores).encode(), method='POST',
                                 headers={'Content-Type': 'application/json'})
    urllib.request.urlopen(req, timeout=2).read()


def post_preview(frame):
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (320, int(h * 320 / w))) if w > 320 else frame
    ok, jpg = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 70])
    if ok:
        req = urllib.request.Request(a.http.rstrip('/') + '/preview', data=jpg.tobytes(), method='POST',
                                     headers={'Content-Type': 'image/jpeg'})
        urllib.request.urlopen(req, timeout=2).read()


def run():
    last_print = 0.0
    last_prev = 0.0
    warned_http = False
    sent_ok = False
    with connect(a.ws, max_size=16 * 1024 * 1024) as ws:
        print('[face_ws NUOVO] collegato al server emozioni. Ora mando i punteggi a muting.py su ' + a.http + ' ...')
        period = 1.0 / a.fps
        while True:
            t0 = time.time()
            ok, frame = cap.read()
            if not ok:
                if not str(a.cam).isdigit():  # file video: riparti dall'inizio
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                sys.exit('La webcam ha smesso di rispondere.')
            h, w = frame.shape[:2]
            if w > a.width:
                frame = cv2.resize(frame, (a.width, int(h * a.width / w)))
            ok, jpg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            ws.send(jpg.tobytes())
            d = json.loads(ws.recv())
            if 'error' in d:
                print('server:', d['error'])
                continue
            scores = {k: float(min(1.0, max(0.0, d.get(ch, 0.0)))) for k, ch in MAP.items()}
            try:
                post(scores)
                if not sent_ok:
                    print('[face_ws NUOVO] OK: muting.py ha ricevuto i primi punteggi del volto. Il chip nella dashboard deve essere verde.')
                    sent_ok = True
                warned_http = False
            except Exception as ex:
                if not warned_http:
                    print(f'muting.py non risponde su {a.http}: {ex}. Avvia prima python3 muting.py.')
                    warned_http = True
            if t0 - last_prev > 0.5:  # miniatura per la dashboard (solo in memoria, non salvata)
                last_prev = t0
                try:
                    post_preview(frame)
                except Exception:
                    pass
            if t0 - last_print > 1.0:
                last_print = t0
                print('  '.join(f'{k} {v:.2f}' for k, v in scores.items()))
            time.sleep(max(0.0, period - (time.time() - t0)))


while True:
    try:
        run()
    except KeyboardInterrupt:
        break
    except (ConnectionRefusedError, OSError) as e:
        print(f'Server emozioni non raggiungibile ({a.ws}): {e!r} - riprovo tra 2 s')
        time.sleep(2)
    except Exception as e:
        print('Connessione persa:', e, '- riprovo tra 2 s')
        time.sleep(2)
cap.release()
