# Fonti di eventi per Orbit (Italia)

Elenco di fonti legittime per suggerire eventi reali vicino all'utente, in base agli interessi. Ricerca del 16/12/2026.

**Metodo e limite importante:** da questo ambiente le pagine ufficiali non erano raggiungibili con fetch diretto (host non consentiti dalla rete della sessione). Le verifiche vengono quindi da ricerche web che riportano pagine ufficiali (termini, docs, changelog) e, dove indicato, da fonti terze. Tutto ciò che non è confermato da una fonte ufficiale è marcato **da verificare**. Prima di integrare una fonte, aprire la pagina dei termini linkata e controllare limiti e licenza correnti.

**Legenda verdetti**
- **Integrabile ora**: ufficiale, gratuito o free tier, termini compatibili, funziona lato server.
- **Integrabile con costi/approvazione**: serve piano a pagamento, contratto o approvazione del fornitore.
- **Solo link manuale**: nessuna API/feed consentito; Orbit può al massimo mostrare un link di ricerca verso il sito.
- **Escluso**: non utilizzabile (API chiusa, termini vietano, solo scraping).

Copertura Italia: A = alta, M = media, B = bassa.

---

## 1. Musica live

| Fonte | Copre | IT | Accesso | Auth/limiti | Verdetto |
|---|---|---|---|---|---|
| Ticketmaster Discovery API (https://developer.ticketmaster.com/products-and-docs/apis/discovery-api/v2) | Concerti, sport, teatro; ricerca per lat/lng+raggio | M (mercato IT presente, copertura piccola/club limitata) | REST JSON | API key gratuita; 5000 chiamate/giorno, 5 req/s (Getting Started; la FAQ dice 2 req/s) | **Integrabile ora** (già in uso). Mostrare link/branding Ticketmaster come da termini |
| Bandsintown API (https://help.artists.bandsintown.com/en/articles/7053475-what-is-the-bandsintown-api) | Date tour per artista | M | REST, per artista (non ricerca per zona) | app_id personale, concesso su richiesta; l'help center dice che l'API è per artisti o chi lavora per loro | **Integrabile con costi/approvazione** (non self-serve; termini: https://corp.bandsintown.com/data-applications-terms) |
| Songkick API | Concerti | M | REST | Non risultano nuove chiavi; fonti terze parlano di $500/mese per nuove app (non ufficiale) | **Escluso** (nessuna chiave self-serve; da verificare con Songkick) |
| TicketOne (https://www.ticketone.it) | Principale ticketing IT | A | Nessuna API pubblica trovata | - | **Solo link manuale** (molti suoi eventi sono comunque su Ticketmaster Discovery, da verificare il grado di sovrapposizione) |
| DICE (https://dice.fm) | Club, indie | M | Nessuna API pubblica trovata (programma partner da verificare) | - | **Solo link manuale** |
| Resident Advisor (https://ra.co) | Elettronica/club | M | Nessuna API ufficiale; esistono solo scraper di terzi | Termini del sito https://ra.co/terms senza concessioni | **Escluso** (solo scraping) |
| Setlist.fm API (https://api.setlist.fm/docs/1.0/index.html) | Scalette passate, non eventi futuri | M | REST | Chiave gratuita, uso non commerciale (da verificare) | **Escluso** per eventi futuri (utile solo per arricchimento) |
| MusicBrainz events (https://musicbrainz.org/doc/MusicBrainz_API) | Eventi musicali, dati comunitari, incompleti sul futuro | B | REST/JSON | Nessuna chiave; ~1 req/s per IP, User-Agent obbligatorio; dati CC0/CC-BY-NC (da verificare) | **Escluso** come fonte principale (dati futuri scarsi) |
| Teatro alla Scala (https://www.teatroallascala.org/en/season) | Opera, balletto, concerti | A (solo Milano) | Sito con calendario; nessun feed ufficiale confermato (esistono feed iCal di un aggregatore terzo, non ufficiale) | - | **Solo link manuale** (da verificare un eventuale export) |
| Fondazioni liriche (Opera di Roma, Regio Torino, Maggio Fiorentino, San Carlo, La Fenice) | Lirica/classica | A | Solo siti web; feed non verificati | - | **Solo link manuale** (da verificare caso per caso) |

Note: per la musica live in Italia nessuna fonte aperta copre bene club e piccoli concerti. La strategia realistica è Ticketmaster + feed .ics + open data locali (sezioni 14 e 15).

## 2. Teatro, danza, comedy

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Ticketmaster Discovery (segmento "Arts & Theatre") | Teatro, musical, comedy | M | REST | **Integrabile ora** (filtro `classificationName=Arts & Theatre`) |
| Piccolo Teatro, Teatro Stabile, Triennale (siti ufficiali) | Stagioni | A (locale) | Solo siti; nessun feed trovato | **Solo link manuale** / .ics se pubblicato |
| Open data comunali/regionali con agende culturali | Eventi culturali | M | CSV/JSON (vedi sez. 14) | **Integrabile ora** dove esiste il dataset |

## 3. Mostre e musei

| Fonte | Copre | IT | Accesso | Auth/licenza | Verdetto |
|---|---|---|---|---|---|
| MiC Luoghi della cultura, dati.cultura.gov.it (https://cultura.gov.it/open-data-e-linked-data) | Anagrafica musei/siti statali con coordinate, orari | A | Open data CSV/linked data (piattaforma in beta) | CC BY 3.0 / CC0 a seconda del dataset | **Integrabile ora** come elenco luoghi (non fornisce mostre o eventi) |
| Domenica al museo (https://cultura.gov.it/domenicalmuseo) | Ingresso gratuito nei musei statali la prima domenica del mese | A | Regola calcolabile (prima domenica) + elenco luoghi MiC | Dettagli e eccezioni da verificare sulla pagina ufficiale | **Integrabile ora** (evento generato a regole, link alla pagina MiC) |
| Europeana API (https://pro.europeana.eu/page/apis) | Patrimonio digitalizzato, non eventi | B | REST | Chiave gratuita | **Escluso** (non contiene eventi) |
| Siti di musei e mostre (Gallerie degli Uffizi, Pinacoteca di Brera, MAXXI, ecc.) | Mostre temporanee | A | Siti web | - | **Solo link manuale** / .ics se presente |
| Open data regionali di cultura (es. Puglia, DMS) | Eventi finanziati | B | CKAN/XLSX | Licenze del portale | **Integrabile ora** ma poco continuo (vedi sez. 14) |

## 4. Cinema

| Fonte | Copre | IT | Accesso | Termini | Verdetto |
|---|---|---|---|---|---|
| TMDB API (https://developer.themoviedb.org/docs/getting-started) | Film in sala/in arrivo per regione `IT`, locandine | A | REST JSON, chiave gratuita | Uso gratuito solo non commerciale; uso commerciale richiede accordo scritto (https://www.themoviedb.org/api-terms-of-use); attribuzione obbligatoria; rate limit ufficiale da verificare | **Integrabile ora** se Orbit è non commerciale, altrimenti **con costi/approvazione**. Dà la data di uscita, non gli orari nei cinema |
| Programmazione cinema locale (Cinecittà News, MYmovies, UCI, The Space) | Orari sale | A | Nessuna API pubblica verificata | - | **Solo link manuale** |
| Festival (Venezia, Roma, Torino Film Festival, Giffoni, Cannes) | Date festival | A | Siti ufficiali | - | Date inseribili a mano in un catalogo curato (feed .ics se presente) |

Nota: il film "in uscita" non ha lat/lng; si propone come evento "nazionale" senza luogo o con link a cinema vicini (Ticketmaster non li copre).

## 5. Sport da vedere

| Fonte | Copre | IT | Accesso | Limiti/termini | Verdetto |
|---|---|---|---|---|---|
| football-data.org (https://docs.football-data.org/general/v4/policies.html) | Serie A calendario e risultati | A (solo calcio) | REST JSON | Free tier: 12 competizioni incl. Serie A, 10 req/min, punteggi in ritardo (fonti terze, da verificare sul sito); uso commerciale da verificare | **Integrabile ora** (chiave `FOOTBALL_DATA_API_KEY`) |
| TheSportsDB (https://www.thesportsdb.com/documentation) | Molti sport e campionati, calendario | M | REST | Chiave test gratuita; piano a pagamento per limiti maggiori; licenza **da verificare** | **Integrabile con costi/approvazione** (da verificare) |
| API-Football (https://www.api-football.com) | Calcio | A | REST | Free tier piccolo (~100 chiamate/giorno), da verificare | **Integrabile con costi/approvazione** |
| Jolpica-F1 (https://github.com/jolpica/jolpica-f1) | Calendario F1 (successore di Ergast) | M (solo GP Imola/Monza; calendario mondiale) | REST JSON, compatibile Ergast, base `https://api.jolpi.ca/ergast/f1` | Gratuito, senza chiave; limite ~4 req/s burst e ~500/h (da verificare), previsto un sistema di token | **Integrabile ora** (cache obbligatoria; mostrare solo GP italiani o tutti) |
| MotoGP, Lega Basket, volley (Superlega), tennis (Internazionali BNL), Giro d'Italia | Calendari | A | Nessuna API ufficiale pubblica trovata | - | **Solo link manuale** o catalogo curato di date; .ics se pubblicati dalle squadre |
| Ticketmaster Discovery (segmento Sports) | Alcuni eventi sportivi con biglietti | M | REST | come sopra | **Integrabile ora** |

## 6. Sport da fare e outdoor

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| FIDAL calendario (https://www.fidal.it/calendario.php) | Gare di atletica, podismo | A | Pagine web; nessuna API/feed verificato | **Solo link manuale** (da verificare esistenza di feed) |
| Calendari gare ciclismo (FCI), triathlon (FITRI), trail | Gare | A | Siti federali, nessun feed verificato | **Solo link manuale** |
| CAI sezioni (https://www.cai.it) | Escursioni sociali | A | Calendari delle singole sezioni, alcuni con .ics | **Solo link manuale** / .ics per sezione |
| Parchi nazionali (es. Gran Paradiso, Stelvio) | Eventi nei parchi | M | Siti web | **Solo link manuale** |
| Strava/Komoot/AllTrails | Percorsi, non eventi | M | API chiuse a questo uso | **Escluso** |
| Astronomia/meteo outdoor | Vedi sez. 8 | - | - | - |

Nota: lo "sport da fare" non ha una fonte aggregata aperta e affidabile in Italia. Consigliato un catalogo curato di gare grandi (maratone, Giro) più .ics.

## 7. Libri, festival letterari, conferenze, scienza

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Festival della Scienza Genova, BergamoScienza, Festivaletteratura Mantova, Salone del Libro Torino, Pordenonelegge, Notte dei Ricercatori | Date annuali, programmi | A | Siti ufficiali, nessuna API | Catalogo curato di date ricorrenti (un record per anno) + **Solo link manuale** per il programma |
| Biblioteche comunali (es. Milano, Roma, Bologna) | Presentazioni, laboratori | M | Alcune pubblicano open data o .ics | **Integrabile ora** dove esiste il dataset |
| Open data cittadini (sez. 14) | Eventi culturali | M | CSV/JSON | **Integrabile ora** |
| Open Library / Google Books | Libri, non eventi | - | REST | **Escluso** (non eventi) |

## 8. Astronomia

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| astronomy-engine (https://www.npmjs.com/package/astronomy-engine) | Fasi lunari, eclissi lunari/solari, equinozi e solstizi, visibilità | A (calcolo, funziona ovunque) | Libreria npm, offline, licenza MIT | **Integrabile ora** (nessuna chiave, nessuna rete, effort S) |
| Picchi sciami meteorici (Perseidi, Geminidi, Quadrantidi) | Date annuali pressoché fisse (IMO) | A | Tabella statica da https://www.imo.net/resources/calendar | **Integrabile ora** (tabella interna con attribuzione, da verificare le date ogni anno) |
| ISS passaggi (https://wheretheiss.at, N2YO https://www.n2yo.com/api/) | Passaggi stazione | A | REST; N2YO richiede chiave e ha limiti orari; Open Notify chiuso/instabile, da verificare | **Integrabile con costi/approvazione** (N2YO free con chiave); in alternativa calcolo con TLE (satellite.js) |
| UAI (https://www.uai.it) | Eventi astrofili | A | Sito, nessun feed verificato | **Solo link manuale** |

## 9. Tech, startup, meetup

| Fonte | Copre | IT | Accesso | Termini | Verdetto |
|---|---|---|---|---|---|
| Meetup GraphQL API (https://www.meetup.com/graphql/) | Gruppi ed eventi tech/hobby | A (Milano, Roma, ecc.) | GraphQL/OAuth | Richiede abbonamento Meetup Pro attivo; Meetup può negare/revocare (help center Meetup) | **Integrabile con costi/approvazione** |
| Luma (https://docs.lu.ma) | Eventi tech/startup | M | API per gestire propri calendari; nessuna API pubblica di scoperta verificata | API solo con Luma Plus, calendar-scoped | **Escluso** per scoperta; **Solo link manuale**. Scraper terzi: non usare |
| Eventbrite API (https://www.eventbrite.com/platform/api) | Eventi pubblici | M | La ricerca pubblica `/v3/events/search/` è stata chiusa a dicembre 2019 (changelog ufficiale); restano solo eventi della propria organizzazione e lookup per ID | - | **Escluso** per scoperta (utile solo se un organizzatore collega il suo account) |
| GDG / DevFest, Codemotion (https://www.codemotion.com), dev.events | Conferenze | M | Siti; Codemotion/dev.events senza API verificata | - | **Solo link manuale** |
| Ticketmaster | Raramente tech | B | - | - | - |

## 10. Cibo e vino

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Vinitaly (Verona), Cibus (Parma), Terra Madre/Salone del Gusto (Torino), Slow Food (https://www.slowfood.it) | Fiere e eventi nazionali | A | Solo siti | Catalogo curato di date + **Solo link manuale** |
| Sagre locali | Hanno portali regionali/pro loco spesso non standard | A | Nessuna fonte nazionale aperta | **Solo link manuale**; coperte in parte da open data turistici regionali (sez. 14) |
| Portali turistici regionali (E015 Lombardia, Emilia-Romagna Turismo) | Sagre, eventi enogastronomici | M | API/open data (sez. 14) | **Integrabile ora** dove la licenza lo consente |

## 11. Gaming, esports, fumetti

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Lucca Comics & Games (https://www.luccacomicsandgames.com), Milan Games Week, Romics, Cartoomics | Fiere annuali | A | Solo siti | Catalogo curato di date (un evento/anno) + **Solo link manuale** |
| Liquipedia API (https://liquipedia.net/api-terms-of-use) | Calendari tornei esports | B | MediaWiki/API con User-Agent identificabile; ~1 req/2 s; accesso a HTML vietato (fonti terze) | Contenuti CC BY-SA 3.0 con attribuzione e condivisione allo stesso modo; chiave/accesso **da verificare** | **Integrabile con costi/approvazione** (da verificare); scarsa utilità in Italia |

## 12. Moda, design, fiere

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Fiera Milano (https://www.fieramilano.it), Salone del Mobile / Milano Design Week, Bologna Fiere (https://www.bolognafiere.it), Pitti Immagine Firenze, Fiera di Rimini | Calendari fiere (B2B in gran parte) | A | Calendari web; feed non verificati | Catalogo curato di date + **Solo link manuale** |
| Fuorisalone (https://www.fuorisalone.it) | Eventi design a Milano | A | Sito | **Solo link manuale** |

## 13. Famiglia, bambini, volontariato

| Fonte | Copre | IT | Accesso | Verdetto |
|---|---|---|---|---|
| Ticketmaster (famiglia/teatro ragazzi) | Spettacoli | M | REST | **Integrabile ora** |
| Biblioteche, musei, comuni (attività per bambini) | Laboratori | M | Open data/.ics | **Integrabile ora** dove disponibili |
| Volontariato: Fondazione Cesvot, CSV (Centri di Servizio per il Volontariato), FAI Giornate FAI (https://fondoambiente.it) | Giornate e iniziative | M | Siti; nessuna API verificata | **Solo link manuale** / catalogo di date (Giornate FAI di primavera e autunno) |

## 14. Aggregatori generali e open data

| Fonte | Copre | IT | Accesso | Auth/limiti/licenza | Verdetto |
|---|---|---|---|---|---|
| OpenAgenda API v2 (https://developers.openagenda.com/en/) | Agende pubbliche, soprattutto Francia | B (poche agende italiane) | REST; `GET https://api.openagenda.com/v2/agendas/{uid}/events`, ricerca agende | Chiave pubblica in header `key` per lettura; licenze per evento/agenda (da verificare) | **Integrabile con costi/approvazione** solo per singole agende italiane identificate (valore basso) |
| Eventbrite | vedi sez. 9 | - | - | - | **Escluso** |
| Allevents.in | Aggregatore globale | M | API ufficiale non verificata; esistono solo scraper di terzi | Prezzi non verificati | **Escluso** (da verificare con il fornitore) |
| PredictHQ (https://www.predicthq.com/pricing) | Eventi per previsione domanda | M | REST | Piano gratuito limitato a 2 località e raggio 2 miglia; prezzi pieni su richiesta | **Integrabile con costi/approvazione** (non adatto a B2C) |
| Comune di Milano, dati.comune.milano.it (CKAN) | Dataset eventi (es. Milano Digital Week, eventi culturali) con coordinate | M | CKAN API + CSV | CC BY 4.0 per i dataset verificati | **Integrabile ora** (dataset puntuali, non agenda completa) |
| Comune di Bologna, dati.comune.bologna.it (CKAN) | Portale open data; agenda eventi non confermata | M | CKAN API | Licenza per dataset da verificare | **Da verificare** (cercare "eventi" nel catalogo) |
| Roma Capitale, Torino (aperTO), Firenze, Napoli | Portali open data | M | CKAN/CSV | Agende eventi non confermate | **Da verificare** |
| Emilia-Romagna Turismo open data (https://emiliaromagnaturismo.it/en/open-data) | API pubbliche del portale turistico (endpoint luoghi confermato; eventi da verificare) | M | REST | Termini sulla pagina open data | **Da verificare** (candidato forte) |
| Regione Lombardia: E015 / in-lombardia.it, dati.lombardia.it (https://www.dati.lombardia.it) | Eventi turistici (oltre 40.000 ripubblicati secondo una presentazione) | M-A | API E015 per operatori; open data CC0 | Policy E015 richiede link canonico alla fonte (https://www.e015.regione.lombardia.it/site/download-policy?id=377) | **Integrabile con costi/approvazione** (accesso E015 da verificare) |
| Regione Toscana (dati.toscana.it), Puglia (dati.puglia.it CKAN: eventi culturali finanziati 2024 in XLSX) | Dataset regionali | B-M | CKAN/XLSX | Licenze per dataset | **Integrabile ora** solo per dataset puntuali; Toscana **da verificare** |
| dati.gov.it (https://www.dati.gov.it) | Catalogo nazionale dei dataset | A | CKAN/DCAT-AP_IT | Licenza per dataset | **Integrabile ora** come strumento di ricerca dei dataset "eventi"; non è una fonte unica |
| Europeana, Wikidata/Wikipedia eventi | - | - | - | - | **Escluso** (non fonti operative di eventi) |

## 15. Feed iCal/.ics (coda lunga)

Molti locali, squadre, università, biblioteche, sezioni CAI e comuni pubblicano un feed .ics (o link "aggiungi al calendario"). Una funzione "Aggiungi un calendario .ics" (l'utente incolla l'URL del feed) copre in modo legittimo la coda lunga:

- L'utente sceglie esplicitamente la fonte e il publisher ne autorizza l'uso pubblicando il feed per l'abbonamento: nessuna violazione dei termini e nessuno scraping.
- Standard aperto (RFC 5545), basta una libreria (es. `node-ical`) e un fetch lato server con cache e rispetto di `ETag`/`Cache-Control`.
- Copre ciò che nessuna API nazionale copre: squadre locali, teatri, sezioni CAI, associazioni, università.
- Costo S/M; per la sicurezza validare l'URL (solo https, blocco IP privati, timeout, dimensione massima) per evitare SSRF.
- Verdetto: **Integrabile ora**. Vedi nota sicurezza: i feed sono dati non attendibili (non eseguire contenuti, sanitizzare testo).

---

# Raccomandazione per Orbit

Priorità (massimo ~10), in ordine di valore/sforzo.

| # | Fonte | Verdetto | Endpoint/uso | Env var | Topic Orbit | Posizione | Effort |
|---|---|---|---|---|---|---|---|
| 1 | Ticketmaster Discovery (già presente) | Integrabile ora | `GET /discovery/v2/events.json?latlong=&radius=&unit=km&countryCode=IT&classificationName=` | `TICKETMASTER_API_KEY` | musica, arti, sport, famiglia | lat/lng | già fatto |
| 2 | Feed .ics dell'utente | Integrabile ora | Fetch server-side di URL .ics, parsing `node-ical`, cache | nessuna | tutti (coda lunga) | spesso solo testo (`LOCATION`/`GEO`): serve geocoding | M |
| 3 | astronomy-engine | Integrabile ora | Calcolo locale: `SearchMoonQuarter`, `SearchLunarEclipse`, `Seasons`; tabella sciami meteorici | nessuna | astronomia | nessuna posizione necessaria (eventi "ovunque") | S |
| 4 | Domenica al museo (regola) + MiC Luoghi della cultura | Integrabile ora | Prima domenica del mese + CSV musei da dati.cultura.gov.it | nessuna | arti, famiglia | lat/lng dal dataset MiC (da verificare i campi) | M |
| 5 | football-data.org | Integrabile ora | `GET /v4/competitions/SA/matches?status=SCHEDULED` | `FOOTBALL_DATA_API_KEY` | sport | solo città/stadio: geocodifica una tantum degli stadi | S/M |
| 6 | TMDB | Integrabile ora se non commerciale | `GET /3/movie/now_playing?region=IT&language=it-IT`, `GET /3/movie/upcoming?region=IT` | `TMDB_API_KEY` | film | nessuna (uscite nazionali) | S |
| 7 | Jolpica-F1 | Integrabile ora | `GET https://api.jolpi.ca/ergast/f1/current.json` (cache giornaliera) | nessuna | sport (motori) | solo città/circuito | S |
| 8 | Open data CKAN comunali/regionali (Milano, Bologna, Emilia-Romagna Turismo, Lombardia, Puglia) | Integrabile ora dove verificato | CKAN `package_search` / `datastore_search` | nessuna (alcuni richiedono chiave) | arti, famiglia, cibo, libri, outdoor | lat/lng spesso presente | M per ogni sorgente |
| 9 | Catalogo curato di date annuali (fiere/festival: Lucca, Vinitaly, Salone del Libro, Festival della Scienza, Giornate FAI, ecc.) | Solo link manuale (dati inseriti da noi) | File JSON/DB interno aggiornato ogni anno con link alla fonte ufficiale | nessuna | gaming, cibo, libri, scienza, design | lat/lng inseribili a mano | M (manutenzione annuale) |
| 10 | Meetup GraphQL | Con costi/approvazione | `POST https://api.meetup.com/gql-ext` (da verificare) | `MEETUP_CLIENT_ID/SECRET` | tech, hobby | lat/lng | M/L (serve Pro) |

Non integrare: Songkick, Resident Advisor, Eventbrite search, Luma discovery, Allevents.in (nessuna API ufficiale verificata), qualsiasi scraper.

## Nuove categorie/sottocategorie da aggiungere agli interessi di Orbit

- **Tech & startup** (meetup, conferenze, hackathon)
- **Libri & letteratura** (festival, presentazioni, biblioteche)
- **Scienza & divulgazione** (festival scientifici, planetari, Notte dei Ricercatori)
- **Astronomia** (fasi lunari, eclissi, sciami meteorici, osservazioni pubbliche)
- **Cibo & vino** (sagre, fiere, degustazioni)
- **Outdoor & sport praticato** (corse, trekking, ciclismo, gare podistiche)
- **Gaming & fumetti** (fiere, tornei)
- **Design & moda** (fiere, Design Week)
- **Volontariato & comunità**
- Sottocategorie musica: pop/rock, elettronica/club, jazz, classica/lirica. Sottocategorie sport: calcio, motori, basket/volley, tennis, ciclismo.

## Non verificato (da controllare prima di integrare)

Licenza e limiti di TheSportsDB e API-Football; rate limit ufficiale TMDB e uso commerciale; termini attuali football-data.org per uso commerciale; limiti correnti Jolpica; esistenza di agende eventi nei portali di Bologna, Roma, Torino, Firenze, Napoli, Toscana; endpoint eventi di Emilia-Romagna Turismo; accesso E015 Lombardia; programmi partner DICE e TicketOne; feed .ics ufficiali di Teatro alla Scala e delle fondazioni liriche; condizioni N2YO; regole attuali di "Domenica al museo".
