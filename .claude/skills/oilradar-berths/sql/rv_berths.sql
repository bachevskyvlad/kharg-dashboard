-- OilRadar · причалы и буи. Таблицы навыка oilradar-berths (код: scripts/berths/). Та же схема, что у рейдов (rv_anchorage_*).
-- Выполнить ОДИН раз в Supabase → SQL Editor. Старую berth_occupancy не трогает.
-- 6 точек погрузки: Харг Sea Island, Харг East T-Head, Харг юго-восточный пирс, Лаван (нефтяной причал), Джаск (буй SPM), Асалуйе (буй SPM).
-- GitHub (pipeline.yml, шаг berths) пишет сюда сам (ключом сервиса) со статусом 'auto'. После проверки аналитиком статус становится
-- 'approved' (числа не меняются) или 'corrected' (строки перезаписаны, прежняя версия — CSV в scripts/backups/berths/).

create table if not exists public.rv_berth_obs (
  obs_id          text primary key,                 -- lavan_jetty_2026-11-28_s2_0703 (причал_дата_датчик_ЧЧММ UTC)
  berth           text not null,                    -- kharg_sea_island | kharg_east_t_head | kharg_southeast_pier | lavan_jetty | jask_spm | assaluyeh_spm
  site            text not null,                    -- kharg | lavan | jask | assaluyeh
  date            date not null,
  time_utc        text,
  sensor          text not null check (sensor in ('s1','s2')),   -- s1 радар, s2 оптика
  orbit           int,
  platform        text,
  scenes          text[],
  coverage        real,
  clear_frac      real,
  n_total         int,                              -- танкеров у причала от 150 м (STS-пара = 2)
  n_vlcc          int,                              -- от 300 м
  n_suez          int,                              -- 260–290 м
  n_afra          int,                              -- 240–250 м
  n_pmax          int,                              -- 220–230 м
  n_small         int,                              -- 150–210 м
  n_unknown       int default 0,
  n_sts_pairs     int default 0,
  n_new           int,                              -- не было на прошлом снимке (пришёл под погрузку)
  n_gone          int,                              -- был на прошлом снимке, сейчас нет (ушёл, погрузка закончена)
  n_stay          int,
  n_long          int,
  med_dwell_days  int,
  prev_obs        text,
  status          text not null default 'auto' check (status in ('auto','approved','corrected')),
  detector        text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  reviewed_at     timestamptz,
  review_line     text
);
create index if not exists rv_berth_obs_berth_date on public.rv_berth_obs (berth, date);
create index if not exists rv_berth_obs_status on public.rv_berth_obs (status);

create table if not exists public.rv_berth_ships (
  obs_id       text not null references public.rv_berth_obs(obs_id) on delete cascade,
  n            int  not null,
  lat          double precision,
  lon          double precision,
  length_m     int,                                 -- длина, округлённая вверх до 10 м
  length_raw_m int,
  width_m      int,
  cls          text,                                -- VLCC | SUEZ | AFRA | PMAX | SMALL | STS | UNK
  auto_cls     text,
  state        text,                                -- стоит | новый | нет предыдущего снимка | добавлено
  since        date,
  dwell_days   int,
  since_first  boolean,
  counted      boolean not null default true,
  source       text not null default 'auto' check (source in ('auto','added')),
  decision     text not null default 'auto' check (decision in ('auto','ok','rejected','corrected','added')),
  primary key (obs_id, n)
);

alter table public.rv_berth_obs   enable row level security;
alter table public.rv_berth_ships enable row level security;
drop policy if exists rv_berth_obs_read   on public.rv_berth_obs;
drop policy if exists rv_berth_ships_read on public.rv_berth_ships;
create policy rv_berth_obs_read   on public.rv_berth_obs   for select using (true);
create policy rv_berth_ships_read on public.rv_berth_ships for select using (true);

-- Одно число на причал и день: проверенное наблюдение важнее автоматического, затем самое позднее.
create or replace view public.rv_berth_daily as
select distinct on (berth, date)
       berth, site, date, time_utc, sensor, n_total, n_vlcc, n_suez, n_afra, n_pmax, n_small, n_sts_pairs,
       n_new, n_gone, n_stay, n_long, med_dwell_days, status, obs_id
from public.rv_berth_obs
order by berth, date, (status <> 'auto') desc, time_utc desc;
grant select on public.rv_berth_daily to anon, authenticated;
