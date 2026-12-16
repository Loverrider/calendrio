# Orbit

Calendario futuristico, mobile-first (PWA, interfaccia in italiano) che suggerisce eventi reali (concerti, mostre, sport) in base ai tuoi interessi e a quanto sei disposto a viaggiare. Più rifiuti suggerimenti, meno ne vedi.

## Stack
Next.js (App Router) + TypeScript, Tailwind CSS, Supabase (auth + Postgres con RLS), Ticketmaster Discovery API, Framer Motion, Vitest, Playwright.

## Setup
1. Crea un progetto su [Supabase](https://supabase.com).
2. Esegui `supabase/migrations/0001_init.sql` (SQL editor oppure `supabase db push`).
3. Auth > Providers: abilita **Email** (magic link) e **Google** (vedi "Pubblicazione su Vercel" per URL e redirect).
4. Ottieni una chiave su [developer.ticketmaster.com](https://developer.ticketmaster.com).
5. `cp .env.example .env.local` e compila le variabili.
6. `npm install && npm run dev`

## Modalità mock
`MOCK_PROVIDERS=1 npm run dev`: nessun servizio esterno, utente demo ("Entra in modalità demo" nel login), dati salvati in `.mock-data/`.

## Script
`npm run lint`, `typecheck`, `test`, `test:e2e`, `build`.

## Pubblicazione su Vercel
1. Crea un progetto su [Supabase](https://supabase.com) ed esegui `supabase/migrations/0001_init.sql` nel SQL Editor.
2. Supabase > Authentication > URL Configuration: Site URL = URL di produzione Vercel; Redirect URLs: `https://<dominio>/auth/callback` e `http://localhost:3000/auth/callback`.
3. Abilita i provider **Email** (magic link) e **Google** (client OAuth su Google Cloud Console, redirect URI autorizzato `https://<project-ref>.supabase.co/auth/v1/callback`).
4. Ottieni la Consumer Key su [developer.ticketmaster.com](https://developer.ticketmaster.com).
5. Su vercel.com: Add New > Project > importa il repo GitHub `loverrider/anatomicvisibility`, scegli il branch di produzione (framework Next.js rilevato in automatico) e imposta `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `TICKETMASTER_API_KEY`. Non serve `MOCK_PROVIDERS` ne' la service role key.
6. Clicca Deploy, poi inserisci l'URL Vercel ottenuto nel passo 2.
