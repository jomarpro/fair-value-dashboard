# db/

Schema is the contract. All schema changes live here as numbered, append-only SQL files.

## Migration workflow

1. New migration = a new file in `migrations/`, named `NNNN_short_description.sql`. Numbers are zero-padded and monotonically increasing.
2. Apply explicitly to the dev Supabase project:
   ```bash
   psql "$DATABASE_URL" -f db/migrations/0001_init.sql
   ```
   Or paste the file into the Supabase SQL editor.
3. Never edit a migration that has been merged to `main`. Roll forward with a new file instead.
4. Both Python and TypeScript types are generated **from** these files — never define tables in two places.

## Files

- `migrations/` — append-only SQL, applied in order.
- `seed.sql` — sample data for local dev (one pair, ~100 fake prices, a few indicator rows). Not applied in prod.
