# Reading the save files directly

Since this version, Press Box reads OOTP's own save files (the `.dat` files inside `<save>.lg`) every time it
builds. You no longer have to turn on online league mode, or remember to dump or create reports, to keep a site
current: stats, game logs, scores, standings and news follow the save as you play.

One thing still needs OOTP's help: **a save's first build.** Press Box needs one set of HTML reports (Create Reports)
or one CSV/MS Access dump to learn the league's structure (leagues, divisions, parent clubs) and everything listed
under "What's still missing" below. After that, the save files keep it current.

## What it does

On every build (by hand or by the auto-updater), after the usual import from reports or dumps, Press Box:

1. **Reads the game date** from the header of `players.dat` (e.g. 19 July 2017).
2. **Reads every player** in `players.dat` (active) and `retired.dat` (retired), with names from `names.dat`:
   - team, organization, league, bats/throws, uniform number, age, height, weight, retired or not;
   - every season and career batting and pitching line (all years, all levels, by split);
   - this season's game logs (one line per player per game).
   Players the database doesn't have yet (new draftees, signings, created players) are added.
3. **Reads the schedule** for the season from `world.dat`: every game's id, league, home and away team, date,
   start time and attendance. Each played game's result (runs, hits, starters, winning/losing/save pitcher,
   innings) is put together from the players' game logs.
4. **Recomputes standings** (wins, losses, games, pct) from those games.
5. **Reads the news**: `messages.dat` (who and what each item is about, and when) and the text in the
   `messages/` folder (headline and body). Items the database doesn't have are added (saves built from a CSV or
   MS Access dump; see "What's still missing" for saves built from reports).
6. **Works out transactions.** The save files keep no transaction log, so Press Box compares every player's team
   and organization with the previous save (on a save's first run, OOTP's own `auto-save` copy, which holds the save
   before the current one). Each change becomes a line in OOTP's own wording: call-ups and options, promotions and
   demotions, trades (told from waiver claims by OOTP's news feed), releases, signings and retirements, plus the long
   injuries the news feed reports. A move happened between two saves, so it's shown as "sometime between July 14
   and July 16, from save"; once OOTP's next reports or dump list it, theirs is shown instead. Kept in
   `data/<save>/dat_moves.json`.
7. **Reads contracts and injuries** from each player's record: every year's salary, years, options, opt-outs,
   no-trade clauses and bonuses, extensions signed but not started, and the current injury with its days left.
   Checked against OOTP's CSV dump: years and salaries agree on 6,165 of 6,173 contracts, all 28 extensions match,
   and days left agree to the day for 479 of 547 injured players (most of the rest within a day). A contract that
   matches what the reports or dump already show is left alone, so a report-built save keeps its projected
   arbitration years.
8. **Writes All-Star coverage** from the news feed: the weekly fan-vote updates, the elected starters, the rosters
   (with your club's All-Stars in a piece of their own) and the Prospects Game rosters.
9. **Records what it read** (the files' modified time and the game date), so a build with nothing new skips this.

Then the site is built from the database as always. OOTP only writes the save files when the game is saved, so
the site is as current as your last save.

## How it works

The `.dat` files are OOTP's own binary format: little-endian, not compressed or encrypted, with no index. Press
Box finds each player record by its shape (a player id, first and last name ids that exist in `names.dat`, a birth
date whose year agrees with the stored age) and reads the fixed fields and the stat lists that follow. The format
is written up in [`pressbox/ootpdat/FORMAT.md`](pressbox/ootpdat/FORMAT.md); the code is in `pressbox/ootpdat/`:

| File | Reads |
|---|---|
| `players.py` | players.dat / retired.dat: bio fields, career stat lines and game logs; names.dat |
| `lines.py` | one batting or pitching line (each field is stored only when not zero, under a bitmask) |
| `teams.py` | teams.dat: team ids and names |
| `games.py` | world.dat: the schedule; results from the game logs |
| `messages.py` | messages.dat and the messages/ folder |
| `sync.py` | writes all of it into `data/<save>/league.db` |

**Safety checks.** A stat line is only accepted if it makes sense (a real team from `teams.dat`, a year no later
than the game's, hits ≤ at-bats ≤ plate appearances, pitchers with games when they have innings, and so on).
Past seasons are only replaced when the save files agree exactly with what the reports or dump already had for
them (same years, teams, levels, at-bats and innings); otherwise only the current season is taken from the save
files and older seasons stay as the reports or dump have them (about 200 early-1900s and Negro-league players in
Cubs Historical). The save files hold more than a site built from reports covers, so the extra is left out:
retired players the reports or dump never listed, stat lines and games for teams the site doesn't know, and stats
at levels it has none for (college and high school). This season's level for each line is taken from the team's
level. WAR already in the database is kept (matched by player, season, team and split). A game that already has a full box score from the
reports keeps it. If anything goes wrong reading the files, the build prints a warning and carries on with the
reports or dump alone.

**Checked against OOTP's own dump** (Cubs Historical, dump of 1 June 2017): all 8,831 active players' career
batting and pitching lines exact, 81,065 batting and 28,701 pitching game-log lines exact, all 13,084 scheduled
games match on id, teams, date, time and attendance, 99.7% of results exact, all 515 news items exact. The
fictional cubs save: 16,583 of 16,587 careers exact. On the Angels Rebuild save, a site built from the reports
plus the save files finds exactly the same 3,682 stories as one built from the reports alone.

**Turning it off.** It's on for every save. To turn it off for one save, add `"save_files": false` to
`data/<save>/press.json` (or to the main `press.json` for all saves), or build with `--no-save-files`.

**Speed.** Reading the save files adds about 15–50 seconds to a build, depending on the league's size (Cubs
Historical, with 26,000 active and retired players, takes about 50).

**Which OOTP wrote the save.** Every save file starts with `\0OOTP` and a version byte (26 for OOTP 26, 27 for
OOTP 27). Press Box reads that byte, so a save is treated by the version that last saved it, wherever its folder is.
A save carried over from OOTP 26 counts as an OOTP 27 save once OOTP 27 has saved it. The version is recorded in
the save's database and shown at the start of each build ("Save: CUBBIES (OOTP 27)").

**Statcast (OOTP 27 and later).** OOTP 27 tracks every ball in play's exit velocity (mph) and launch angle and
shows Statcast stats in the game. The dump doesn't include OOTP's computed values, so Press Box works them out the
same way from each plate appearance (`players_at_bat_batting_stats`):
- **Barrel%**: 98+ mph at the right launch angle (26–30 degrees at 98 mph, widening to 8–50 at 116+).
- **HardHit%**: 95+ mph. **EV**: average and maximum exit velocity.
- **xBA, xSLG, xwOBA**: each ball in play gets the league's results for balls hit at the same speed and angle.
  Strikeouts, walks and hit-by-pitches count as they happened.
- **xERA**: a pitcher's xwOBA against, turned into runs per nine innings.
- **FRV** (Fielding Run Value): OOTP's zone rating, arm and framing runs added up.

They replace the box-score estimates once a player has 15 balls in play. They appear on the stats page (with an
FRV table), on player pages and in the xStats column. Because the numbers are recomputed rather than read from
OOTP, they can differ a little from what OOTP's screens show. OOTP 26 dumps have the same columns but not on a
Statcast scale, so OOTP 26 saves keep the box-score xStats. The dump only holds the current season's plate
appearances, so each season's numbers are kept in `data/<save>/statcast_<year>.pkl` once worked out.

## What's still missing

Not decoded from the save files yet, so it still comes from the last reports or dump (and is only as current as
that):

1. **League structure**: leagues, sub-leagues, divisions, which division each team is in, parent clubs and levels.
   This is why a brand-new save still needs one Create Reports or dump to start.
2. **Positions and roles** (starter, reliever, closer; a player's main position).
3. **Injury names and roster status.** The save gives each injury as a code, so a new injury shows as "Injured"
   with its days out until OOTP's news or reports name it. Roster status (active, 40-man, which injured list) and
   service time aren't decoded.
4. **Contracts for players traded with money retained** (OOTP splits these between two clubs); they're kept as the
   reports or dump show them.
5. **Ratings and potential.** The save files hold true ratings; the reports show your scouts' view, so they can't
   be matched exactly.
6. **Exact transaction details**: the save-file moves are dated to the range between two saves, and can't tell an
   option from an outright assignment, a DFA from a release, or short injured-list stints (only the long injuries
   OOTP's news covers). The contract terms themselves are read (see above).
7. **Line scores and errors**: inning-by-inning scores, errors and play-by-play notes for games played since the
   last reports or dump. Those games show runs, hits and each player's line, but not the inning-by-inning
   score or the walk-off hitter.
8. **WAR**: OOTP doesn't store it; it computes it on the fly. It's kept from the last reports or dump.
9. **OOTP's news feed on report-built saves.** Saves built from Create Reports keep news in a different form;
   new items from the save files aren't added there yet (CSV and MS Access dump saves get them).
10. **Fielding stats**, awards, league history, the draft, coaches and finances.
11. **About 200 old retired players' careers** (early-1900s and Negro-league players in historical saves), kept
    from the reports or dump.
12. **Other OOTP versions.** OOTP 26 is checked in full. An OOTP 27 save (not yet played) reads the same way:
    the header layout, teams (27 leaves the logo file out for minor-league clubs), players, career stats, contracts,
    schedule and news. Its stats, injuries and transactions after games are played aren't checked yet.
