# Build Sheet — Big Dog Gotta Eat Softball site

Updated 2026-12-26. **Status: LIVE in production. All core features shipped.**
This is the context-restart sheet — read it, then continue from "Resume here".

## Live / repo

- **Production:** https://big-dog-softball.pages.dev  (Cloudflare Pages, $0/yr)
- **Repo:** https://github.com/vankleekkw/big-dog-softball  (public, branch `main`)
- **Local:** `/Users/VanKleek/GitHub/softball-stats`
- **Original plan:** `/Users/VanKleek/.claude/plans/effervescent-gliding-pancake.md`
- **Site-copy plan:** `.claude/plans/site-copy-editor.md` (built, shipped)

## Cloudflare resources (under Kris's account)

- **D1:** database `softball`, id `3aa14288-4c12-4734-a51e-ffd006f8e600` (in `wrangler.toml`). Fully loaded.
- **Pages project:** `big-dog-softball` (production branch `main`).
- **Access (admin auth):** team `bigdogsoftball.cloudflareaccess.com`, app "Big Dog Admin"
  protects `/admin*` + `/api/admin*`, policy "Allowed Admins" (email allowlist + OTP).
  `ACCESS_TEAM_DOMAIN` + `ACCESS_AUD` set in `wrangler.toml [vars]`. Admin fails closed.
  Add/remove admins = edit the policy emails. (GitHub-login works only if that account's
  email is in the policy + GitHub added as an IdP.)
- **R2:** NOT enabled (account activation needed). `[[r2_buckets]]` is commented out in
  `wrangler.toml`; admin photo-upload is off until enabled.
- **wrangler is CLI-authed**, under Kris's account.

## Deploy / operate (common tasks)

- **Redeploy** (after any code/asset change): `npx wrangler pages deploy public --project-name=big-dog-softball --branch=main`
  (GitHub push-to-deploy is NOT wired; connect in the Pages dashboard if wanted.)
- **Remote DB query/exec:** `npx wrangler d1 execute softball --remote --command "…"` (or `--file=…`).
  Local uses `--local` but the local DB is keyed to the (now real) database_id and is empty;
  re-init with `npm run db:init:local && db:seed:local` if you want local dev again.
- **Current-season games** come from the admin **Sync Now** (QuickScores), NOT the seed.
  Sync preserves `photo_url`/`photo_caption` (it doesn't update those columns).
- **Bump `public/sw.js` CACHE** (currently `bigdog-v11`) on shell/JS changes so clients refresh
  (strategy is network-first for the shell, so this matters less than it used to, but still
  bump it on every deploy that touches `public/js/**` or `public/css/**`). **This one is easy
  to forget and silently ships stale JS** — missed it once this session (2026-12-26, the
  Players page "Other Players" section), deployed fine but the browser kept serving the old
  cached `players.js` until the SW was unregistered. If a just-deployed JS/CSS change doesn't
  show up when checking live, suspect this FIRST before assuming the deploy or the code is
  wrong — verify via `curl` on the raw JS file (bypasses the browser's SW/cache) to confirm
  what's actually on the server before concluding anything's broken.
- **Preview before promoting:** `wrangler pages deploy public --branch=<name>` deploys to
  `<name>.big-dog-softball.pages.dev` without touching production. Used this session for
  `site-copy-preview`, `mobile-tables-preview`, `hof-preview` before merging to `main`.

## Data model / migration

- **Closing out a finished season** (new pattern, 2026-12-26): when a season that's
  LIVE in production (schedule/scores synced from QuickScores, `is_active=1`, but zero
  `game_player_stats`/`season_batting`) finishes and SPS finally has its box scores
  entered, run `scrape/finalize_season.py` — NOT `build_seed.py`. `build_seed.py` is a
  full-rebuild tool (reassigns every PK) for `seed/seed.generated.sql`; running it
  against prod would renumber/clobber live admin data (photos, bios, site_copy).
  `finalize_season.py` instead matches SPS data onto **existing** prod `games.id`/
  `players.id` (by `(date, normalized opponent)` and exact name respectively) and only
  INSERTs `game_player_stats`/`season_batting` — see its docstring for usage. Also
  **purge `scrape/httpcache.db` rows for that player's `careerStats.php` URL** before
  running — the cache holds a stale mid-season snapshot from whenever the roster was
  last scraped, so `careerStats.php` undercounts until purged and refetched.
  **Leave `is_active=1` on the closed season** until a new one actually starts on
  SPS — the homepage recap (record, playoff badge, last game, highlight photo) is
  driven off whichever season has `is_active=1`, so flipping it off between seasons
  loses that recap and falls back to a generic "no active season" state. (Got this
  wrong once this session — flipped it to 0 right after closing season 46, then
  reverted. The intent of `is_active` here is "season to feature on the homepage,"
  not strictly "currently in progress.") Move it to the new season (via admin
  **Set Active**, or `PATCH /api/admin/seasons/:id {is_active:true}`) once Kris
  creates next season's rows.
  2026 Fall Arlington Heights (season id 46) was the first season closed out this way.
  `seed/seed.generated.sql` was NOT regenerated to include it — the archive is one full
  season behind prod; a fresh local reseed will miss season 46 until `build_seed.py`'s
  nav/`ACTIVE_SEASON` handling is updated to absorb it (not yet done — see Resume here).
- **Player photos** (new, 2026-12-26): same no-R2 constraint as game/season photos —
  committed directly to `public/assets/photos/players/<slug>.jpg`, `players.photo_url`
  set to `/assets/photos/players/<slug>.jpg` via a direct D1 `UPDATE` (no admin upload
  UI yet). **Don't just copy the raw source photo** — a wide/landscape or off-center
  source relies on the avatar's `object-fit:cover` CSS to center-crop, which usually
  frames it badly (cuts off the face, or centers on empty background). Pre-crop to a
  **square** crop focused on the face — `scrape/.venv/bin/pip install pillow`
  (not installed by default) then PIL `Image.crop((l,t,r,b))` + `.resize((600,600))`,
  visually check the crop (`Read` the temp file) before committing. **Crop square
  (roughly 1:1), not a tall full-body rectangle** — a tall crop still gets
  center-cropped by the square avatar box, which chops off the head/feet and leaves
  just the midsection (hit this with Kris VanKleek's action-shot crop; had to redo as
  a square bust crop). For an action/candid photo (not a posed portrait), the subject
  may be head-down/profile — that's the real photo, not a bad crop; say so rather
  than pretending a frontal face is available. Also **sanitize the source filename**
  before committing if it references another team/rival by name (e.g. a file named
  after an opposing team) — rename to `<slug>.jpg`, never carry the original name
  into the repo. Nick Kemnitz (116), Steve Titus (146), Kris VanKleek (84) done this way.
- **Season team photos**: `seasons.photo_url`, one photo per season row — committed to
  `public/assets/photos/<slug>.jpg` (flat, not in a subfolder — matches existing
  historical photos), set via direct D1 `UPDATE seasons SET photo_url=... WHERE id=...`.
  Figure out which season a dated photo belongs to by checking the games date range
  for candidate seasons (`SELECT min(date),max(date) FROM games ... GROUP BY season_id`)
  — don't guess from the season name alone. If a season isn't split into separate
  per-night `season_leagues` rows (check first), there's only one photo slot for the
  whole season; ask before overwriting an existing one. Source photos are often
  **upside-down or need EXIF correction** — always view the raw source first
  (`Read` the file) before cropping; `PIL.ImageOps.exif_transpose()` handles the
  common case (don't ALSO manually rotate on top of it — that re-flips a
  correctly-oriented EXIF-transposed image back to wrong, learned this the hard way).
  2010 Chicagoland (id 5), 2012 Summer Buffalo Grove (11), 2015 Fall Chicagoland (20),
  2022 Summer Arlington Heights (36) got season photos; the 2017 AHeights Tournament
  champions game photo (`games.photo_url`, game id 99, under the Tournaments
  pseudo-season) was replaced with a higher-res version — same file path, no DB change
  needed when just upgrading image quality in place.
- `scrape/build_seed.py` → `seed/seed.generated.sql` (committed archive). This file is the
  **source of truth for a fresh local re-seed** — keep it in sync with any structural change
  made directly against remote D1 (seasons/leagues/games reshuffling, not just row edits).
  This session required full block regeneration after a multi-step reorg; see gotcha below.
- **Playoffs** parsed from the QuickScores `TournamentBracket` HTML
  (`functions/_lib/quickscores.js parseBracket`). Round names derived from bracket game
  number. Per-league `season_leagues.playoff_result`; `games.is_playoff`; regular record
  excludes playoffs.
- **site_copy table** (new): admin-editable header brand, footer tagline, Home/History/HOF
  blurbs. `GET /api/site-copy` (public map), `GET`/`PATCH /api/admin/site-copy[/:key]`.
  Shared fetch cached via `common.js getSiteCopy()`.
- **Pseudo-seasons**: `Tournaments` (id 10) and `Preseason` (id 15) are multi-event/multi-year
  buckets, not real seasons — each `season_leagues` row under them is one real event/year.
  Identified by `sort_order <= 0` (Tournaments=0, Preseason=-1); both sort below every real
  season on History. `getAllSeasonBattingWithPlayers(db, { realSeasonsOnly: true })` uses this
  same `sort_order > 0` rule to exclude them from single-season leaderboards.
- **Game photos:** `games.photo_url`/`photo_caption` (gallery on season page, playoff games
  only) + `seasons.photo_url` (single team photo, any season). Admin **Site Copy** tab does
  NOT cover these — photos are set via the admin **Games** editor (photo_url/caption fields)
  or `seasons` editor; no file upload yet (needs R2).

## Watch out for

- **`season_batting.season_id` is `ON DELETE CASCADE`.** Deleting a `seasons` row silently
  wipes that player's career batting lines for it. This bit us this session: merging seasons
  deleted the old season rows before checking for season_batting dependents, cascade-wiped 109
  rows, caught and recovered (summed into the survivor seasons, verified against the pre-merge
  seed snapshot). **Before deleting any `seasons` row going forward: check `season_batting`,
  `season_leagues`, and `games` for rows pointing at it first**, reassign/merge them, *then*
  delete.
- **D1 bound-parameter limit (~100).** `getPlayersByIds`'s `IN (...)` pattern breaks once the
  id list crosses ~100 (hit this with 161 players). For whole-table-ish scans, just fetch the
  full table instead of filtering by id list — see `getAllSeasonBattingWithPlayers`.
- **`.gitignore` had `Photos/` unanchored**, which on macOS's case-insensitive filesystem also
  matched `public/assets/photos/` — every site photo (including ones already live) had never
  actually been committed to git. Fixed by anchoring to `/Photos/`. If photos ever seem to
  "disappear" after a clone, check this isn't recurring with a new path.
- Service worker is network-first for the shell (not cache-first), so a stale SW is rarely the
  actual cause of "my change isn't showing" — check the deploy actually went to `main` first.

## Resume here (open / optional — none blocking)

- **`seed/seed.generated.sql` archive sync for season 46** — the production patch
  landed (see "Closing out a finished season" above) but the committed seed archive
  still excludes season 21416/46 (it's still SPS's `ACTIVE_SEASON` hard-exclusion in
  `build_seed.py`). To bring the archive current: migrate 21416 out of
  `ACTIVE_SEASON` into `QS_SEASON_LEAGUES` (same pattern as 21182/21002/20926), fix
  `scrape_nav()`'s dedup to prefer the real dated label ("2026 Fall AHeights") over
  the generic "Schedule and Results" alias when a season has both, and empty out
  `ACTIVE_SEASON` (no new current season exists on SPS yet — wire the next one up
  when Kris starts Spring/Summer 2027). Lower-stakes than the prod patch since it
  only touches the archive file, not live data. Plan: `.claude/plans/finalize-2026-fall-season.md`.

- **Spine flame graphic** — removed (looked bad). Kris to supply a tribal-flame asset → drop
  in `public/assets/` and wire via `body::before/::after` in `styles.css`.
- **R2** — enable in dashboard → `wrangler r2 bucket create big-dog-assets` → uncomment the
  `[[r2_buckets]]` block → redeploy, for admin photo uploads (would upgrade Site Copy /
  player / season photo fields from URL-paste to real upload).
- **GitHub push-to-deploy** — connect the repo in the Pages dashboard (needs Kris to click
  through the GitHub App OAuth consent himself).
- **Player bios/photos** — main-player bio cards still mostly empty; fill via admin
  (`is_main_player` toggle).
- **Tournament/Preseason sub-league names** — 7 of 8 Tournaments entries and 6 of 7 Preseason
  entries got placeholder date-based labels (e.g. "2016 Tournament (Jul)") since Kris didn't
  have the real event names handy. Rename anytime via admin → Seasons & Leagues → select
  Tournaments/Preseason.
- **More QuickScores seasons** — Kris can hand (season → night → LeagueID); add to
  `QS_SEASON_LEAGUES` in `scrape/build_seed.py`.

## Features shipped (for orientation)

Home (hero + record + champion badge + highlight photo + recent/upcoming + Who-We-Are blurb),
History (card list, chronological, Tournaments/Preseason pinned at the bottom), Hall of Fame
(career record book: Hits/2B/3B/HR/OBP/SLG + Single-Season Leaders top-5 + Dubious Honors),
Schedule + Team Stats (season picker incl. Career; mobile-friendly column order), Players
(bio-card players only), player career pages, Season detail (games + photo gallery + per-league
playoff finishes, grouped sub-events for Tournaments/Preseason). Compact top-right dropdown nav.
Mobile-first responsive (History cards, Schedule/Season horizontal-scroll tables reordered for
small screens). PWA installable. Admin: players/rosters/seasons+leagues/games (incl. photo
fields)/game-stats/site-copy + Sync Now + season snapshot.
