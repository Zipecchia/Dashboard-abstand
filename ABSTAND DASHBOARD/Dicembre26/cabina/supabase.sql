-- Muting Institute: tabelle per Supabase (facoltativo)
-- Incolla tutto in Supabase > SQL Editor > Run.
-- Poi in muting.py usa:  --supabase-url https://XXXX.supabase.co  --supabase-key <anon key>
-- (oppure le variabili d'ambiente SUPABASE_URL e SUPABASE_KEY)

create table if not exists muting_sessions (
  uid            text primary key,
  participant    text,
  started_at     timestamptz,
  ended_at       timestamptz,
  status         text,
  profile        int,
  n_v            int,
  n_p            int,
  face_connected boolean
);

create table if not exists muting_samples (
  id          bigint generated always as identity primary key,
  session     text references muting_sessions(uid) on delete cascade,
  t           real,
  emo         text,
  phase       text,
  gsr_us      real,
  gsr_rel     real,
  face_joy    real,
  face_sadness real,
  face_anger  real,
  face_disgust real,
  face_fear   real,
  unique (session, t)
);
create index if not exists muting_samples_session_idx on muting_samples(session, t);

create table if not exists muting_results (
  session    text references muting_sessions(uid) on delete cascade,
  emo        text,
  g_base     real,
  g_peak     real,
  rel        real,
  p          real,
  face_base  real,
  face_peak  real,
  v          real,
  primary key (session, emo)
);

-- Esperimento scolastico: la chiave "anon" puo' leggere e scrivere queste tre tabelle.
-- (Per qualcosa di piu' serio, metti regole piu' strette.)
alter table muting_sessions enable row level security;
alter table muting_samples  enable row level security;
alter table muting_results  enable row level security;
create policy "muting_all_sessions" on muting_sessions for all to anon using (true) with check (true);
create policy "muting_all_samples"  on muting_samples  for all to anon using (true) with check (true);
create policy "muting_all_results"  on muting_results  for all to anon using (true) with check (true);

-- Tempo reale: permette a un'altra pagina/app di ricevere le righe appena arrivano.
alter publication supabase_realtime add table muting_samples;
alter publication supabase_realtime add table muting_results;
alter publication supabase_realtime add table muting_sessions;

-- Permessi per la chiave anon/publishable (i progetti nuovi non li danno piu' in automatico).
-- Senza queste righe Supabase risponde "permission denied" (codice 42501).
grant usage on schema public to anon;
grant select, insert, update on public.muting_sessions, public.muting_samples, public.muting_results to anon;
grant usage, select on all sequences in schema public to anon;
