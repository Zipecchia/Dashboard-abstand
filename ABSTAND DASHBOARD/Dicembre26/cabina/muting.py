#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Muting Institute - sessione con conduttanza cutanea (GSR) + espressione del volto.
VERSIONE CABINA (dic 2026): la pagina principale e' cabina.html (schermo unico del visitatore),
riceve anche la posizione del volto (POST /facepos da face_ws.py) e dice alla pagina se e' in simulazione.
Si avvia con AVVIA.command (o PROVA simulazione.command), non serve il Terminale.

Un solo programma che:
  * legge la conduttanza dall'Arduino (porta seriale)
  * riceve le espressioni del volto (HTTP POST /face, vedi face_ws.py)
  * fa partire / ferma la sessione quando premi il pulsante nella pagina (o SPAZIO, o 's' nel Terminale)
  * salva tutto in un database locale (data/muting.db) e in CSV, e (facoltativo) su Supabase
  * serve la dashboard con grafico e tabella che si aggiornano in tempo reale

Uso:
    python3 muting.py                  # cerca l'Arduino da solo
    python3 muting.py --port /dev/cu.usbmodem21301
    python3 muting.py --sim 4 --fast   # prova senza sensori (profilo finto 1-4)
"""
import argparse
import csv
import io
import json
import math
import os
import queue
import random
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
DATA = HERE / 'data'

# ORDINE dei video: Euphoria, Rage, Despair, Revulsion, Panic
EMOS = ['joy', 'anger', 'sadness', 'disgust', 'fear']
# nome del file video in clips/ per ciascuna emozione (i vecchi nomi joy.mp4, anger.mp4... funzionano ancora)
CLIP_NAMES = {'joy': 'euphoria', 'anger': 'rage', 'sadness': 'despair', 'disgust': 'revulsion', 'fear': 'panic'}
LABEL = {'joy': 'Euphoria', 'sadness': 'Despair', 'anger': 'Rage', 'disgust': 'Revulsion', 'fear': 'Panic'}
PHASES = ['baseline', 'stim', 'rec']
# nomi dei profili come nella dashboard: 1 nessuno · 2 solo fisico · 3 solo visivo · 4 entrambi
PROFILE_NAME = {1: 'Absolute', 2: 'Disguised', 3: 'Dramatic', 4: 'Exposed'}

# ----------------------------------------------------------------------------
# PARAMETRI (qui si tara la sensibilita')
# ----------------------------------------------------------------------------
CFG = dict(
    BASE_S=3,         # secondi di riposo prima di ogni video dal secondo in poi (misura della baseline)
    BASE0_S=5,        # riposo prima del primo video
    STIM_S=0,         # secondi di video: 0 = uguale alla durata del video in clips/ (altrimenti fissa)
    STIM_DEFAULT=15,  # usata se il video di quell'emozione non si trova
    STIM_PAD=0.0,     # secondi in piu dopo la fine del video (il ritardo della pelle e' coperto dal recupero)
    REC_S=2,          # recupero dopo il video: tra due video passano REC_S + BASE_S = 5 s
    REC_LAST_S=4,     # recupero dopo l'ultimo video
    R_REF=200000.0,   # ohm: le due resistenze da 100k in serie
    ADC_AVG=16,       # deve coincidere con N_AVG nello sketch
    GSR_TAU=0.6,      # s: filtro sulla conduttanza
    FACE_TAU=0.4,     # s: filtro sul volto
    P_DEAD=0.05,      # variazione relativa della pelle ignorata (5%): assestamento degli elettrodi, piccole oscillazioni
    P_FULL=0.45,      # variazione relativa che vale P = 1 (+45%)  -> piu alto = meno sensibile
    P_WIN_S=2.0,      # anche la pelle conta come MEDIA degli ultimi secondi: un colpo o una pressione breve pesa meno
    V_DEAD=0.30,      # salita media dell'espressione ignorata (sotto = nessuna reazione)
    V_FULL=0.90,      # salita media che vale V = 1  -> piu alto = meno sensibile
    V_WIN_S=2.0,      # la salita e la MEDIA degli ultimi secondi: un sorriso breve o uno scatto non conta
    TH_P=0.35,        # P sopra questa soglia = "reazione fisica" su quella emozione (circa +19%)
    TH_V=0.45,        # V sopra questa soglia = "reazione visiva" su quella emozione (salita circa 0,57)
    N_NEED=3,         # in quante emozioni (su 5) serve la reazione perche un canale sia "forte"
    FLOOR=0.08,       # Absolute solo se NESSUNA emozione supera questo P o V (quasi impossibile)
)

CLIP_EXTS = ('.mp4', '.m4v', '.mov', '.webm')
CLIP_REPORTED = {}   # durate segnalate dal browser (per i formati che non so leggere da solo)


def _mp4_duration(path):
    """Durata di un mp4/mov leggendo il box 'mvhd' (solo libreria standard)."""
    import struct
    with open(path, 'rb') as f:
        size = os.path.getsize(path)

        def boxes(start, end):
            pos = start
            while pos + 8 <= end:
                f.seek(pos)
                h = f.read(8)
                if len(h) < 8:
                    return
                sz, typ = struct.unpack('>I4s', h)
                hdr = 8
                if sz == 1:
                    sz = struct.unpack('>Q', f.read(8))[0]
                    hdr = 16
                elif sz == 0:
                    sz = end - pos
                if sz < hdr:
                    return
                yield typ, pos + hdr, pos + sz
                pos += sz

        for typ, a, b in boxes(0, size):
            if typ == b'moov':
                for t2, a2, b2 in boxes(a, b):
                    if t2 == b'mvhd':
                        f.seek(a2)
                        ver = f.read(1)[0]
                        f.read(3)
                        if ver == 1:
                            f.read(16)
                            ts, d = struct.unpack('>IQ', f.read(12))
                        else:
                            f.read(8)
                            ts, d = struct.unpack('>II', f.read(8))
                        return d / ts if ts else None
    return None


def clip_file(emo):
    """Nome del file video presente in clips/ per questa emozione (es. 'euphoria.mp4'); se manca, quello atteso."""
    for base in (CLIP_NAMES[emo], emo):
        for ext in CLIP_EXTS:
            if (HERE / 'clips' / (base + ext)).is_file():
                return base + ext
    return CLIP_NAMES[emo] + '.mp4'


def clip_duration(emo):
    """Secondi del video clips/ di questa emozione oppure None se non c'e / non si legge."""
    for _ in (0,):
        p = HERE / 'clips' / clip_file(emo)
        ext = p.suffix.lower()
        if not p.is_file():
            break
        d = None
        if ext != '.webm':
            try:
                d = _mp4_duration(p)
            except Exception:
                d = None
        if not d:
            try:
                import subprocess
                out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                      '-of', 'default=nw=1:nk=1', str(p)], capture_output=True, text=True, timeout=10)
                d = float(out.stdout.strip())
            except Exception:
                d = None
        if d:
            return d
    return CLIP_REPORTED.get(emo)


def stim_seconds(emo):
    """Durata della fase video per questa emozione."""
    if CFG['STIM_S']:
        return float(CFG['STIM_S'])
    d = clip_duration(emo)
    return round(d + CFG['STIM_PAD'], 1) if d else float(CFG['STIM_DEFAULT'])

SIM_MODE = False     # True con --sim: la cabina usa i tasti H/F per mani e volto
PREVIEW = {'jpg': None, 't': 0.0}   # ultima immagine della webcam: solo in memoria, non viene salvata
SAMPLE_DT = 0.2       # s: un campione salvato ogni 0.2 s



class Clock:
    """Orologio (con acceleratore, usato solo in simulazione)."""
    speed = 1.0
    t0 = time.monotonic()

    @classmethod
    def now(cls):
        return (time.monotonic() - cls.t0) * cls.speed


def iso_now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def nz(x, dead, full):
    return clamp((x - dead) / (full - dead))


def median(v):
    s = sorted(v)
    n = len(s)
    if not n:
        return None
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


# ----------------------------------------------------------------------------
# Riconoscimento dei punteggi delle emozioni in un messaggio qualsiasi (JSON)
# ----------------------------------------------------------------------------
SYN = {'joy': 'joy', 'happy': 'joy', 'happiness': 'joy', 'sadness': 'sadness', 'sad': 'sadness',
       'anger': 'anger', 'angry': 'anger', 'disgust': 'disgust', 'fear': 'fear'}
_LABEL_KEYS = ('emotion', 'label', 'expression', 'dominant_emotion')
_CONF_KEYS = ('confidence', 'score', 'prob', 'probability', 'value')


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def find_emotions(obj, depth=0):
    """Cerca nel messaggio i punteggi delle 5 emozioni. Restituisce {emo: 0..1} o None."""
    if depth > 4:
        return None
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kk = SYN.get(str(k).strip().lower())
            if kk and _isnum(v):
                out[kk] = float(v)
        if len(out) >= 3:
            scale = 100.0 if max(out.values()) > 1.5 else 1.0
            return {e: clamp(out.get(e, 0.0) / scale) for e in EMOS}
        lab = next((SYN.get(str(obj[k]).strip().lower()) for k in _LABEL_KEYS
                    if k in obj and isinstance(obj[k], str)), None)
        conf = next((float(obj[k]) for k in _CONF_KEYS if k in obj and _isnum(obj[k])), None)
        if lab and conf is not None:
            scale = 100.0 if conf > 1.5 else 1.0
            return {e: (clamp(conf / scale) if e == lab else 0.0) for e in EMOS}
        for v in obj.values():
            r = find_emotions(v, depth + 1)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj[:3]:
            r = find_emotions(v, depth + 1)
            if r:
                return r
    return None


# ----------------------------------------------------------------------------
# Supabase (facoltativo): invio in background, non blocca mai la sessione
# ----------------------------------------------------------------------------
class Supabase:
    def __init__(self, url, key):
        p = urlparse(url.strip())
        # tengo solo https://xxxx.supabase.co: se hai incollato anche /rest/v1/ o altro, lo tolgo
        self.url = f'{p.scheme}://{p.netloc}' if (p.scheme and p.netloc) else url.strip().rstrip('/')
        self.key = key.strip()
        self.hdr = {'apikey': self.key}
        if not self.key.startswith('sb_'):  # le chiavi nuove (sb_publishable_/sb_secret_) non sono JWT: solo in apikey
            self.hdr['Authorization'] = f'Bearer {self.key}'
        self.q = queue.Queue(maxsize=20000)
        self.status = 'in attesa'
        self._warned = False
        threading.Thread(target=self._run, daemon=True).start()
        threading.Thread(target=self._check, daemon=True).start()

    def _describe_key(self):
        """Descrive la chiave SENZA mostrarla, per capire perche' viene rifiutata."""
        k = self.key
        host = urlparse(self.url).netloc.split('.')[0]
        out = [f'lunghezza {len(k)}']
        if k.startswith('sb_publishable_'):
            out.append('tipo: publishable (ok)')
        elif k.startswith('sb_secret_'):
            out.append('tipo: SECRET (non va: usa la publishable)')
        elif k.count('.') == 2:
            try:
                import base64
                pl = k.split('.')[1]
                pl += '=' * (-len(pl) % 4)
                d = json.loads(base64.urlsafe_b64decode(pl))
                out.append(f"tipo: JWT, ruolo={d.get('role')}")
                if d.get('role') != 'anon':
                    out.append('(deve essere "anon")')
                ref = d.get('ref')
                if ref and ref != host:
                    out.append(f'ATTENZIONE: la chiave e del progetto "{ref}" ma l\'URL e del progetto "{host}"')
                elif ref:
                    out.append('progetto coerente con l\'URL')
            except Exception:
                out.append('tipo: sembra una chiave JWT ma incompleta o con caratteri in piu')
        else:
            out.append('formato sconosciuto: copiata intera? deve iniziare con "sb_publishable_" oppure "eyJ"')
        if k != k.strip() or any(c in k for c in ' "\'\n'):
            out.append('contiene spazi o virgolette')
        return ', '.join(out) + f'; URL progetto: {host}'

    def _check(self):
        """Controllo all'avvio: dice subito se URL, chiave e tabelle sono a posto."""
        req = urllib.request.Request(f'{self.url}/rest/v1/muting_sessions?select=uid&limit=1', headers=self.hdr)
        try:
            urllib.request.urlopen(req, timeout=10).read()
            self.status = 'ok'
            print(f'[supabase] collegato a {self.url}: tabelle trovate.')
        except urllib.error.HTTPError as ex:
            body = ex.read().decode(errors='ignore')
            self.status = f'errore {ex.code}'
            if '42501' in body:
                print('[supabase] la chiave e giusta, ma mancano i PERMESSI sulle tabelle. In Supabase > SQL Editor esegui '
                      'il blocco GRANT in fondo a supabase.sql (3 righe), poi rilancia.')
            elif 'PGRST205' in body or 'PGRST106' in body or ex.code == 404:
                print('[supabase] collegato, ma le tabelle non ci sono: hai eseguito supabase.sql nello SQL Editor?')
            elif ex.code in (401, 403):
                print(f'[supabase] risposta {ex.code}: {body[:160]}')
                print('[supabase] la tua chiave -> ' + self._describe_key())
                print('[supabase] chiave rifiutata: usa la chiave "anon public" o "publishable" (sb_publishable_...) di '
                      'Project Settings > API, NON la secret/service_role. Controlla di averla copiata intera, senza spazi.')
            else:
                print(f'[supabase] errore {ex.code}: {body[:150]}')
            self._warned = True
        except Exception as ex:
            self.status = 'errore rete'
            print(f'[supabase] non raggiungibile ({ex}). Controlla SUPABASE_URL: deve essere https://XXXX.supabase.co')
            self._warned = True

    def push(self, table, row, conflict=None):
        try:
            self.q.put_nowait((table, conflict, row))
        except queue.Full:
            pass

    def _post(self, table, conflict, rows):
        qs = f'?on_conflict={conflict}' if conflict else ''
        req = urllib.request.Request(
            f'{self.url}/rest/v1/{table}{qs}', data=json.dumps(rows).encode(), method='POST',
            headers={**self.hdr, 'Content-Type': 'application/json',
                     'Prefer': 'return=minimal' + (',resolution=merge-duplicates' if conflict else '')})
        urllib.request.urlopen(req, timeout=8).read()

    def _run(self):
        nxt = None
        while True:
            table, conflict, row = nxt or self.q.get()
            nxt = None
            batch = [row]
            t_end = time.time() + 0.4
            while len(batch) < 200:
                rem = t_end - time.time()
                if rem <= 0:
                    break
                try:
                    it = self.q.get(timeout=rem)
                except queue.Empty:
                    break
                if (it[0], it[1]) == (table, conflict):
                    batch.append(it[2])
                else:  # altra tabella: prima chiudo questo invio, cosi' l'ordine resta (sessione prima dei campioni)
                    nxt = it
                    break
            self._send(table, conflict, batch)

    def _send(self, table, conflict, rows):
        for attempt in range(3):
            try:
                self._post(table, conflict, rows)
                self.status = 'ok'
                return
            except urllib.error.HTTPError as ex:
                msg = ex.read().decode(errors='ignore')[:200]
                self.status = f'errore {ex.code}'
                if not self._warned:
                    print(f'[supabase] errore {ex.code} su {table}: {msg}')
                    self._warned = True
                if ex.code in (400, 401, 403, 404, 409):
                    return  # inutile riprovare
            except Exception as ex:  # rete
                self.status = 'errore rete'
                if not self._warned:
                    print(f'[supabase] rete: {ex}')
                    self._warned = True
            time.sleep(1.5)


# ----------------------------------------------------------------------------
# Archivio: SQLite + CSV (+ Supabase)
# ----------------------------------------------------------------------------
class Store:
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS sessions(
        id INTEGER PRIMARY KEY AUTOINCREMENT, uid TEXT UNIQUE, participant TEXT,
        started_at TEXT, ended_at TEXT, status TEXT, profile INTEGER, n_v INTEGER, n_p INTEGER,
        face_connected INTEGER, cfg TEXT);
    CREATE TABLE IF NOT EXISTS samples(
        id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, t REAL, emo TEXT, phase TEXT,
        gsr_us REAL, gsr_rel REAL, face_joy REAL, face_sadness REAL, face_anger REAL,
        face_disgust REAL, face_fear REAL);
    CREATE INDEX IF NOT EXISTS ix_samples_session ON samples(session);
    CREATE TABLE IF NOT EXISTS results(
        session TEXT, emo TEXT, g_base REAL, g_peak REAL, rel REAL, p REAL,
        face_base REAL, face_peak REAL, v REAL, PRIMARY KEY(session, emo));
    """

    def __init__(self, supa=None):
        DATA.mkdir(exist_ok=True)
        (DATA / 'csv').mkdir(exist_ok=True)
        self.db = sqlite3.connect(str(DATA / 'muting.db'), check_same_thread=False)
        self.db.executescript(self.SCHEMA)
        self.lock = threading.Lock()
        self.supa = supa
        self._last_commit = time.time()

    # --- scrittura -----------------------------------------------------------
    def new_session(self, participant, face_ok):
        started = iso_now()
        base = re.sub(r'[^A-Za-z0-9]+', '', participant)[:20] or 'anon'
        uid = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + base
        with self.lock:
            cur = self.db.execute('INSERT INTO sessions(uid,participant,started_at,status,face_connected,cfg) '
                                  'VALUES(?,?,?,?,?,?)', (uid, participant, started, 'running', int(face_ok),
                                                         json.dumps(CFG)))
            self.db.commit()
            no = cur.lastrowid  # numero progressivo della sessione: diventa REPORT #0001 nella webapp
        if self.supa:
            self.supa.push('muting_sessions', dict(uid=uid, participant=participant, started_at=started,
                                                   status='running', face_connected=bool(face_ok)),
                           conflict='uid')
        return dict(uid=uid, participant=participant, started_at=started, no=no)

    def add_sample(self, sess, t, emo, phase, g, rel, face):
        row = (sess['uid'], round(t, 2), emo, phase, None if g is None else round(g, 4),
               None if rel is None else round(rel, 4), *[round(face[e], 3) for e in EMOS])
        with self.lock:
            self.db.execute('INSERT INTO samples(session,t,emo,phase,gsr_us,gsr_rel,face_joy,face_sadness,'
                            'face_anger,face_disgust,face_fear) VALUES(?,?,?,?,?,?,?,?,?,?,?)', row)
            if time.time() - self._last_commit > 1.0:
                self.db.commit()
                self._last_commit = time.time()
        if self.supa:
            keys = ['session', 't', 'emo', 'phase', 'gsr_us', 'gsr_rel'] + ['face_' + e for e in EMOS]
            self.supa.push('muting_samples', dict(zip(keys, row)), conflict='session,t')

    def save_result(self, sess, emo, r):
        rd = lambda x, n: None if x is None else round(x, n)
        row = dict(session=sess['uid'], emo=emo, g_base=rd(r['g_base'], 3), g_peak=rd(r['g_peak'], 3),
                   rel=round(r['rel'], 4),
                   p=round(r['P'], 3), face_base=rd(r['face_base'], 3), face_peak=round(r['face_peak'], 3),
                   v=round(r['V'], 3))
        with self.lock:
            self.db.execute('INSERT OR REPLACE INTO results(session,emo,g_base,g_peak,rel,p,face_base,face_peak,v) '
                            'VALUES(:session,:emo,:g_base,:g_peak,:rel,:p,:face_base,:face_peak,:v)', row)
            self.db.commit()
        if self.supa:
            self.supa.push('muting_results', row, conflict='session,emo')
        self.write_dataset()

    def finish_session(self, sess, status, profile, nV, nP):
        ended = iso_now()
        with self.lock:
            self.db.execute('UPDATE sessions SET ended_at=?,status=?,profile=?,n_v=?,n_p=? WHERE uid=?',
                            (ended, status, profile, nV, nP, sess['uid']))
            self.db.commit()
        if self.supa:
            self.supa.push('muting_sessions', dict(uid=sess['uid'], participant=sess['participant'],
                                                   started_at=sess['started_at'], ended_at=ended, status=status,
                                                   profile=profile, n_v=nV, n_p=nP), conflict='uid')
        self.write_dataset()
        try:
            (DATA / 'csv' / f"sessione_{sess['uid']}.csv").write_text(self.session_csv(sess['uid']), encoding='utf-8')
        except Exception as ex:
            print('[csv] errore:', ex)

    def sync_all(self):
        """Invia a Supabase tutto cio' che e' nel database locale (sicuro da ripetere: fa upsert)."""
        if not self.supa:
            return 0
        with self.lock:
            self.db.commit()
            ses = self.db.execute('SELECT uid,participant,started_at,ended_at,status,profile,n_v,n_p,face_connected '
                                  'FROM sessions ORDER BY id').fetchall()
            res = self.db.execute('SELECT session,emo,g_base,g_peak,rel,p,face_base,face_peak,v FROM results').fetchall()
            smp = self.db.execute('SELECT session,t,emo,phase,gsr_us,gsr_rel,face_joy,face_sadness,face_anger,'
                                  'face_disgust,face_fear FROM samples ORDER BY id').fetchall()
        for r in ses:
            d = dict(zip(['uid', 'participant', 'started_at', 'ended_at', 'status', 'profile', 'n_v', 'n_p',
                          'face_connected'], r))
            d['face_connected'] = bool(d['face_connected'])
            self.supa.push('muting_sessions', d, conflict='uid')
        # le righe delle altre tabelle partono solo dopo che le sessioni sono state spedite
        t0 = time.time()
        while not self.supa.q.empty() and time.time() - t0 < 60:
            time.sleep(0.3)
        time.sleep(1.0)
        for r in res:
            self.supa.push('muting_results', dict(zip(['session', 'emo', 'g_base', 'g_peak', 'rel', 'p', 'face_base',
                                                       'face_peak', 'v'], r)), conflict='session,emo')
        keys = ['session', 't', 'emo', 'phase', 'gsr_us', 'gsr_rel'] + ['face_' + e for e in EMOS]
        for r in smp:
            self.supa.push('muting_samples', dict(zip(keys, r)), conflict='session,t')
        return len(ses), len(res), len(smp)

    # --- lettura -------------------------------------------------------------
    def sessions_list(self, limit=40):
        with self.lock:
            rows = self.db.execute('SELECT uid,participant,started_at,status,profile,n_v,n_p FROM sessions '
                                   'ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
        return [dict(uid=r[0], participant=r[1], started_at=r[2], status=r[3], profile=r[4], n_v=r[5], n_p=r[6])
                for r in rows]

    DATASET_COLS = ['session', 'participant', 'started_at', 'status', 'profile', 'n_v', 'n_p', 'emotion',
                    'g_base_us', 'g_peak_us', 'delta_gsr_pct', 'P', 'face_base', 'face_peak', 'V',
                    'reazione_fisica', 'reazione_visiva']

    def dataset_rows(self, limit=None):
        order = ' '.join(f"WHEN '{e}' THEN {i}" for i, e in enumerate(EMOS))
        q = ('SELECT s.uid,s.participant,s.started_at,s.status,s.profile,s.n_v,s.n_p,r.emo,r.g_base,r.g_peak,'
             'r.rel,r.p,r.face_base,r.face_peak,r.v FROM results r JOIN sessions s ON s.uid=r.session '
             f'ORDER BY s.id DESC, CASE r.emo {order} ELSE 9 END')
        with self.lock:
            rows = self.db.execute(q).fetchall()
        res = []
        for r in rows:
            res.append(dict(zip(self.DATASET_COLS, [
                r[0], r[1], r[2], r[3], r[4], r[5], r[6], LABEL.get(r[7], r[7]), r[8], r[9],
                None if r[10] is None else round(r[10] * 100, 1), r[11], r[12], r[13], r[14],
                int((r[11] or 0) >= CFG['TH_P']), int((r[14] or 0) >= CFG['TH_V'])])))
        return res[:limit] if limit else res

    def write_dataset(self):
        try:
            rows = self.dataset_rows()
            tmp = DATA / 'dataset.csv.tmp'
            with open(tmp, 'w', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=self.DATASET_COLS)
                w.writeheader()
                w.writerows(rows)
            os.replace(tmp, DATA / 'dataset.csv')
        except Exception as ex:
            print('[dataset] errore:', ex)

    def session_csv(self, uid):
        with self.lock:
            self.db.commit()
            cur = self.db.execute('SELECT t,emo,phase,gsr_us,gsr_rel,face_joy,face_sadness,face_anger,face_disgust,'
                                  'face_fear FROM samples WHERE session=? ORDER BY id', (uid,))
            cols = [c[0] for c in cur.description]
            rows = cur.fetchall()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        w.writerows(rows)
        return buf.getvalue()

    def history_snapshot(self, uid):
        with self.lock:
            self.db.commit()
            s = self.db.execute('SELECT uid,participant,started_at,status,profile,n_v,n_p,id FROM sessions WHERE uid=?',
                                (uid,)).fetchone()
            res = {r[0]: r for r in self.db.execute(
                'SELECT emo,g_base,g_peak,rel,p,face_base,face_peak,v FROM results WHERE session=?', (uid,))}
            smp = self.db.execute('SELECT t,emo,phase,gsr_us,face_joy,face_sadness,face_anger,face_disgust,face_fear '
                                  'FROM samples WHERE session=? ORDER BY id', (uid,)).fetchall()
        if not s:
            return None
        emos = []
        for e in EMOS:
            r = res.get(e)
            P = r[4] if r else 0.0
            V = r[7] if r else 0.0
            emos.append(dict(emo=e, label=LABEL[e], state='done' if r else 'wait', P=P, V=V,
                             rel=r[3] if r else 0.0, g_base=r[1] if r else None, g_peak=r[2] if r else None,
                             face_base=r[5] if r else None, face_peak=r[6] if r else 0.0,
                             flagP=bool(r and P >= CFG['TH_P']), flagV=bool(r and V >= CFG['TH_V'])))
        stride = max(1, len(smp) // 1500)
        trace = []
        for i in range(0, len(smp), stride):
            t, emo, ph, g = smp[i][:4]
            ei = EMOS.index(emo) if emo in EMOS else 0
            # come nel live: l'espressione piu alta in quel momento, non solo quella del video
            ft = max(x for x in smp[i][4:9] if x is not None) if any(x is not None for x in smp[i][4:9]) else None
            trace.append([t, g, ft, ei, PHASES.index(ph) if ph in PHASES else 0])
        return dict(mode='history', participant=s[1], session=s[0], no=s[7], started_at=s[2], status=s[3],
                    profile=s[4] or 0, profile_name=PROFILE_NAME.get(s[4] or 0, ''), nV=s[5] or 0, nP=s[6] or 0,
                    profile_final=True, emos=emos, trace=trace, trace_n=len(trace))


# ----------------------------------------------------------------------------
# Motore della sessione
# ----------------------------------------------------------------------------
class Engine:
    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        self.mode = 'idle'  # idle | running | finished | stopped
        self.msg = 'Pronto. Appoggia le mani sulle piastre e premi Avvia.'
        # sensori
        self.adc = None
        self.g_s = None
        self.last_gsr_t = -1e9
        self.last_g_t = None
        self.contact_flag = False
        self.face = {e: 0.0 for e in EMOS}
        self.face_s = dict(self.face)
        self.last_face_t = -1e9
        self.last_face_upd = None
        self.facepos = dict(present=False, x=None, y=None, w=None, t=-1e9)   # volto nell'inquadratura (face_ws.py)
        self.supa_status = lambda: None
        self._reset_session()

    # --- ingressi ------------------------------------------------------------
    def push_gsr(self, adc):
        now = Clock.now()
        with self.lock:
            self.adc = adc
            self.last_gsr_t = now
            self.contact_flag = 6 <= adc <= 1018
            if not self.contact_flag:
                self.g_s = None
                return
            r_skin = CFG['R_REF'] * (1023.0 / adc - 1.0)
            g = 1e6 / r_skin  # microSiemens
            if self.g_s is None or self.last_g_t is None:
                self.g_s = g
            else:
                a = 1 - math.exp(-max(0.0, now - self.last_g_t) / CFG['GSR_TAU'])
                self.g_s += a * (g - self.g_s)
            self.last_g_t = now

    def push_face(self, scores):
        now = Clock.now()
        with self.lock:
            dt = 0.1 if self.last_face_upd is None else max(0.0, now - self.last_face_upd)
            a = 1 - math.exp(-dt / CFG['FACE_TAU'])
            for e in EMOS:
                self.face[e] = scores.get(e, 0.0)
                self.face_s[e] += a * (self.face[e] - self.face_s[e])
            self.last_face_upd = now
            if now - self.last_face_t > 5:
                print('[volto] arrivano i punteggi del volto.')
            self.last_face_t = now

    def push_facepos(self, d):
        with self.lock:
            pres = bool(d.get('present'))
            num = lambda k: float(d[k]) if isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool) else None
            self.facepos = dict(present=pres, x=num('x') if pres else None, y=num('y') if pres else None,
                                w=num('w') if pres else None, t=Clock.now())

    def has_contact(self):
        return self.contact_flag and (Clock.now() - self.last_gsr_t) < 1.5 and self.g_s is not None

    def has_face(self):
        return (Clock.now() - self.last_face_t) < 2.0

    # --- sessione ------------------------------------------------------------
    def _reset_session(self):
        self.paused = False
        self.pause_t = 0.0
        self.stim_fix = {}
        self.sess = None
        self.idx = 0
        self.ph = 0
        self.t_ph = 0.0
        self.t_start = 0.0
        self.last_sample = -1e9
        self.trace = []
        self.lost_n = 0
        self.face_seen = False
        self.live = 0.0          # reazione in corso adesso (0-1): accende l'alone nella griglia
        self.emos = {e: dict(state='wait', g_base=None, g_peak=None, rel=0.0, P=0.0, face_base=None,
                             face_peak=0.0, V=0.0, bg=[], bf=[], fb=None, rise=0.0, face_emo=None) for e in EMOS}

    def durations(self, emo=None):
        e = emo or EMOS[min(self.idx, len(EMOS) - 1)]
        st = self.stim_fix.get(e) or stim_seconds(e)
        i = EMOS.index(e)
        return [float(CFG['BASE0_S' if i == 0 else 'BASE_S']), st, float(CFG['REC_LAST_S' if i == len(EMOS) - 1 else 'REC_S'])]

    def total_s(self):
        return round(sum(sum(self.durations(e)) for e in EMOS), 1)

    def cmd(self, name, participant=''):
        with self.lock:
            if name == 'start':
                return self._start(participant)
            if name == 'stop':
                return self._stop()
            if name == 'next':
                return self._next()
            if name == 'pause':
                return self._pause()
            if name == 'reset':
                return self._reset()
        return False, 'comando sconosciuto'

    def _start(self, participant):
        if self.mode == 'running':
            return False, 'Sessione gia in corso.'
        if not self.has_contact():
            self.msg = 'Contatto assente: appoggia le mani sulle piastre (le due strisce) e riprova.'
            return False, self.msg
        self._reset_session()
        self.stim_fix = {e: stim_seconds(e) for e in EMOS}  # congelate: non cambiano a meta sessione
        participant = (participant or '').strip()[:40] or 'anonimo'
        self.sess = self.store.new_session(participant, self.has_face())
        self.mode = 'running'
        now = Clock.now()
        self.t_start = now
        self._enter_phase(now)
        self.msg = f'Sessione avviata per {participant}.'
        print(f'[sessione] avviata: {participant} ({self.sess["uid"]})')
        return True, self.msg

    def _enter_phase(self, now):
        self.t_ph = now
        self.emos[EMOS[self.idx]]['state'] = PHASES[self.ph]

    def _pause(self):
        """Pausa / riprendi: congela le fasi, i campioni e il video; al ritorno il tempo riparte da dov'era."""
        if self.mode != 'running':
            return False, 'Nessuna sessione in corso.'
        now = Clock.now()
        if not self.paused:
            self.paused, self.pause_t = True, now
            self.msg = 'In pausa. Premi di nuovo Pause per riprendere.'
            return True, self.msg
        dt = now - self.pause_t
        self.paused = False
        self.t_ph += dt
        self.t_start += dt
        self.last_sample += dt
        for r in self.emos.values():       # finestre del volto: riparti pulito
            r['win'] = []
            r['pwin'] = []
        self.msg = 'Sessione ripresa.'
        return True, self.msg

    def _next(self):
        if self.mode != 'running':
            return False, 'Nessuna sessione in corso.'
        if self.paused:
            return False, 'Sei in pausa: riprendi prima.'
        self._advance(Clock.now())
        return True, 'Avanti.'

    def _stop(self):
        if self.mode != 'running':
            return False, 'Nessuna sessione in corso.'
        self._finish('stopped')
        self.msg = 'Sessione fermata. Dati parziali salvati.'
        return True, self.msg

    def _reset(self):
        if self.mode == 'running':
            self._finish('stopped')
        self.mode = 'idle'
        self._reset_session()
        self.msg = 'Pronto. Appoggia le mani sulle piastre e premi Avvia.'
        return True, self.msg

    def _advance(self, now):
        e = EMOS[self.idx]
        self.ph += 1
        if self.ph >= 3:
            self.emos[e]['state'] = 'done'
            self.store.save_result(self.sess, e, self.emos[e])
            self.idx += 1
            self.ph = 0
            if self.idx >= len(EMOS):
                self._finish('finished')
                return
        self._enter_phase(now)

    def _finish(self, status):
        self.paused = False
        for e in EMOS:  # salva anche i parziali
            if self.emos[e]['state'] not in ('wait', 'done'):
                self.store.save_result(self.sess, e, self.emos[e])
        prof, nV, nP = self.profile()
        self.store.finish_session(self.sess, status, prof, nV, nP)
        self.mode = status
        if status == 'finished':
            self.msg = f'Sessione completa. Profilo {prof}: {PROFILE_NAME[prof]}.'
        print(f'[sessione] {status}: profilo {prof} (visivo {nV}/5, fisico {nP}/5)')

    def profile(self):
        """4 Exposed: pelle E volto forti. 1 Absolute: entrambi praticamente piatti.
        Tutti gli altri: vince il canale piu intenso (2 Disguised = pelle, 3 Dramatic = volto)."""
        P = sorted((self.emos[e]['P'] for e in EMOS), reverse=True)
        V = sorted((self.emos[e]['V'] for e in EMOS), reverse=True)
        nP = sum(1 for x in P if x >= CFG['TH_P'])
        nV = sum(1 for x in V if x >= CFG['TH_V'])
        phys, vis = nP >= CFG['N_NEED'], nV >= CFG['N_NEED']
        if phys and vis:
            prof = 4
        elif P[0] < CFG['FLOOR'] and V[0] < CFG['FLOOR']:
            prof = 1
        elif phys != vis:
            prof = 2 if phys else 3
        else:   # nessuno dei due e forte: quale si e mosso di piu rispetto alla sua soglia
            prof = 2 if sum(P[:3]) / CFG['TH_P'] >= sum(V[:3]) / CFG['TH_V'] else 3
        return prof, nV, nP

    def phase_info(self):
        """(emo, fase, secondi_nella_fase) oppure None - usato dalla simulazione."""
        with self.lock:
            if self.mode != 'running':
                return None
            return EMOS[self.idx], PHASES[self.ph], (self.pause_t if self.paused else Clock.now()) - self.t_ph

    # --- ciclo principale (chiamato ~10 volte al secondo) ----------------------
    def tick(self):
        now = Clock.now()
        with self.lock:
            if self.mode != 'running' or self.paused:
                return
            e = EMOS[self.idx]
            r = self.emos[e]
            ph = PHASES[self.ph]
            dur = self.durations()[self.ph]
            el = now - self.t_ph
            contact = self.has_contact()
            g = self.g_s if contact else None
            face_ok = self.has_face()
            if face_ok:
                self.face_seen = True
            if not contact:
                self.lost_n += 1
                self.msg = 'Attenzione: contatto perso, appoggia di nuovo le mani.'
            elif self.msg.startswith('Attenzione'):
                self.msg = 'Sessione in corso.'

            live_p = live_v = 0.0   # quanto sta reagendo in questo istante (pelle, volto)
            if ph == 'baseline':
                if el > 0.3 * dur:  # i primi secondi servono ad assestarsi
                    if g is not None:
                        r['bg'].append(g)
                        r['g_base'] = median(r['bg'])
                    if face_ok:
                        r['bf'].append(dict(self.face_s))
                        # baseline di OGNI espressione (gioia, tristezza, rabbia, disgusto, paura)
                        r['fb'] = {x: median([b[x] for b in r['bf']]) for x in EMOS}
            else:
                if g is not None and r['g_base']:
                    rel = (g - r['g_base']) / r['g_base']
                    if r['g_peak'] is None or g > r['g_peak']:
                        r['g_peak'] = g
                    pw = r.setdefault('pwin', [])
                    pw.append((now, rel))
                    while pw and now - pw[0][0] > CFG['P_WIN_S']:
                        pw.pop(0)
                    if now - pw[0][0] >= 0.7 * CFG['P_WIN_S']:
                        r['rel'] = max(r['rel'], sum(x for _, x in pw) / len(pw))
                    r['P'] = nz(r['rel'], CFG['P_DEAD'], CFG['P_FULL'])
                    live_p = nz(rel, CFG['P_DEAD'], CFG['P_FULL'])
                if ph == 'stim' and face_ok:
                    # Conta qualsiasi cambio d'espressione, non solo quella del video:
                    # si prende l'espressione che sale di piu rispetto alla sua baseline.
                    fb = r['fb'] or {x: 0.0 for x in EMOS}
                    w = r.setdefault('win', [])
                    w.append((now, {x: self.face_s[x] - fb[x] for x in EMOS}))
                    while w and now - w[0][0] > CFG['V_WIN_S']:
                        w.pop(0)
                    if now - w[0][0] >= 0.7 * CFG['V_WIN_S']:   # finestra abbastanza piena
                        for x in EMOS:
                            avg = sum(d[x] for _, d in w) / len(w)   # media sugli ultimi secondi, non il picco
                            live_v = max(live_v, nz(avg, CFG['V_DEAD'], CFG['V_FULL']))
                            if avg > r['rise']:
                                r['rise'], r['face_emo'] = avg, x
                                r['face_base'], r['face_peak'] = fb[x], fb[x] + avg
                    r['V'] = nz(r['rise'], CFG['V_DEAD'], CFG['V_FULL'])

            self.live = max(live_p, live_v)

            # campione per grafico + archivio
            if now - self.last_sample >= SAMPLE_DT:
                self.last_sample = now
                rel_now = None
                if g is not None and r['g_base']:
                    rel_now = (g - r['g_base']) / r['g_base']
                t = max(0.0, now - self.t_start)
                self.trace.append([round(t, 2), None if g is None else round(g, 3),
                                   round(max(self.face_s.values()), 3) if face_ok else None, self.idx, self.ph,
                                   [round(self.face_s[x], 3) for x in EMOS] if face_ok else None])
                self.store.add_sample(self.sess, t, e, ph, g, rel_now,
                                      self.face_s if face_ok else {x: 0.0 for x in EMOS})
            if el >= dur:
                self._advance(now)

    # --- stato per la dashboard ---------------------------------------------
    def snapshot(self, since=0):
        now = Clock.now()
        with self.lock:
            running = self.mode == 'running'
            emos = []
            for e in EMOS:
                r = self.emos[e]
                emos.append(dict(emo=e, label=LABEL[e], state=r['state'], P=round(r['P'], 3), V=round(r['V'], 3),
                                 rel=round(r['rel'], 4), g_base=r['g_base'], g_peak=r['g_peak'],
                                 face_base=r['face_base'], face_peak=round(r['face_peak'], 3), face_emo=r['face_emo'],
                                 flagP=r['P'] >= CFG['TH_P'] and r['state'] != 'wait',
                                 flagV=r['V'] >= CFG['TH_V'] and r['state'] != 'wait'))
            prof, nV, nP = self.profile()
            durs = self.durations()
            if running:
                ref = self.pause_t if self.paused else now
                t_left = max(0.0, durs[self.ph] - (ref - self.t_ph))
                elapsed = ref - self.t_start
                cur = EMOS[self.idx]
                phase = PHASES[self.ph]
            else:
                t_left, elapsed, cur, phase = 0.0, (self.trace[-1][0] if self.trace else 0.0), None, None
            # riposo tra due video = fine recupero + inizio baseline del successivo: si mostra come UNA sola pausa
            rest = None
            if running and PHASES[self.ph] != 'stim':
                if PHASES[self.ph] == 'rec':
                    r_ = durs[2]
                    nxt = float(CFG['BASE_S']) if self.idx < len(EMOS) - 1 else 0.0
                    rest = dict(left=round(t_left + nxt, 1), total=r_ + nxt)
                else:
                    prv = float(CFG['REC_S']) if self.idx > 0 else 0.0
                    rest = dict(left=round(t_left, 1), total=prv + durs[0])
            n = len(self.trace)
            return dict(
                mode=self.mode, paused=self.paused, msg=self.msg, participant=self.sess['participant'] if self.sess else '',
                session=self.sess['uid'] if self.sess else '', no=self.sess['no'] if self.sess else 0,
                emo=cur, emo_label=LABEL.get(cur, ''),
                phase=phase, idx=self.idx, t_left=round(t_left, 1), phase_dur=durs[self.ph] if running else 0,
                elapsed=round(elapsed, 1), total=self.total_s(),
                contact=self.has_contact(), gsr_us=None if self.g_s is None else round(self.g_s, 3),
                adc=None if self.adc is None else round(self.adc, 1), face_ok=self.has_face(),
                face={e: round(self.face_s[e], 3) for e in EMOS}, face_seen=self.face_seen, lost_n=self.lost_n,
                emos=emos, profile=prof if (running or self.mode in ('finished', 'stopped')) else 0,
                profile_name=PROFILE_NAME[prof] if (running or self.mode in ('finished', 'stopped')) else '',
                profile_final=self.mode in ('finished', 'stopped'), nV=nV, nP=nP,
                th=dict(P=CFG['TH_P'], V=CFG['TH_V'], need=CFG['N_NEED']),
                trace_n=n, trace=self.trace[since:] if since <= n else self.trace,
                trace_reset=since > n, supabase=self.supa_status(), clip_order=EMOS,
                clips={e: dict(dur=clip_duration(e), stim=self.stim_fix.get(e) or stim_seconds(e), file=clip_file(e)) for e in EMOS},
                rest=rest, sim=SIM_MODE,
                face_present=self.facepos['present'] and (now - self.facepos['t']) < 1.0 * max(1.0, Clock.speed),
                face_pos_known=(now - self.facepos['t']) < 3.0 * max(1.0, Clock.speed),
                face_x=self.facepos['x'], face_y=self.facepos['y'], face_w=self.facepos['w'],
                tune=dict(P_DEAD=CFG['P_DEAD'], P_FULL=CFG['P_FULL'], V_DEAD=CFG['V_DEAD'], V_FULL=CFG['V_FULL']),
                live=round(self.live, 3) if (running and not self.paused) else 0.0,
                base_s=CFG['BASE_S'], rec_s=CFG['REC_S'])


# ----------------------------------------------------------------------------
# Server HTTP (dashboard + API)
# ----------------------------------------------------------------------------
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
        '.json': 'application/json', '.csv': 'text/csv; charset=utf-8', '.mp4': 'video/mp4',
        '.webm': 'video/webm', '.woff2': 'font/woff2', '.woff': 'font/woff', '.otf': 'font/otf', '.ttf': 'font/ttf', '.mov': 'video/quicktime', '.png': 'image/png', '.jpg': 'image/jpeg'}


def make_handler(eng, store):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='application/json'):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
            self.end_headers()

        def do_GET(self):
            u = urlparse(self.path)
            p = u.path
            q = parse_qs(u.query)
            try:
                if p in ('/', '/cabina.html'):
                    return self._file(HERE / 'cabina.html')
                if p == '/dashboard.html':
                    return self._file(HERE / 'dashboard.html')
                if p == '/state':
                    return self._send(200, eng.snapshot(int(q.get('from', ['0'])[0])))
                if p == '/preview.jpg':
                    if PREVIEW['jpg'] is None or time.time() - PREVIEW['t'] > 5:
                        return self._send(404, {'error': 'nessuna immagine'})
                    return self._send(200, PREVIEW['jpg'], 'image/jpeg')
                if p == '/sessions':
                    return self._send(200, store.sessions_list())
                if p == '/dataset.json':
                    return self._send(200, store.dataset_rows(int(q.get('limit', ['60'])[0])))
                if p == '/dataset.csv':
                    store.write_dataset()
                    return self._file(DATA / 'dataset.csv', 'text/csv; charset=utf-8', download='dataset.csv')
                m = re.fullmatch(r'/session/([\w\-]+)\.csv', p)
                if m:
                    return self._send(200, store.session_csv(m.group(1)), 'text/csv; charset=utf-8')
                m = re.fullmatch(r'/session/([\w\-]+)', p)
                if m:
                    h = store.history_snapshot(m.group(1))
                    return self._send(200 if h else 404, h or {'error': 'sessione non trovata'})
                f = (HERE / p.lstrip('/')).resolve()
                if HERE in f.parents and f.is_file() and f.suffix in MIME and f.name != 'muting.py':
                    return self._file(f)
                self._send(404, {'error': 'non trovato'})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as ex:
                self._send(500, {'error': str(ex)})

        def _file(self, f, ctype=None, download=None):
            if not f.is_file():
                return self._send(404, {'error': 'file mancante'})
            ctype = ctype or MIME.get(f.suffix, 'application/octet-stream')
            size = f.stat().st_size
            start, end, code = 0, size - 1, 200
            rng = self.headers.get('Range', '')
            if rng.startswith('bytes=') and size > 0:   # Safari (iPad/iPhone) vuole i video a pezzi (HTTP 206), altrimenti non li riproduce
                try:
                    a, _, b = rng[6:].split(',')[0].strip().partition('-')
                    if a == '':
                        start = max(0, size - int(b))
                    else:
                        start = int(a)
                        end = min(int(b), size - 1) if b else size - 1
                    if start > end or start >= size:
                        self.send_response(416)
                        self.send_header('Content-Range', f'bytes */{size}')
                        self.send_header('Content-Length', '0')
                        self.end_headers()
                        return
                    code = 206
                except ValueError:
                    start, end, code = 0, size - 1, 200
            length = end - start + 1
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(length))
            self.send_header('Accept-Ranges', 'bytes')
            if code == 206:
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            with open(f, 'rb') as fh:
                fh.seek(start)
                left = length
                while left > 0:
                    chunk = fh.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def do_POST(self):
            if urlparse(self.path).path == '/preview':
                n = int(self.headers.get('Content-Length') or 0)
                data = self.rfile.read(n) if 0 < n < 2_000_000 else b''
                if data[:2] == b'\xff\xd8':  # e' davvero un JPEG
                    PREVIEW['jpg'], PREVIEW['t'] = data, time.time()
                    return self._send(200, {'ok': True})
                return self._send(400, {'error': 'serve un JPEG'})
            try:
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n) or b'{}')
            except Exception:
                return self._send(400, {'error': 'JSON non valido'})
            p = urlparse(self.path).path
            if p == '/cmd':
                ok, msg = eng.cmd(str(body.get('cmd', '')), str(body.get('participant', '')))
                return self._send(200, {'ok': ok, 'msg': msg})
            if p == '/clipdur':
                e, d = str(body.get('emo', '')), body.get('dur')
                if e in EMOS and isinstance(d, (int, float)) and 1 <= d <= 600:
                    CLIP_REPORTED[e] = float(d)
                return self._send(200, {'ok': True})
            if p == '/facepos':
                eng.push_facepos(body if isinstance(body, dict) else {})
                return self._send(200, {'ok': True})
            if p == '/face':
                sc = find_emotions(body)
                if sc is None:
                    return self._send(400, {'error': 'servono i punteggi joy,sadness,anger,disgust,fear'})
                eng.push_face(sc)
                return self._send(200, {'ok': True})
            self._send(404, {'error': 'non trovato'})

    return H


# ----------------------------------------------------------------------------
# Sorgenti: Arduino reale, simulazione, tastiera
# ----------------------------------------------------------------------------
def find_port():
    """Cerca l'Arduino: solo porte USB vere (mai Bluetooth o altre porte del Mac)."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return None
    pat = re.compile(r'usbmodem|usbserial|wchusbserial|ttyacm|ttyusb|^com\d+$', re.I)
    cand = []
    for p in list_ports.comports():
        d = p.device or ''
        name = d.split('/')[-1]
        if 'bluetooth' in d.lower() or not pat.search(name):
            continue
        cand.append(d)
    cand.sort(key=lambda d: (not '/cu.' in d, d))  # su Mac meglio cu.* che tty.*
    return cand[0] if cand else None


def serial_loop(eng, port, baud):
    import serial
    last_report = time.time()
    n_ok = n_bad = 0
    last_bad = ''
    while True:
        try:
            s = serial.Serial(port, baud, timeout=1)
            time.sleep(2.0)  # l'Arduino si resetta all'apertura
            print(f'[seriale] aperta {port}')
            while True:
                line = s.readline().decode(errors='ignore').strip()
                try:
                    tag, _, total = line.split(',')
                    if tag != 'G':
                        raise ValueError
                    eng.push_gsr(int(total) / CFG['ADC_AVG'])
                    n_ok += 1
                except ValueError:
                    if line:
                        n_bad += 1
                        last_bad = line[:50]
                if time.time() - last_report > 5:
                    last_report = time.time()
                    if n_ok == 0:
                        print(f'[seriale] nessun dato valido (scartate {n_bad}, ultima: "{last_bad}"). '
                              'Hai caricato lo sketch gsr_solo con TEST_PLOTTER = 0? Plotter/Monitor chiusi?')
                    n_ok = n_bad = 0
        except Exception as ex:
            print(f'[seriale] {ex} - riprovo tra 2 s')
            time.sleep(2)


def sim_loop(eng, profile):
    rnd = random.Random()
    phys, vis = profile in (2, 4), profile in (3, 4)
    g0 = rnd.uniform(3.5, 7.0)
    amp = {e: (rnd.uniform(0.48, 0.65) if phys else rnd.uniform(0.0, 0.02)) for e in EMOS}
    fpk = {e: (rnd.uniform(0.72, 0.92) if vis else rnd.uniform(0.0, 0.06)) for e in EMOS}
    lvl = 0.0
    face = {e: 0.03 for e in EMOS}
    drift = 0.0
    last = Clock.now()
    n = 0
    print(f'[simulazione] persona finta di profilo {profile} (fisico={phys}, visivo={vis})')
    while True:
        time.sleep(0.05 / Clock.speed)
        now = Clock.now()
        dt = now - last
        last = now
        info = eng.phase_info()
        target = 0.0
        ftarget = {e: 0.03 for e in EMOS}
        if info:
            e, ph, t_in = info
            if ph == 'stim' and t_in > 1.5:
                target = amp[e]
                if t_in > 2.0:
                    ftarget[e] = fpk[e]
        tau = 3.0   # salita e discesa della pelle finta
        lvl += (target - lvl) * (1 - math.exp(-dt / tau))
        drift += rnd.gauss(0, 0.0006) * math.sqrt(dt)
        g = g0 * (1 + lvl + drift + rnd.gauss(0, 0.004))
        r_skin = 1e6 / g
        adc = round(1023.0 * CFG['R_REF'] / (CFG['R_REF'] + r_skin) * CFG['ADC_AVG']) / CFG['ADC_AVG']
        eng.push_gsr(adc)
        n += 1
        if n % 2 == 0:
            for e in EMOS:
                face[e] += (ftarget[e] - face[e]) * (1 - math.exp(-dt * 2 / 0.5))
            eng.push_face({e: clamp(face[e] + rnd.gauss(0, 0.015)) for e in EMOS})


def ticker(eng):
    while True:
        time.sleep(0.1 / Clock.speed)
        try:
            eng.tick()
        except Exception as ex:
            print('[tick] errore:', repr(ex))


def keyboard_loop(eng, name):
    print("Comandi nel Terminale: s = avvia | p = pausa | x = ferma | n = avanti | r = reset | q = esci")
    while True:
        try:
            line = sys.stdin.readline()
        except Exception:
            return
        if not line:
            return
        c = line.strip().lower()
        if c in ('s', 'start'):
            print(eng.cmd('start', name)[1])
        elif c in ('x', 'stop'):
            print(eng.cmd('stop')[1])
        elif c in ('p', 'pause'):
            print(eng.cmd('pause')[1])
        elif c in ('n', 'next'):
            print(eng.cmd('next')[1])
        elif c in ('r', 'reset'):
            print(eng.cmd('reset')[1])
        elif c in ('q', 'quit'):
            os._exit(0)


def load_supabase_config(url='', key=''):
    """URL e chiave: da riga di comando, poi variabili d'ambiente, poi file supabase.env accanto a muting.py."""
    url = url or os.environ.get('SUPABASE_URL', '')
    key = key or os.environ.get('SUPABASE_KEY', '')
    f = HERE / 'supabase.env'
    if f.is_file() and not (url and key):
        for line in f.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            v = v.strip().strip('"\'')
            if k.strip() == 'SUPABASE_URL' and not url:
                url = v
            elif k.strip() == 'SUPABASE_KEY' and not key:
                key = v
    return url, key


def main():
    ap = argparse.ArgumentParser(description='Muting Institute: GSR + volto')
    ap.add_argument('--port', help='porta seriale dell\'Arduino (es. /dev/cu.usbmodem21301, COM3)')
    ap.add_argument('--baud', type=int, default=115200)
    ap.add_argument('--sim', type=int, choices=[1, 2, 3, 4], help='prova senza sensori: persona finta di profilo 1-4')
    ap.add_argument('--speed', type=float, default=1.0, help='velocita\' della simulazione (es. 10)')
    ap.add_argument('--fast', action='store_true', help='sessione brevissima di prova (3/10/2 secondi per emozione, ignora i video)')
    ap.add_argument('--base', type=int)
    ap.add_argument('--stim', type=int)
    ap.add_argument('--rec', type=int)
    ap.add_argument('--rref', type=float, help='resistenza fissa in ohm (default 200000)')
    ap.add_argument('--http', type=int, default=8000)
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--name', default='', help='nome del partecipante di default')
    ap.add_argument('--supabase-url', default='')
    ap.add_argument('--supabase-key', default='')
    ap.add_argument('--sync-all', action='store_true',
                    help='invia a Supabase tutti i dati gia salvati in locale ed esce')
    a = ap.parse_args()

    if a.fast:
        CFG.update(BASE_S=3, STIM_S=10, REC_S=2)
    for k, v in (('BASE_S', a.base), ('STIM_S', a.stim), ('REC_S', a.rec), ('R_REF', a.rref)):
        if v:
            CFG[k] = v
    if a.sim:
        Clock.speed = a.speed
        global SIM_MODE
        SIM_MODE = True

    url, key = load_supabase_config(a.supabase_url, a.supabase_key)
    supa = Supabase(url, key) if (url and key) else None
    store = Store(supa)
    if a.sync_all:
        if not supa:
            sys.exit('Supabase non configurato: metti URL e chiave in supabase.env (vedi LEGGIMI.md).')
        n = store.sync_all()
        t0 = time.time()
        while not supa.q.empty() and time.time() - t0 < 600:
            time.sleep(0.5)
        time.sleep(2)
        print(f'Inviati {n[0]} sessioni, {n[1]} risultati, {n[2]} campioni. Stato Supabase: {supa.status}')
        return
    store.write_dataset()
    eng = Engine(store)
    eng.supa_status = (lambda: supa.status) if supa else (lambda: None)

    threading.Thread(target=ticker, args=(eng,), daemon=True).start()
    if a.sim:
        threading.Thread(target=sim_loop, args=(eng, a.sim), daemon=True).start()
    else:
        port = a.port or find_port()
        if port:
            threading.Thread(target=serial_loop, args=(eng, port, a.baud), daemon=True).start()
        else:
            print('[seriale] nessun Arduino trovato (collegalo con il cavo USB e rilancia). Porte viste: '
                  + ', '.join(p.device for p in __import__('serial.tools.list_ports', fromlist=['x']).comports())
                  + '. Puoi indicarla a mano con --port, oppure prova con --sim 4.')

    srv = ThreadingHTTPServer(('0.0.0.0', a.http), make_handler(eng, store))
    url = f'http://localhost:{a.http}/'
    print(f'Cabina:      {url}')
    print(f'Dashboard operatore (vecchia): {url}dashboard.html')
    tot = 0.0
    for e in EMOS:
        d = clip_duration(e)
        st = stim_seconds(e)
        tot += CFG['BASE_S'] + st + CFG['REC_S']
        print(f'  video {e:8s}: ' + (f'{d:.1f} s' if d else 'NON TROVATO (uso %d s)' % CFG['STIM_DEFAULT']) + f'  -> fase {st:.0f} s')
    tot += CFG['BASE0_S'] - CFG['BASE_S'] + CFG['REC_LAST_S'] - CFG['REC_S']
    print(f'Durata totale sessione: circa {int(tot // 60)} min {int(tot % 60)} s')
    print(f'Dati:        {DATA}  (muting.db, dataset.csv, csv/)')
    print('Supabase:    ' + ('attivo' if supa else 'non configurato (opzionale)'))
    threading.Thread(target=keyboard_loop, args=(eng, a.name), daemon=True).start()
    if not a.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nChiuso.')
        with store.lock:
            store.db.commit()


if __name__ == '__main__':
    main()
