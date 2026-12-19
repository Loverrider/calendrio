-- Orbit: handle_new_user serve solo al trigger su auth.users.
-- Non deve essere chiamabile via /rest/v1/rpc (avviso 0028/0029 del linter Supabase).
-- Il trigger continua a funzionare: il permesso EXECUTE non serve a chi lo fa scattare.
revoke execute on function public.handle_new_user() from public, anon, authenticated;
