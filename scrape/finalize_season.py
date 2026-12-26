#!/usr/bin/env python3
"""
finalize_season.py — one-off: pull the now-complete SlowPitchStats (SPS) box
scores for a season that's already LIVE in production (schedule/scores synced
from QuickScores, is_active=1, zero game_player_stats/season_batting), and
merge them in as a TARGETED INSERT against the existing production rows.

Unlike build_seed.py (full-rebuild -> seed.generated.sql, reassigns every PK),
this script never creates seasons/season_leagues/games/players rows — it
matches SPS data onto IDs that already exist in prod D1 and only inserts
game_player_stats + season_batting. Safe to run against a live site with
admin-added photos/bios/site_copy already in place.

Matching
--------
  game:   SPS (date, normalized opponent) -> prod games.id
          (date-only fallback when unique, to absorb name typos like
          "Battzers"/"Batzzers")
  player: SPS canonical name (from careerStats.php) -> prod players.id,
          exact name match.

Usage
-----
  scrape/.venv/bin/python3 scrape/finalize_season.py --sps-season 21416 \
      --sps-label "2026 Fall AHeights" --db-season-id 46 \
      --prod-games prod_games.json [--out seed/season_46_patch.sql] [--apply]

`--prod-games` is a JSON file: the raw `wrangler d1 execute ... --json`
output array for:
  SELECT g.id, g.date, g.opponent, g.our_score, g.opp_score
  FROM games g JOIN season_leagues sl ON g.season_league_id = sl.id
  WHERE sl.season_id = <db-season-id>;

`--apply` runs `wrangler d1 execute softball --remote --file=<out>` for you;
without it, the script only writes the SQL file for review.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_seed as bs  # noqa: E402

RAW_KEYS = bs.RAW_KEYS
MATCH_KEYS = bs.MATCH_KEYS


def norm_opp(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load_prod_games(path):
    with open(path) as f:
        txt = f.read()
    m = re.search(r"\[.*\]", txt, re.S)
    data = json.loads(m.group(0))
    return data[0]["results"]


def match_games(sps_games, prod_rows):
    by_key = defaultdict(list)
    by_date = defaultdict(list)
    for r in prod_rows:
        by_key[(r["date"], norm_opp(r["opponent"]))].append(r)
        by_date[r["date"]].append(r)

    mapping = {}  # sps gameID -> prod game id
    problems = []
    for g in sps_games:
        key = (g["date"], norm_opp(g["opponent"]))
        cands = by_key.get(key, [])
        if len(cands) == 1:
            mapping[g["gameID"]] = cands[0]["id"]
            continue
        # fallback: unique by date alone
        dcands = by_date.get(g["date"], [])
        if len(dcands) == 1:
            mapping[g["gameID"]] = dcands[0]["id"]
            continue
        problems.append((g, cands, dcands))
    return mapping, problems


def match_players(canon_lines, name_of_uid, prod_players):
    """canon_lines: {uid: counts} for this season. prod_players: [(id,name)].
    Returns {uid: prod_player_id}, list of unmatched uids."""
    id_by_name = {name: pid for pid, name in prod_players}
    mapping, unmatched = {}, []
    for uid in canon_lines:
        name = name_of_uid.get(uid)
        pid = id_by_name.get(name)
        if pid is None:
            unmatched.append((uid, name))
        else:
            mapping[uid] = pid
    return mapping, unmatched


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sps-season", type=int, required=True)
    ap.add_argument("--sps-label", required=True, help="the real dated label on SPS, e.g. '2026 Fall AHeights'")
    ap.add_argument("--db-season-id", type=int, required=True)
    ap.add_argument("--prod-games", required=True)
    ap.add_argument("--prod-players", required=True, help="JSON file: wrangler output of SELECT id,name FROM players")
    ap.add_argument("--out", default=os.path.join(ROOT, "seed", "season_patch.sql"))
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    sid = args.sps_season
    label_to_sid = {args.sps_label: sid}

    print(f"Scraping schedule for SPS season {sid}...")
    rec, games = bs.scrape_schedule(sid)
    print(f"  {len(games)} games, record {rec}")

    print("Scraping box scores...")
    boxes = {}
    for g in games:
        if g["gameID"]:
            boxes[g["gameID"]] = bs.scrape_box(sid, g["gameID"])

    print("Scraping canonical roster + careerStats season line...")
    players, _career = bs.scrape_roster()
    name_of_uid = {uid: name for name, uid in players}
    canon = {}
    for i, (name, uid) in enumerate(players, 1):
        lines = bs.scrape_careerstats(uid, label_to_sid)
        if sid in lines:
            canon[uid] = lines[sid]
    print(f"  {len(canon)} players have a {args.sps_label!r} line")

    # identity matching: box pid -> canonical uid, by stat-tuple within this season
    box_sum = defaultdict(lambda: {k: 0 for k in RAW_KEYS})
    box_name = {}
    for gid, rows in boxes.items():
        for pid, name, c in rows:
            for k in RAW_KEYS:
                box_sum[pid][k] += c[k]
            box_name[pid] = name
    canon_by_tuple = defaultdict(list)
    for uid, c in canon.items():
        canon_by_tuple[tuple(c[k] for k in MATCH_KEYS)].append(uid)
    used, pid_to_uid = set(), {}
    unmatched_box, tuple_collisions = [], []
    for pid, c in box_sum.items():
        key = tuple(c[k] for k in MATCH_KEYS)
        cands = [u for u in canon_by_tuple.get(key, []) if u not in used]
        if not cands:
            unmatched_box.append((box_name.get(pid), key))
            continue
        uid = cands[0]
        if len(cands) > 1:
            bn = (box_name.get(pid) or "").lower()
            exact = [u for u in cands if name_of_uid.get(u, "").lower() == bn]
            if exact:
                uid = exact[0]
            else:
                tuple_collisions.append((box_name.get(pid), key))
        used.add(uid)
        pid_to_uid[pid] = uid

    print(f"  unmatched box lines (guest/one-off, no careerStats entry): {len(unmatched_box)}")
    for n, k in unmatched_box:
        print(f"     {n} {k}")
    print(f"  tuple collisions: {len(tuple_collisions)}")

    # reconcile: game-box sums per uid == canon season line, for matched uids
    gps_season = defaultdict(lambda: {k: 0 for k in RAW_KEYS})
    for gid, rows in boxes.items():
        for pid, name, c in rows:
            uid = pid_to_uid.get(pid)
            if uid is None:
                continue
            for k in RAW_KEYS:
                gps_season[uid][k] += c[k]
            gps_season[uid]["gp"] += 1
    mismatches = 0
    for uid, c in canon.items():
        g = gps_season.get(uid)
        if g is None or any(g[k] != c[k] for k in MATCH_KEYS):
            mismatches += 1
            print(f"  MISMATCH {name_of_uid.get(uid)}: box={g} canon={c}")
    print(f"\nVERIFY game->season mismatches: {mismatches}")
    if mismatches:
        print("ABORT: fix mismatches before emitting SQL.")
        return 1

    # match games + players onto existing prod rows
    prod_games = load_prod_games(args.prod_games)
    game_map, game_problems = match_games(games, prod_games)
    if game_problems:
        print(f"\n{len(game_problems)} unmatched games:")
        for g, cands, dcands in game_problems:
            print(f"   {g['date']} vs {g['opponent']}  key-cands={cands}  date-cands={dcands}")
        print("ABORT: resolve game matching before emitting SQL.")
        return 1
    print(f"\nMatched {len(game_map)}/{len(games)} games to existing prod rows.")

    prod_players = [(r["id"], r["name"]) for r in json.loads(
        re.search(r"\[.*\]", open(args.prod_players).read(), re.S).group(0))[0]["results"]]
    player_map, unmatched_players = match_players(canon, name_of_uid, prod_players)
    if unmatched_players:
        print(f"\n{len(unmatched_players)} canonical players with no exact-name prod match:")
        for uid, name in unmatched_players:
            print(f"   {name}")
        print("ABORT: resolve player matching before emitting SQL.")
        return 1
    print(f"Matched {len(player_map)}/{len(canon)} players to existing prod rows.")

    # emit SQL
    gps_rows, sb_rows = [], []
    for gid, rows in boxes.items():
        prod_gid = game_map.get(gid)
        if prod_gid is None:
            continue
        for pid, name, c in rows:
            uid = pid_to_uid.get(pid)
            if uid is None:
                continue
            ppk = player_map.get(uid)
            if ppk is None:
                continue
            vals = [prod_gid, ppk, 1] + [c[k] for k in RAW_KEYS[1:]]
            gps_rows.append("(" + ", ".join(str(v) for v in vals) + ")")
    for uid, c in canon.items():
        ppk = player_map.get(uid)
        vals = [args.db_season_id, ppk] + [c[k] for k in RAW_KEYS]
        sb_rows.append("(" + ", ".join(str(v) for v in vals) + ")")

    lines = [
        f"-- Generated by scrape/finalize_season.py for SPS season {sid} -> db season {args.db_season_id}.",
        f"-- {len(gps_rows)} game_player_stats, {len(sb_rows)} season_batting. INSERT-only, no PK reassignment.",
        "",
        f"INSERT INTO game_player_stats (game_id, player_id, gp, ab, r, h, b1, b2, b3, hr, bb, rbi, so, sac, sb) VALUES",
        ",\n".join(gps_rows) + ";",
        "",
        f"INSERT INTO season_batting (season_id, player_id, gp, ab, r, h, b1, b2, b3, hr, bb, rbi, so, sac, sb) VALUES",
        ",\n".join(sb_rows) + ";",
        "",
    ]
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        f.write("\n".join(lines))
    print(f"\nWrote {args.out}  ({len(gps_rows)} game_player_stats, {len(sb_rows)} season_batting)")

    if args.apply:
        print(f"\nApplying to remote D1...")
        subprocess.run(["npx", "wrangler", "d1", "execute", "softball", "--remote", f"--file={args.out}"],
                        cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
