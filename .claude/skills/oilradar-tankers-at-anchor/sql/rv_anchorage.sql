-- OilRadar · рейды. Таблицы навыка oilradar-tankers-at-anchor (код: scripts/anchorage/).
-- Выполнить ОДИН раз в Supabase → SQL Editor. Старые таблицы не трогает.
-- GitHub (pipeline.yml, шаг anchorage) пишет сюда сам (ключом сервиса) со статусом 'auto'. После проверки аналитиком статус становится
-- 'approved' (числа не меняются) или 'corrected' (строки перезаписаны, прежняя версия — CSV в scripts/backups/anchorage/).

create table if not exists public.rv_anchorage_obs (
  obs_id          text primary key,                 -- kharg_2026-12-05_s1_0238 (порт_дата_датчик_ЧЧММ UTC)
  port            text not null,                    -- kharg | bandar_abbas | jask | chabahar
  date            date not null,
  time_utc        text,                             -- '02:38'
  sensor          text not null check (sensor in ('s1','s2')),   -- s1 радар, s2 оптика
  orbit           int,
  platform        text,
  scenes          text[],
  coverage        real,                             -- доля полигона, покрытая снимком
  clear_frac      real,                             -- доля воды без облаков (оптика)
  n_total         int,                              -- танкеров от 220 м (STS-пара = 2)
  n_vlcc          int,                              -- от 300 м
  n_suez          int,                              -- 260–290 м
  n_afra          int,                              -- 240–250 м
  n_pmax          int,                              -- 220–230 м
  n_unknown       int default 0,                    -- добавлены аналитиком без класса
  n_sts_pairs     int default 0,                    -- пары борт к борту, отмеченные аналитиком
  n_new           int,                              -- не было на прошлом снимке
  n_gone          int,                              -- были на прошлом снимке, сейчас нет
  n_stay          int,                              -- стоят на том же месте
  n_long          int,                              -- стоят 4 недели и дольше
  med_dwell_days  int,                              -- медиана: сколько дней стоят
  n_db_frame      int,                              -- те же танкеры внутри рамки старой базы (для сверки)
  prev_obs        text,
  status          text not null default 'auto' check (status in ('auto','approved','corrected')),
  detector        text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  reviewed_at     timestamptz,
  review_line     text                              -- строка OK/FIX аналитика
);
create index if not exists rv_anchorage_obs_port_date on public.rv_anchorage_obs (port, date);
create index if not exists rv_anchorage_obs_status on public.rv_anchorage_obs (status);

create table if not exists public.rv_anchorage_ships (
  obs_id       text not null references public.rv_anchorage_obs(obs_id) on delete cascade,
  n            int  not null,                       -- номер танкера в файле проверки
  lat          double precision,
  lon          double precision,
  length_m     int,                                 -- длина, округлённая вверх до 10 м
  length_raw_m int,                                 -- измеренная длина (радар — после поправки)
  width_m      int,
  cls          text,                                -- VLCC | SUEZ | AFRA | PMAX | STS | UNK
  auto_cls     text,                                -- что сказал скрипт
  state        text,                                -- стоит | новый | нет предыдущего снимка | добавлено
  since        date,                                -- с какой даты место непрерывно занято (оценка по снимкам)
  dwell_days   int,                                 -- сколько дней стоит
  since_first  boolean,                             -- занято с начала данных: стоит не меньше dwell_days
  in_db_frame  boolean,
  counted      boolean not null default true,
  source       text not null default 'auto' check (source in ('auto','added')),
  decision     text not null default 'auto' check (decision in ('auto','ok','rejected','corrected','added')),
  primary key (obs_id, n)
);

-- Чтение для всех (публичный ключ), запись только ключом сервиса (он обходит RLS).
alter table public.rv_anchorage_obs   enable row level security;
alter table public.rv_anchorage_ships enable row level security;
drop policy if exists rv_anchorage_obs_read   on public.rv_anchorage_obs;
drop policy if exists rv_anchorage_ships_read on public.rv_anchorage_ships;
create policy rv_anchorage_obs_read   on public.rv_anchorage_obs   for select using (true);
create policy rv_anchorage_ships_read on public.rv_anchorage_ships for select using (true);

-- Одно число на порт и день: проверенное наблюдение важнее автоматического, затем самое позднее.
create or replace view public.rv_anchorage_daily as
select distinct on (port, date)
       port, date, time_utc, sensor, n_total, n_vlcc, n_suez, n_afra, n_pmax, n_sts_pairs,
       n_new, n_gone, n_stay, n_long, med_dwell_days, status, obs_id
from public.rv_anchorage_obs
order by port, date, (status <> 'auto') desc, time_utc desc;
grant select on public.rv_anchorage_daily to anon, authenticated;
