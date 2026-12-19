-- Orbit: dati personali dell'onboarding, "segui" (artisti, squadre, ...) e stato degli avvisi

alter table public.profiles
  add column first_name text,
  add column last_name text,
  add column birth_date date;

create table public.follows (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users on delete cascade default auth.uid(),
  category text not null check (category in ('music', 'sport', 'arts', 'film')),
  name text not null check (char_length(name) between 1 and 80),
  external_id text,
  image_url text,
  subtitle text check (char_length(subtitle) <= 80),
  kind text not null default 'other' check (kind in ('artist', 'team', 'athlete', 'other')),
  created_at timestamptz not null default now()
);
create unique index follows_user_category_name_uniq
  on public.follows (user_id, category, lower(name));
create index follows_user_idx on public.follows (user_id);

create table public.alert_states (
  user_id uuid not null references auth.users on delete cascade default auth.uid(),
  alert_id text not null,
  action text not null check (action in ('added', 'dismissed')),
  created_at timestamptz not null default now(),
  primary key (user_id, alert_id)
);

-- Row Level Security
alter table public.follows enable row level security;
alter table public.alert_states enable row level security;

create policy follows_select on public.follows for select using (auth.uid() = user_id);
create policy follows_insert on public.follows for insert with check (auth.uid() = user_id);
create policy follows_update on public.follows for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy follows_delete on public.follows for delete using (auth.uid() = user_id);

create policy alert_states_select on public.alert_states for select using (auth.uid() = user_id);
create policy alert_states_insert on public.alert_states for insert with check (auth.uid() = user_id);
create policy alert_states_update on public.alert_states for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy alert_states_delete on public.alert_states for delete using (auth.uid() = user_id);
