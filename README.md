# Orbit

Calendario futuristico, mobile-first (PWA, interfaccia in italiano) che suggerisce eventi reali (concerti, mostre, sport) in base ai tuoi interessi e a quanto sei disposto a viaggiare. Più rifiuti suggerimenti, meno ne vedi.

## Stack
Next.js (App Router) + TypeScript, Tailwind CSS, Supabase (auth + Postgres con RLS), Ticketmaster Discovery API, Framer Motion, Vitest, Playwright.

## Setup
1. Crea un progetto su [Supabase](https://supabase.com).
2. Esegui in ordine `supabase/migrations/0001_init.sql`, `0002_onboarding_follows.sql`, `0003_data_api_grants.sql` e `0004_lock_handle_new_user.sql` (SQL editor oppure `supabase db push`).
3. Auth > Providers: abilita **Email** (con email e password) e **Google** (vedi "Pubblicazione su Vercel" per URL e redirect).
   - Il servizio email incluso in Supabase consegna solo agli indirizzi del team del progetto, al massimo 2 email l'ora. Finché non configuri un SMTP tuo (Auth > SMTP Settings), lascia **"Confirm email" spento**, altrimenti gli altri utenti non ricevono la conferma. Anche il recupero password richiede un SMTP tuo.
4. Auth > Email Templates: i link devono passare da `/auth/confirm`, così funzionano anche se l'email si apre in Safari invece che nell'app installata:
   - **Confirm signup**: `{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=email`
   - **Reset password**: `{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=recovery&next=/auth/update-password`
5. Ottieni una chiave su [developer.ticketmaster.com](https://developer.ticketmaster.com).
6. `cp .env.example .env.local` e compila le variabili.
7. `npm install && npm run dev`

## Modalità mock
`MOCK_PROVIDERS=1 npm run dev`: nessun servizio esterno, utente demo (nel login qualsiasi email e password, o Google, entrano nella demo), dati salvati in `.mock-data/`.

## Script
`npm run lint`, `typecheck`, `test`, `test:e2e`, `build`.

## Pubblicazione su Vercel
1. Crea un progetto su [Supabase](https://supabase.com) ed esegui nel SQL Editor, in ordine, `supabase/migrations/0001_init.sql`, `0002_onboarding_follows.sql`, `0003_data_api_grants.sql` e `0004_lock_handle_new_user.sql`.
2. Supabase > Authentication > URL Configuration: Site URL = URL di produzione Vercel; Redirect URLs: `https://<dominio>/auth/callback`, `https://<dominio>/auth/confirm` e gli stessi su `http://localhost:3000`.
3. Abilita i provider **Email** (email e password; imposta i template email come nel Setup, punto 4) e **Google** (client OAuth su Google Cloud Console, redirect URI autorizzato `https://<project-ref>.supabase.co/auth/v1/callback`).
4. Ottieni la Consumer Key su [developer.ticketmaster.com](https://developer.ticketmaster.com).
5. Su vercel.com: Add New > Project > importa il repo GitHub `loverrider/calendrio`, scegli il branch di produzione (framework Next.js rilevato in automatico) e imposta `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` (la "publishable key" di Supabase, o la vecchia "anon key"), `TICKETMASTER_API_KEY`. Non serve `MOCK_PROVIDERS` ne' la service role key.
6. Clicca Deploy, poi inserisci l'URL Vercel ottenuto nel passo 2.
