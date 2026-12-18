#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ponte  webcam -> server emozioni (scientific_emotion_server.py, WebSocket) -> muting.py
VERSIONE CABINA (dic 2026). Rispetto alla versione vecchia:
  * manda a muting.py anche DOVE si trova il volto nell'inquadratura (POST /facepos),
    cosi' la cabina sa se c'e' una persona e se e' centrata;
  * manda una piccola anteprima della camera (POST /preview, solo in memoria) per il riquadro a schermo;
  * il riconoscimento della presenza funziona anche se il server delle emozioni non e' ancora pronto:
    si ricollega da solo.

Non serve lanciarlo a mano: lo fa AVVIA.command, con il Python del server delle emozioni
(che ha gia' opencv e websockets).
"""
import argparse
import json
import sys
import time
import urllib.request

import cv2

try:
    from websockets.sync.client import connect
except Exception:  # websockets assente: solo presenza del volto, niente punteggi
    connect = None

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

CASCADE = None
try:
    import os
    nome = 'haarcascade_frontalface_default.xml'
    locale = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib', nome)  # copia nella cartella cabina
    CASCADE = cv2.CascadeClassifier(locale if os.path.isfile(locale) else cv2.data.haarcascades + nome)
    if CASCADE.empty():
        CASCADE = None
except Exception:
    CASCADE = None
if CASCADE is None:
    print('Attenzione: rilevatore di volti di OpenCV non trovato: la presenza si deduce solo dai punteggi.')


def post(path, payload, ctype='application/json'):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    req = urllib.request.Request(a.http.rstrip('/') + path, data=data, method='POST', headers={'Content-Type': ctype})
    urllib.request.urlopen(req, timeout=2).read()


# rilevatore MediaPipe (molto piu affidabile del cascade di OpenCV: regge occhiali, luce, testa inclinata)
MPDET = None
try:
    import os
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    _m = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib', 'blaze_face_short_range.tflite')
    MPDET = mp_vision.FaceDetector.create_from_options(mp_vision.FaceDetectorOptions(
        base_options=mp_python.BaseOptions(model_asset_path=_m), min_detection_confidence=0.35))
    print('Rilevatore di volti: MediaPipe')
except Exception as ex:
    print('MediaPipe non disponibile per la presenza del volto (' + str(ex) + '): uso OpenCV')

_last = [None, 0.0]   # ultimo volto visto e quando: tiene "presente" per 0.8 s anche se un frame lo perde


def find_face_mp(frame):
    h, w = frame.shape[:2]
    img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    dets = MPDET.detect(img).detections
    if not dets:
        return (False, None, None, None)
    b = max(dets, key=lambda d: d.bounding_box.width * d.bounding_box.height).bounding_box
    return (True, (b.origin_x + b.width / 2) / w, (b.origin_y + b.height / 2) / h, b.width / w)


def find_face(frame):
    """Volto piu grande: (present, cx, cy, w) in frazioni dell'inquadratura (immagine NON specchiata)."""
    if MPDET is not None:
        try:
            r = find_face_mp(frame)
        except Exception:
            r = None
        if r is not None:
            if r[0]:
                _last[0], _last[1] = r, time.time()
                return r
            if _last[0] is not None and time.time() - _last[1] < 0.8:
                return _last[0]
            return r
    if CASCADE is None:
        return None
    h, w = frame.shape[:2]
    sc = 320.0 / w
    small = cv2.resize(frame, (320, int(h * sc)))
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
    faces = CASCADE.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(36, 36))
    if len(faces) == 0:
        return (False, None, None, None)
    x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3])
    sh, sw = gray.shape[:2]
    return (True, (x + fw / 2) / sw, (y + fh / 2) / sh, fw / sw)


ws = None
next_try = 0.0
warned_ws = warned_http = False
last_print = last_prev = 0.0
period = 1.0 / a.fps
print('Webcam aperta. Ctrl+C per fermare.')
try:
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

        # 1) dov'e' il volto
        pos = find_face(frame)
        try:
            if pos is not None:
                post('/facepos', {'present': pos[0], 'x': pos[1], 'y': pos[2], 'w': pos[3]})
            if t0 - last_prev > 0.2:   # anteprima piccola per il riquadro della cabina
                last_prev = t0
                ph = int(frame.shape[0] * 320 / frame.shape[1])
                ok2, pj = cv2.imencode('.jpg', cv2.resize(frame, (320, ph)), [cv2.IMWRITE_JPEG_QUALITY, 60])
                if ok2:
                    post('/preview', pj.tobytes(), 'image/jpeg')
            warned_http = False
        except Exception as ex:
            if not warned_http:
                print(f'muting.py non risponde su {a.http}: {ex}')
                warned_http = True

        # 2) punteggi delle espressioni dal server emozioni
        if connect is not None and ws is None and t0 >= next_try:
            try:
                ws = connect(a.ws, max_size=16 * 1024 * 1024, open_timeout=3)
                print('Collegato al server emozioni.')
                warned_ws = False
            except Exception as ex:
                ws = None
                next_try = t0 + 3
                if not warned_ws:
                    print(f'Server emozioni non ancora pronto ({a.ws}) - riprovo da solo.')
                    warned_ws = True
        if ws is not None:
            try:
                ok, jpg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                ws.send(jpg.tobytes())
                try:
                    d = json.loads(ws.recv(timeout=3))
                except TypeError:
                    d = json.loads(ws.recv())
                if 'error' not in d:
                    scores = {k: float(min(1.0, max(0.0, d.get(ch, 0.0)))) for k, ch in MAP.items()}
                    try:
                        post('/face', scores)
                    except Exception:
                        pass
                    if t0 - last_print > 2.0:
                        last_print = t0
                        print(('volto ' if pos and pos[0] else 'nessun volto  ') + '  '.join(f'{k} {v:.2f}' for k, v in scores.items()))
            except Exception as ex:
                print('Connessione al server emozioni persa:', ex, '- riprovo')
                try:
                    ws.close()
                except Exception:
                    pass
                ws, next_try = None, time.time() + 2
        time.sleep(max(0.0, period - (time.time() - t0)))
except KeyboardInterrupt:
    pass
cap.release()
