# Finalize 2026 Fall Arlington Heights season (close out season 46)

## Context

Season 46 ("2026 Fall Arlington Heights", SPS id 21416) has all 26 games already
live in production via QuickScores sync — schedule, scores, playoff results
(Wednesday Rec 3: Champions; Friday Rec: 2nd Place) are all `status='final'`.
But `game_player_stats` and `season_batting` are completely empty for this
season — QuickScores never had per-player box scores, only schedule/scores.

Kris confirmed SlowPitchStats (SPS) now has the remaining games' box scores
entered — SPS has effectively "closed out" the season: `careerStats.php` for
players now lists a real `Big Dog Gotta Eat/2026 Fall AHeights` line (same
shape as every historical season), confirmed live via curl. This is the first
time a season has made this live→historical transition since the site
launched (every prior season was already historical on SPS at build time).

## Approach

**Production patch (primary) — targeted INSERT, not a reseed.**
`scrape/build_seed.py`'s pipeline is a full-rebuild tool (reassigns every PK)
meant for `seed/seed.generated.sql`, the fresh-local-reseed archive — running
it against production would renumber/clobber live admin data (photos,
site_copy, bios). Instead: a standalone script reuses `build_seed.py`'s
scrape helpers (`scrape_schedule`, `scrape_box`, `scrape_careerstats`,
`scrape_roster`) to pull season 21416 only, runs the same
box-sum == careerStats-line identity matching + reconciliation the historical
pipeline already does, then matches results onto **existing** production rows:

- Game matching: SPS game → prod `games.id` by `(date, normalized opponent)`.
  Verified live: 25/26 match exactly; 1/26 ("Battzers" SPS vs "Batzzers" prod,
  2026-08-21) needs the date-only fallback (unique that date, safe).
- Player matching: SPS canonical name → prod `players.id` by exact name.
  Verified live: all 19 players with a 2026 Fall AHeights line match an
  existing prod player by exact name — no alias/fuzzy logic needed.
- 4 box-score names (Adam Boozer, Eric Abrahamson, Stewart Kerr, Theodore
  Barnaby) have no canonical `careerStats` entry at all — one-off guest subs,
  same documented "unmatched box line" category every historical season
  already has (README "Known residue"). Skipped, not attributed — matches
  existing pipeline behavior, not a bug to fix here.
- Emits **INSERT-only** SQL for `game_player_stats` (~190 rows, keyed to
  existing `games.id`/`players.id`) and `season_batting` (19 rows,
  `season_id=46`). Does **not** touch `players`, `seasons`, `season_leagues`,
  or `games` rows/ids.
- Verify reconciliation the same way historical seasons are verified
  (game-box sums per player == that player's `careerStats` season line) before
  emitting — must be 0 mismatches for the 19 matched players.
- Apply via `wrangler d1 execute softball --remote --file=...`.
- Flip `seasons.is_active` 46 → 0 (season's over; confirmed safe —
  `/api/overview` and `/api/schedule?season=active` both already handle
  "no active season" gracefully: homepage shows "Season's a wrap — see you
  next year", no active-season API 404s crash the page).

**Known discrepancy to flag, not auto-fix:** 2 of the 26 games have a score
mismatch between SPS and the already-live QuickScores-sourced score:
- 2026-08-26 vs RTMEC: SPS 7-11, prod 7-9
- 2026-08-28 vs Sons of Pitches: SPS 10-15, prod 13-15

These don't block the box-score merge (scores aren't touched), but I'll
surface them for Kris to say which source is right rather than silently
picking one.

**Archive sync (secondary, optional fast-follow)** — keep
`seed/seed.generated.sql` in sync so a future fresh local reseed reproduces
this state too: migrate season 21416 out of `ACTIVE_SEASON` into
`QS_SEASON_LEAGUES` (same pattern as 21182/21002/20926), fix `scrape_nav`'s
dedup to prefer the real dated label ("2026 Fall AHeights") over the generic
"Schedule and Results" alias when a season has both, and empty out
`ACTIVE_SEASON` (no new current season exists on SPS yet — Kris starts the
next one when Spring/Summer 2027 begins). This only touches the committed
archive file, not production, so it's lower-stakes — will do it after the
production patch lands, as a separate commit.

## Files

- New: `scrape/finalize_season.py` (or similar) — one-off script for the
  production patch, reusing `build_seed.py` helpers via import.
- `scrape/build_seed.py` — secondary archive-sync changes (nav dedup,
  `QS_SEASON_LEAGUES[21416]`, clear `ACTIVE_SEASON`).
- `seed/seed.generated.sql` — regenerated as part of the secondary step.
- No frontend/schema changes needed — confirmed existing API/UI already
  handles both "season has stats" and "no active season" correctly.

## Verification

- Reconciliation check in-script: 0 game→season mismatches across the 19
  matched players before emitting SQL.
- After remote apply: query `game_player_stats`/`season_batting` counts for
  season 46 (expect ~190 / 19), spot-check 1-2 players' totals against their
  SPS careerStats line.
- Load the live site: season page for 2026 Fall Arlington Heights shows box
  scores; a player who played this season shows updated career totals; HOF
  single-season leaders re-check (someone from this season may now qualify);
  homepage shows the "season's a wrap" state cleanly.

## Out of scope

- Not touching the 2-game score discrepancy (RTMEC, Sons of Pitches) — flag
  and let Kris decide.
- Not building any general "auto-detect season closed on SPS" automation —
  this is a one-off finalize, same as every other season boundary has been.
- Not setting up a new active/current season — none exists on SPS yet.

## Autonomy envelope

1. **Run without checking back:** scraping SPS (read-only), writing/running
   the one-off finalize script locally, the targeted `game_player_stats` /
   `season_batting` INSERTs + `is_active` flip against remote D1 (this is
   additive + a one-column flag flip on existing rows, not a destructive
   schema change), regenerating `seed/seed.generated.sql` for the secondary
   archive-sync step, committing on a branch.
2. **Hard stops:** none expected mid-run; if reconciliation isn't 0
   mismatches, or a game/player can't be matched cleanly, stop and report
   rather than guessing. The RTMEC/Sons-of-Pitches score discrepancy is
   surfaced for a decision, not a blocker. Pre-merge-to-main confirm still
   applies per the standard cycle (step 7).
3. **Cadence:** one summary when the patch is applied and verified live,
   not per sub-step.
