-- OilRadar · STS (перевалка с борта на борт) в иранских водах. Таблицы навыка oilradar-sts (код: scripts/sts/). Схема как у рейдов и причалов.
-- Выполнить ОДИН раз в Supabase → SQL Editor, тремя частями по порядку. Существующие таблицы не трогает.
-- Зоны: kharg, assaluyeh, lavan, sirri, qeshm, bandar_abbas (рейд Ларак–Ормуз–Бандар-Аббас), jask, chabahar, gwatr (залив Гватр, иранская часть).
-- GitHub (pipeline.yml, шаг sts) пишет сюда сам (ключом сервиса) со статусом 'auto'. После проверки аналитиком статус 'approved'
-- (ничего не меняется) или 'corrected' (пары перезаписаны, прежняя версия — CSV в scripts/backups/sts/).

-- ===== ЧАСТЬ 1. Таблицы =====
create table if not exists public.rv_sts_obs (
  obs_id          text primary key,                 -- bandar_abbas_2026-11-28_s2_0703 (зона_дата_датчик_ЧЧММ UTC)
  zone            text not null,
  date            date not null,
  time_utc        text,
  sensor          text not null check (sensor in ('s1','s2')),   -- s1 радар, s2 оптика
  orbit           int,
  platform        text,
  scenes          text[],
  coverage        real,                             -- доля зоны со снимком
  clear_frac      real,                             -- доля чистой воды (оптика)
  n_ships         int,                              -- судов от 150 м в зоне
  n_pairs         int,                              -- кандидатов STS (два корпуса бок о бок), без облачных
  n_pairs_cloud   int default 0,                    -- кандидатов рядом с кучевыми облаками (скорее всего ложные)
  n_new           int,                              -- пар, которых не было на прошлом снимке зоны
  status          text not null default 'auto' check (status in ('auto','approved','corrected')),
  detector        text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  reviewed_at     timestamptz,
  review_line     text
);
create index if not exists rv_sts_obs_zone_date on public.rv_sts_obs (zone, date);
create index if not exists rv_sts_obs_status on public.rv_sts_obs (status);

create table if not exists public.rv_sts_pairs (
  obs_id       text not null references public.rv_sts_obs(obs_id) on delete cascade,
  n            int  not null,                       -- номер пары на снимке
  lat          double precision,
  lon          double precision,
  length_m     int,                                 -- длина пятна (длиннее из двух корпусов), округлено вверх до 10 м
  width_m      int,                                 -- ширина пятна (два корпуса вместе)
  cloud_near   boolean not null default false,      -- рядом кучевые облака
  event_id     text,                                -- одно событие = та же точка (до 700 м) на соседних снимках: zone_ДАТА-НАЧАЛА_lat_lon
  state        text,                                -- новая | продолжается | добавлено
  since        date,                                -- первый снимок события
  source       text not null default 'auto' check (source in ('auto','added')),
  decision     text not null default 'auto' check (decision in ('auto','sts','not_sts','unsure','added')),
  primary key (obs_id, n)
);
create index if not exists rv_sts_pairs_event on public.rv_sts_pairs (event_id);

-- ===== ЧАСТЬ 2. Доступ: чтение для сайта, запись только ключом сервиса =====
alter table public.rv_sts_obs   enable row level security;
alter table public.rv_sts_pairs enable row level security;
drop policy if exists rv_sts_obs_read   on public.rv_sts_obs;
drop policy if exists rv_sts_pairs_read on public.rv_sts_pairs;
create policy rv_sts_obs_read   on public.rv_sts_obs   for select using (true);
create policy rv_sts_pairs_read on public.rv_sts_pairs for select using (true);

-- ===== ЧАСТЬ 3. Представления для сайта =====
-- Одно число на зону и день: проверенное наблюдение важнее автоматического, затем оптика, затем самое позднее.
create or replace view public.rv_sts_daily as
select distinct on (zone, date)
       zone, date, time_utc, sensor, clear_frac, n_ships, n_pairs, n_pairs_cloud, n_new, status, obs_id
from public.rv_sts_obs
order by zone, date, (status <> 'auto') desc, (sensor = 's2') desc, time_utc desc;

-- События STS: одна строка на событие. confirmed = аналитик отметил «STS» хотя бы на одном снимке; rejected = на всех «не STS».
create or replace view public.rv_sts_events as
select p.event_id,
       min(o.zone)                                         as zone,
       min(o.date)                                         as first_seen,
       max(o.date)                                         as last_seen,
       count(*)                                            as n_scenes,
       avg(p.lat)                                          as lat,
       avg(p.lon)                                          as lon,
       max(p.length_m)                                     as length_m,
       max(p.width_m)                                      as width_m,
       bool_or(p.decision in ('sts','added'))              as confirmed,
       bool_and(p.decision = 'not_sts')                    as rejected,
       bool_and(p.cloud_near)                              as cloud_only
from public.rv_sts_pairs p join public.rv_sts_obs o using (obs_id)
where p.event_id is not null
group by p.event_id;

grant select on public.rv_sts_daily, public.rv_sts_events to anon, authenticated;
