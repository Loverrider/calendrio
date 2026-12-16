export interface City {
  name: string;
  lat: number;
  lng: number;
}

/** Città italiane selezionabili nell'onboarding (capoluoghi di regione + altre città). */
export const CITIES: City[] = [
  { name: "Aosta", lat: 45.7377, lng: 7.3153 },
  { name: "Torino", lat: 45.0703, lng: 7.6869 },
  { name: "Milano", lat: 45.4642, lng: 9.19 },
  { name: "Bergamo", lat: 45.6983, lng: 9.6773 },
  { name: "Brescia", lat: 45.5416, lng: 10.2118 },
  { name: "Trento", lat: 46.0748, lng: 11.1217 },
  { name: "Venezia", lat: 45.4408, lng: 12.3155 },
  { name: "Verona", lat: 45.4384, lng: 10.9916 },
  { name: "Padova", lat: 45.4064, lng: 11.8768 },
  { name: "Trieste", lat: 45.6495, lng: 13.7768 },
  { name: "Genova", lat: 44.4056, lng: 8.9463 },
  { name: "Bologna", lat: 44.4949, lng: 11.3426 },
  { name: "Parma", lat: 44.8015, lng: 10.3279 },
  { name: "Modena", lat: 44.6471, lng: 10.9252 },
  { name: "Rimini", lat: 44.0678, lng: 12.5695 },
  { name: "Firenze", lat: 43.7696, lng: 11.2558 },
  { name: "Pisa", lat: 43.7228, lng: 10.4017 },
  { name: "Perugia", lat: 43.1107, lng: 12.3908 },
  { name: "Ancona", lat: 43.6158, lng: 13.5189 },
  { name: "Roma", lat: 41.9028, lng: 12.4964 },
  { name: "L'Aquila", lat: 42.3498, lng: 13.3995 },
  { name: "Campobasso", lat: 41.5603, lng: 14.6627 },
  { name: "Napoli", lat: 40.8518, lng: 14.2681 },
  { name: "Salerno", lat: 40.6824, lng: 14.7681 },
  { name: "Bari", lat: 41.1171, lng: 16.8719 },
  { name: "Lecce", lat: 40.3515, lng: 18.1750 },
  { name: "Potenza", lat: 40.6404, lng: 15.8056 },
  { name: "Catanzaro", lat: 38.9098, lng: 16.5877 },
  { name: "Palermo", lat: 38.1157, lng: 13.3615 },
  { name: "Catania", lat: 37.5079, lng: 15.083 },
  { name: "Cagliari", lat: 39.2238, lng: 9.1217 },
];
