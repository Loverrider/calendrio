-- Orbit: permessi espliciti per la Data API.
-- Supabase sta rendendo "opt-in" l'esposizione automatica delle nuove tabelle:
-- senza questi GRANT l'app riceverebbe "permission denied". Solo gli utenti autenticati
-- hanno accesso (anon nessuno); le policy RLS delle migrazioni 0001 e 0002 limitano
-- comunque ogni utente alle proprie righe. Rieseguibile senza effetti collaterali.

grant usage on schema public to authenticated;

grant select, insert, update, delete on
  public.profiles,
  public.user_interests,
  public.personal_events,
  public.suggestion_feedback,
  public.follows,
  public.alert_states
to authenticated;

-- suggestion_feedback.id è bigserial: senza questo l'insert fallisce sulla sequenza
grant usage, select on sequence public.suggestion_feedback_id_seq to authenticated;
