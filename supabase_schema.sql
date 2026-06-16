-- Tabel voor de Cookidoo Converter-bibliotheek (Fase 3).
-- Voer dit uit in de Supabase SQL Editor (project -> SQL Editor -> New query).

create table if not exists recipes (
    id            uuid primary key default gen_random_uuid(),
    recipe_name   text not null,
    category      text,
    tm_models     jsonb default '["TM7"]'::jsonb,   -- bv. ["TM7","TM6"]
    prep_time     text,
    total_time    text,
    servings      text,
    ingredients   jsonb default '[]'::jsonb,         -- [{name, prep_note, quantity}, ...]
    steps         jsonb default '[]'::jsonb,         -- ["stap 1 ...", "stap 2 ..."]
    tips          jsonb default '[]'::jsonb,         -- ["tip 1", "tip 2"]
    source        text,                              -- URL, "foto-upload" of "ingetypt"
    formatted_text text,                             -- volledige Cookidoo-opmaak (markdown)
    created_at    timestamptz default now()          -- datum toegevoegd
);

-- De app gebruikt standaard de anon key. Als je Row Level Security aanzet,
-- voeg dan policies toe die select/insert/delete toestaan voor jouw gebruik,
-- of gebruik (alleen lokaal/serverside) de service key in st.secrets.
