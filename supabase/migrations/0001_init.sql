-- Orbit: schema iniziale

create table public.profiles (
  id uuid primary key references auth.users on delete cascade,
  display_name text,
  home_lat double precision,
  home_lng double precision,
  home_label text,
  radius_km int not null default 50 check (radius_km between 5 and 500),
  onboarded_at timestamptz,
  created_at timestamptz default now()
);

create table public.user_interests (
  user_id uuid not null references auth.users on delete cascade,
  topic_key text not null,
  primary key (user_id, topic_key)
);

create table public.personal_events (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users on delete cascade default auth.uid(),
  title text not null check (char_length(title) between 1 and 200),
  notes text,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  all_day boolean not null default false,
  location text,
  color text,
  source text,
  source_external_id text,
  created_at timestamptz default now(),
  check (ends_at >= starts_at)
);
create index personal_events_user_starts_idx on public.personal_events (user_id, starts_at);
create unique index personal_events_source_uniq
  on public.personal_events (user_id, source, source_external_id)
  where source_external_id is not null;

create table public.suggestion_feedback (
  id bigserial primary key,
  user_id uuid not null references auth.users on delete cascade default auth.uid(),
  source text not null,
  external_id text not null,
  action text not null check (action in ('accepted', 'dismissed')),
  topic_key text,
  created_at timestamptz not null default now(),
  unique (user_id, source, external_id)
);
create index suggestion_feedback_user_created_idx
  on public.suggestion_feedback (user_id, created_at desc);

-- Row Level Security
alter table public.profiles enable row level security;
alter table public.user_interests enable row level security;
alter table public.personal_events enable row level security;
alter table public.suggestion_feedback enable row level security;

create policy profiles_select on public.profiles for select using (auth.uid() = id);
create policy profiles_insert on public.profiles for insert with check (auth.uid() = id);
create policy profiles_update on public.profiles for update using (auth.uid() = id) with check (auth.uid() = id);
create policy profiles_delete on public.profiles for delete using (auth.uid() = id);

create policy user_interests_select on public.user_interests for select using (auth.uid() = user_id);
create policy user_interests_insert on public.user_interests for insert with check (auth.uid() = user_id);
create policy user_interests_update on public.user_interests for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy user_interests_delete on public.user_interests for delete using (auth.uid() = user_id);

create policy personal_events_select on public.personal_events for select using (auth.uid() = user_id);
create policy personal_events_insert on public.personal_events for insert with check (auth.uid() = user_id);
create policy personal_events_update on public.personal_events for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy personal_events_delete on public.personal_events for delete using (auth.uid() = user_id);

create policy suggestion_feedback_select on public.suggestion_feedback for select using (auth.uid() = user_id);
create policy suggestion_feedback_insert on public.suggestion_feedback for insert with check (auth.uid() = user_id);
create policy suggestion_feedback_update on public.suggestion_feedback for update using (auth.uid() = user_id) with check (auth.uid() = user_id);
create policy suggestion_feedback_delete on public.suggestion_feedback for delete using (auth.uid() = user_id);

-- Crea il profilo alla registrazione
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, display_name)
  values (new.id, coalesce(new.raw_user_meta_data ->> 'full_name', new.raw_user_meta_data ->> 'name'))
  on conflict (id) do nothing;
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();
