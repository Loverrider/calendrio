# Orbit

Calendario futuristico, mobile-first (PWA, interfaccia in italiano) che suggerisce eventi reali (concerti, mostre, sport) in base ai tuoi interessi e a quanto sei disposto a viaggiare. Più rifiuti suggerimenti, meno ne vedi.

## Stack
Next.js (App Router) + TypeScript, Tailwind CSS, Supabase (auth + Postgres con RLS), Ticketmaster Discovery API, Framer Motion, Vitest, Playwright.

## Setup
1. Crea un progetto su [Supabase](https://supabase.com).
2. Esegui `supabase/migrations/0001_init.sql` (SQL editor oppure `supabase db push`).
3. Auth > Providers: abilita **Email** (magic link) e **Google**.
   - Google Cloud Console: crea un OAuth client (Web) con redirect `https://<project>.supabase.co/auth/v1/callback`, poi incolla client id/secret in Supabase.
   - Auth > URL Configuration: imposta Site URL e aggiungi `http://localhost:3000/auth/callback` (e l'URL di produzione `/auth/callback`) ai Redirect URLs.
4. Ottieni una chiave su [developer.ticketmaster.com](https://developer.ticketmaster.com).
5. `cp .env.example .env.local` e compila le variabili.
6. `npm install && npm run dev`

## Modalità mock
`MOCK_PROVIDERS=1 npm run dev`: nessun servizio esterno, utente demo ("Entra in modalità demo" nel login), dati salvati in `.mock-data/`.

## Script
`npm run lint`, `typecheck`, `test`, `test:e2e`, `build`.

## Deploy su Vercel
Importa il repo, imposta le variabili d'ambiente di `.env.example` (con `MOCK_PROVIDERS=0`) e aggiungi il dominio di produzione ai Redirect URLs di Supabase.
