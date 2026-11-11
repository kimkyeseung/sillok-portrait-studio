-- Sillok Portrait Studio — step 5 migration.
-- Applies to the sillok Supabase project (ffsmxhzsmgyesysfgsyc), PRODUCTION DB.
-- DO NOT APPLY WITHOUT EXPLICIT USER APPROVAL.
--
-- 1. New column on the existing `persons` table — the site uses this to show an
--    "AI illustration" label (spec requirement). Nullable-safe default, no backfill needed.
alter table persons
  add column if not exists is_ai_generated boolean not null default false;

-- 2. New metadata table — one row per generated-and-confirmed portrait.
create table if not exists portrait_generations (
  id               uuid primary key default gen_random_uuid(),
  person_id        uuid not null references persons(id) on delete cascade,
  model_id         text not null,              -- e.g. 'filipstrand/Z-Image-Turbo-mflux-4bit'
  prompt           text not null,
  negative_prompt  text,
  seed             bigint not null,
  steps            int not null,
  width            int not null,
  height           int not null,
  style_preset     text not null,              -- 'joseon_portrait' | 'editorial'
  is_confirmed     boolean not null default false,
  storage_path     text,                       -- bucket-relative path of the full-size image
  created_at       timestamptz not null default now()
);

create index if not exists portrait_generations_person_id_idx on portrait_generations (person_id);

-- No RLS policy added here, matching `persons`/`nodes` convention (see plan doc section 1):
-- this app only ever writes via the service-role key, same as sillok's own server code.
