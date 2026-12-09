-- OilRadar · танкерный флот у Ирана (все рейды, стоянки и проливы иранской стороны). Навык oilradar-fleet.
-- Выполнить ОДИН раз в Supabase → SQL Editor. Старые таблицы не трогает.

-- 1. Один снимок одной зоны (радар или оптика)
create table if not exists public.rv_fleet_obs (
  obs_id       text primary key,                  -- qeshm_2025-03-14_s1_0238 (зона_дата_датчик_ЧЧММ UTC)
  zone         text not null,                     -- kharg | assaluyeh | lavan | sirri | qeshm | bandar_abbas | larak_east | jask | chabahar | gwatr
  date         date not null,
  time_utc     text,
  sensor       text not null check (sensor in ('s1','s2')),
  coverage     real,                              -- доля зоны на снимке
  clear_frac   real,                              -- доля воды без облаков (оптика)
  usable       boolean not null default true,     -- годен для подсчёта (покрытие и облачность в норме)
  n_total      int,                               -- танкеров от 220 м
  n_vlcc       int,                               -- от 300 м
  n_suez       int,                               -- 260–290 м
  n_afra       int,                               -- 240–250 м
  n_pmax       int,                               -- 220–230 м
  n_moving     int,                               -- из них на ходу (оптика, по следу)
  status       text not null default 'auto' check (status in ('auto','approved','corrected')),
  detector     text,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index if not exists rv_fleet_obs_zone_date on public.rv_fleet_obs (zone, date);

-- 2. Каждый танкер на снимке
create table if not exists public.rv_fleet_ships (
  obs_id     text not null references public.rv_fleet_obs(obs_id) on delete cascade,
  n          int  not null,
  lat        double precision,
  lon        double precision,
  length_m   int,                                 -- длина корпуса, округлённая вверх до 10 м
  width_m    int,
  cls        text,                                -- VLCC | SUEZ | AFRA | PMAX
  motion     text,                                -- stationary | moving | undecided
  heading    int,                                 -- курс, если на ходу
  dwell_days int,                                 -- сколько дней стоит на этом месте (оценка по снимкам)
  primary key (obs_id, n)
);

-- 3. Флот по дням: сумма по всем зонам (у каждой зоны — последний годный снимок не старше 6 дней) и изменение к прошлому дню
create table if not exists public.rv_fleet_daily (
  date          date primary key,
  n_total       int,
  n_vlcc        int,
  n_suez        int,
  n_afra        int,
  n_pmax        int,
  d_total       int,                              -- изменение к предыдущему дню с данными (минус = ушли из флота)
  d_vlcc        int,
  d_suez        int,
  d_afra        int,
  d_pmax        int,
  zones_fresh   int,                              -- сколько зон с годным снимком не старше 6 дней
  zones_total   int,
  fresh_obs     text[],                           -- снимки, давшие изменение в этот день
  updated_at    timestamptz not null default now()
);

-- 4. Танкеры на ходу в воротах: Ормуз (иранская сторона и фарватер) и 57.8° в. д. у Джаска
create table if not exists public.rv_fleet_passes (
  pass_id     text primary key,                   -- hormuz_2026-11-18_0651_26.6907_56.4889
  gate        text not null,                      -- hormuz | jask
  side        text,                               -- iran | lane | coast | open
  date        date not null,
  time_utc    text,
  direction   text check (direction in ('out','in','across')),
  lat         double precision,
  lon         double precision,
  length_m    int,
  cls         text,
  heading     int,
  deck        text,                               -- red_green (танкер) | light (может быть не танкер)
  status      text not null default 'auto' check (status in ('auto','approved','corrected','rejected')),
  created_at  timestamptz not null default now()
);
create index if not exists rv_fleet_passes_date on public.rv_fleet_passes (date);

-- 5. Сверка независимых проверяющих (5 субагентов) с подсчётом
create table if not exists public.rv_fleet_checks (
  check_id    text primary key,                   -- round3_qeshm_2025-03-14_s2_0705
  round       int not null,
  obs_id      text,
  reviewers   int,                                -- сколько проверяли
  agree_frac  real,                               -- доля танкеров, по которым все согласны
  n_counter   int,                                -- сколько насчитал скрипт
  n_median    int,                                -- медиана проверяющих
  spread      int,                                -- максимум − минимум у проверяющих
  note        text,
  created_at  timestamptz not null default now()
);

-- Чтение для всех (публичный ключ), запись только ключом сервиса.
alter table public.rv_fleet_obs    enable row level security;
alter table public.rv_fleet_ships  enable row level security;
alter table public.rv_fleet_daily  enable row level security;
alter table public.rv_fleet_passes enable row level security;
alter table public.rv_fleet_checks enable row level security;
drop policy if exists rv_fleet_obs_read    on public.rv_fleet_obs;
drop policy if exists rv_fleet_ships_read  on public.rv_fleet_ships;
drop policy if exists rv_fleet_daily_read  on public.rv_fleet_daily;
drop policy if exists rv_fleet_passes_read on public.rv_fleet_passes;
drop policy if exists rv_fleet_checks_read on public.rv_fleet_checks;
create policy rv_fleet_obs_read    on public.rv_fleet_obs    for select using (true);
create policy rv_fleet_ships_read  on public.rv_fleet_ships  for select using (true);
create policy rv_fleet_daily_read  on public.rv_fleet_daily  for select using (true);
create policy rv_fleet_passes_read on public.rv_fleet_passes for select using (true);
create policy rv_fleet_checks_read on public.rv_fleet_checks for select using (true);
