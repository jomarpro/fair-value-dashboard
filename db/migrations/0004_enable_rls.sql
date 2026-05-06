-- 0004_enable_rls.sql
--
-- Enable Row-Level Security on every public table so the Supabase anon /
-- authenticated keys (exposed via PostgREST at the project URL) cannot read
-- or modify our data. With RLS enabled and zero policies, the default-deny
-- behavior applies to non-superuser roles.
--
-- Why now: Supabase flags any public table without RLS as
-- "anyone with your project URL can read, edit, and delete all data."
-- That's accurate as long as PostgREST is enabled — which it is by default.
--
-- Why no policies: per CLAUDE.md, v1 is not multi-tenant and does not use
-- the Supabase JS client / anon key. The data plane (Python scrapers,
-- Next.js server components, FastAPI) connects via DATABASE_URL as the
-- pooled `postgres` role, which BYPASSES RLS — so this change is invisible
-- to our app while closing PostgREST off entirely. If we later want a
-- public read-only API via the anon key, add explicit SELECT policies in
-- a follow-up migration.

begin;

alter table fx_pairs            enable row level security;
alter table indicators          enable row level security;
alter table prices              enable row level security;
alter table macro_indicators    enable row level security;
alter table fx_fair_value_fits  enable row level security;
alter table model_explanations  enable row level security;
alter table analysis_cache      enable row level security;
alter table live_fx_quotes      enable row level security;
alter table scraper_runs        enable row level security;
alter table schema_migrations   enable row level security;

commit;
