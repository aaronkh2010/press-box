# Press Box

A news site in the style of a major-league sports site, generated from your Out of the Park Baseball saves:
game recaps, box scores, beat-writer notebooks, power rankings, trade rumors, a free-agency tracker with
contract projections, prospect rankings and mock drafts, awards races, milestone watches, standings, stats, and a
page for every team and player. It updates itself after every sim day, and you can put it online for free.

Works with OOTP on **Windows** and **macOS** (Steam, the OOTP website and the Mac App Store versions).

**Built for OOTP 26.** Everything here was developed and tested against OOTP 26 saves. **OOTP 27** saves are found
and built the same way: its HTML reports use the same layout as 26's (wider tables, plus a batters-faced column in
box scores, which Press Box reads by column name), so they should work, but they haven't been tested with a real
OOTP 27 league yet. If something looks wrong with a 27 save, please open an issue. Older versions (OOTP 24, 25) may
work but aren't supported.

## Download and install

1. Download the zip for your computer from the [Releases page](../../releases/latest):
   - **Windows:** `PressBox-Windows.zip`
   - **Mac with Apple silicon** (M1 or newer): `PressBox-Mac-AppleSilicon.zip`
   - **Intel Mac:** `PressBox-Mac-Intel.zip`
2. Unzip it.
   - **Windows:** move the `Press Box` folder anywhere you like (Documents is fine) and double-click **Press Box.exe**.
     Windows may say "Windows protected your PC" because the app isn't signed: click **More info > Run anyway**.
   - **Mac:** drag **Press Box.app** into Applications and double-click it. The first time, macOS says it can't check
     the app for malicious software, because it isn't notarized by Apple: click **Done**, then open **System Settings >
     Privacy & Security**, scroll down and click **Open Anyway** next to Press Box (on older macOS, right-click the app
     and choose **Open**). If you play the Mac App Store version of OOTP, macOS also asks whether Press Box may access
     data from other apps: click **Allow**.
3. Your browser opens the Press Box dashboard. It lists every OOTP save on the computer.

Nothing else to install: no Python, no command line.

## First run: make your save's site

1. In OOTP, open a save and go to **Create Reports & FTP Upload**, then click **Create Reports**. You only do this once
   per save (and now and then afterward, see below).
2. Within a few minutes Press Box builds the site (or click **Build now** on the dashboard). The first build of a full
   MLB save takes 5 to 15 minutes, because it writes a recap of every game played so far and a page for every player.
3. Click **Open site**. Pick your favorite team on the dashboard: it gets the most coverage.

After that, keep Press Box running while you play. It reads the save's own files whenever OOTP saves, so stats, scores,
standings and news stay current with no online league mode needed (see [SAVE_FILES.md](SAVE_FILES.md)). Whenever you
press Create Reports again it also re-reads what the save files don't cover yet (trades, contracts, injuries,
ratings). Doing that once a game-week is plenty.
For contracts, ratings and draft coverage, also run OOTP's **MS Access data dump** (in the game's database tools) now
and then; Press Box picks it up on its own.

Press Box has no window of its own: it runs in the background and the dashboard is a page in your browser
(`http://localhost:8000/add.html`). Opening the app again just reopens the dashboard. To stop it, click **Quit Press
Box** at the top of the dashboard. Under **Settings** you can have it start when you log in.

## Put your site online

The dashboard can publish your sites to a free website on **GitHub Pages** (`https://<you>.github.io/<name>/`) and
keep it updated as you play. Setup takes about five minutes: see **[PUBLISHING.md](PUBLISHING.md)**.

## Settings

All on the dashboard:

- **Favorite team** for each save (or none, for league-wide coverage).
- **Article writing:** templates (free, offline; the default) or the Claude API (better prose; needs an Anthropic API
  key and costs a few cents per article; see "Optional: AI-written articles" below).
- **Extra OOTP folders**, if your saves live somewhere unusual.
- **Start at login**, so sites keep updating without you opening the app.
- **Skip** leaves a save out of updates; **Include** brings it back.

Press Box keeps its files in `%LOCALAPPDATA%\Press Box` on Windows and `~/Library/Application Support/Press Box` on a
Mac: settings (`press.json`), each save's database and article archive (`data/`), and the built sites (`sites/`). The
API key and GitHub token are kept separately in `secrets.json` there. Uninstalling is deleting the app and that folder.

## What's on the site

Articles are written from templates by default: free, offline, no API key. Each story kind has several phrasings,
and game recaps include OOTP's own game story when it wrote one.

The first build backfills the whole season (about 3,300 articles for a full MLB save): a recap of every regular
season and postseason game, trades, signings and extensions, awards and Players of the Week, injuries to key players,
roster moves, hitting streaks and milestones, managers hired, team focus changes, retirements, season reviews
for every club, player spotlights, league leaders and payroll rankings. Every article is kept in an archive, so the
site keeps growing as you sim. The News page opens on your favorite team's news (switch to "All teams" for
everything), filters by section, and sorts by newest, oldest or biggest stories. Each team also has its own news page.

## History

Press Box reads each player's career log from OOTP's player pages (awards, voting finishes, All-Star picks,
World Series titles, Triple Crowns) together with their year-by-year stats. From that it writes:

- **Award dynasties:** for example, a team that has won seven straight Cy Youngs, or a player with several MVPs.
- **Hall of Fame Watch:** active players ranked by career WAR, peak (best seven seasons), JAWS and hardware, with a
  projection forward. The top candidates, and your team's best cases, each get their own article.
- **Franchise histories** (your team, plus any club with multiple titles) and a list of World Series champions.

OOTP only exports pages for current players, so retired players' awards come only from the news wire (about the
last two seasons). Find all of it under **History** in the header.

## Analysis, not just numbers

Articles explain what happened, the way MLB.com features do:

- **Season reviews** cover what went right, what went wrong and what was under the hood: luck against run differential, one-run games, halves, streaks, home and road, and payroll efficiency. They add a "By the numbers" box with MLB ranks, a team MVP and an offseason outlook.
- **Power rankings** give each team a capsule naming who carried them, their real strength or weakness, and how their October went.
- **Spotlights, awards, injuries and rumors** add league ranks, career context (breakout or career high, compared with last year) and the player's share of his team's WAR.
- **Trades and signings** get a verdict: production in against production out, prospects for veterans, and contract value against this league's price per win.
- **Recaps** note the big inning, comebacks and when the winner took the lead for good.
- **Shopping lists.** Season reviews (and in-season notebooks) name each team's weakest positions, who played there, the best free-agent fit with a projected contract, and a trade target from a non-contender with his years of control.
- **Varied writing.** Every analysis idea has several phrasings, picked per article, so 30 power-ranking capsules don't read alike.

## xStats (expected stats)

> **OOTP 26 note.** OOTP 26 has no expected stats of its own, so Press Box computes them. OOTP 27 added its own
> xStats in the game, but its HTML report templates don't include them, so OOTP 27 saves get Press Box's
> numbers too. They're built differently (no batted-ball data, see below), so they won't match the xStats you see
> inside OOTP 27.

OOTP 26's reports have no exit velocity or launch angle, so Press Box builds expected stats from the box score. It keeps what a player controls and what stabilizes fast (strikeouts, walks, most of his home-run rate). It regresses what's noisy, hits on balls in play and extra-base hits, toward the player's own career rate and the league rate, weighted by sample size.

- Hitters: xBA, xOBP, xSLG and xwOBA, compared with actual wOBA and BABIP.
- Pitchers: FIP (scaled to this league), xFIP (home runs regressed to the league rate) and xERA (expected hits, walks and homers turned into runs with Base Runs, calibrated to the league).

The gap between actual and expected marks players as lucky (sell-high) or unlucky (buy-low). You'll see it in:

- a weekly **xStats report** column
- player features, awards, signings, rumors and trades
- the trade and free-agent boards
- league leaders ("is the batting title real?")
- team reviews
- an Expected stats table on the Stats page (click a column to sort)
- an xStats line on every player page

## Prospects, future value and mock drafts

Every prospect gets a **future value (FV)**: his median big-league outcome on the 20-80 scouting scale (50 is an
average big leaguer, each 10 points one standard deviation: 60 above average, 70 All-Star, 40 bench). OOTP's
potential grade reads more like an 80th-percentile outcome than an expected one, so FV starts from today's grade (OA)
and closes part of the gap to potential. Younger players and bigger gaps get a wider range of outcomes (and amateurs
a bit more, for scouting uncertainty), which pulls the median further below potential. From that range Press Box also
gives the floor, the upside, the odds of becoming an average regular / above average / an All-Star, a risk label, an
ETA, and the likely role ("No. 3 starter", "solid regular", "setup man").

OOTP hands out high potential grades far more often than real scouting departments, so every build calibrates: it
widens the spread of outcomes (keeping POT as the ~80th percentile) until the number of FV 70 / 65 / 60 / 55 / 50 /
45 prospects matches real-life lists (about 2 / 6 / 22 / 60 / 170 / 480 across 30 organizations; draft classes use
their own benchmark). Minor-league grades also carry a translation risk by level (a small drag plus noise), so a
Triple-A player at OA 50 isn't treated as a sure-thing regular.

Coverage built on it, refreshed monthly:
- **Top 100 prospects**, ranked by value (FV weighed with risk and time to the majors).
- **Farm system rankings** for all 30 organizations, and a **top 15 for each organization** (your team's on top).
- **Risers and fallers**: whose FV moved since a few weeks ago (needs builds at least three weeks apart).
- **Draft big board** (top 50 of the next draft class, from the unsigned amateurs in the save) and a
  **first-round mock draft**: worst record picks first; each team takes the best player on the board unless a weak
  spot in its farm system or big-league roster tips the pick.

Player pages show the FV breakdown, and the Prospects page has sortable top 100, farm system and big board tables.
The model's details are at the top of `pressbox/fv.py`.

## Weekly player power rankings

During the season, two lists every week: the top 15 hitters and the top 15 pitchers in baseball. Each blends the
season (60%: WAR plus OPS for hitters or FIP for pitchers) with the last seven days (40%), and shows who moved up,
who's new and who dropped out since last week (▲/▼ next to each rank), with a note on each player's week, season, WAR rank and whether the
expected stats back it up.

The team **Power Rankings** show the same ▲/▼ movement against the week before (rebuilt from the games, so it works
from the very first week), and the intro names the new No. 1, the biggest climber and the biggest drop.

Every prospect and draft story, the prospects page and each team page show a prospect's **FV** next to his name,
along with his stats this season. Prospect lists are ranked by FV, with expected value breaking ties.

## Game recaps and feats

Recaps check every box score for feats OOTP's news feed often misses: cycles, three- and four-homer games, 5- and
6-hit games, big RBI nights, perfect games, solo and combined no-hitters (including ones the pitching team lost),
one-hitters, Maddux games (a shutout in under 100 pitches), 12/15/18-strikeout games, position players pitching, and
team outbursts (20 runs, 6 homers, 25 hits). The big ones lead the recap and get their own story.

Recaps also replay OOTP's pitch-by-pitch log of each game (`news/txt/leagues/log_<game>.txt`, written as it sims) to
tell the story of the game: the hit that put the winners ahead for good (who, off whom, in which inning, with two
outs or not), the walk-off, the game-tying hit in a comeback, the big inning and who did the damage, lead changes,
a late strike-out-the-side, the final out, the longest homer and hardest-hit ball, and runners left on base. Each
inning's runs are checked against OOTP's own inning summary, and a log is only used when its teams and final score
match the box score. Every game page also gets a **Scoring plays** list.

Writing is varied throughout: recaps pick from many lede structures and verbs scaled to the margin (a one-run win is
"edged", a 10-run win "routed"), pitching notes react to the outing (dominant, hard-luck loss, knocked out early), and
a phrase pass swaps stock wording in every article. Choices are seeded per story, so rebuilding doesn't reshuffle
articles that already exist.

## Draft and preseason coverage

Press Box reads three more OOTP reports when they are in the save: the draft log, the preseason prediction report and the positional strength overview.

- **Draft:** a first-round tracker with a note on every pick (scouting potential, polish, whether it was a steal or a reach by the grades, and whether it fills a hole in the farm system), a story on the No. 1 pick, draft grades for all 30 teams, a review of each team's class (your team's gets top billing), and a list of the best late-round picks now playing in the majors.
- **Preseason** (once OOTP has written its predictions and before Opening Day): a predictions column (division by division, risers and fallers, award picks), a season preview for every team (projection, offseason moves in WAR, strongest and weakest positions, bounce-back and regression candidates from xStats, a prospect to watch), and preseason power rankings.
- **During and after the season:** a "beating the projections" report comparing each team's pace (or final record) with its preseason projection, and explaining the gap in runs scored and allowed.


## Switching saves

Every save you build gets its own site. Once two or more are built, a **⇄ save menu** in each site's header jumps
between them, and each save remembers its own favorite team. `http://localhost:8000/` lists all your saves.

## Favorite team

The favorite team gets the most coverage: every game recapped, a beat writer's notebook, a season review, and
its moves and injuries written up even when they're minor. Press Box starts with your OOTP team (or a team named in
the save's name, like "Angels Rebuild"). Change it on the dashboard, or from the command line:

```bash
.venv/bin/python -m pressbox team "Angels Rebuild"            # list teams
.venv/bin/python -m pressbox team "Angels Rebuild" Dodgers    # switch
.venv/bin/python -m pressbox team "Angels Rebuild" none       # no favorite
```

On the site, the ★ picker in the header sets a personal favorite for that browser: a "My team" link, a box of
its headlines on the front page, and a "★ My team" filter on the News page.


## Running from source (command line)

For developers, or if you'd rather not run a downloaded app. Needs Python 3.9 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip install -r requirements.txt
.venv/bin/python -m pressbox app                   # the same app as the download: dashboard + updates
```

On Windows, use `.venv\Scripts\python -m pressbox app` (or double-click `Press Box (Windows).bat`). On a Mac,
**Press Box.command** opens an interactive terminal menu instead. Build the downloadable apps yourself with
`pip install pyinstaller` and `pyinstaller packaging/pressbox.spec`; `.github/workflows/build.yml` does it for
Windows and both kinds of Mac on GitHub and attaches the zips to a release when you push a tag like `v1.0.0`.

Set `PRESSBOX_HOME` to keep Press Box's files somewhere else. A source checkout that already has a `data/` folder
keeps using it.

### Background services (macOS, source checkout)

Every save is kept up to date automatically, including saves you create later. The first time you open the menu,
background updates switch on by themselves. To manage them:

```bash
.venv/bin/python -m pressbox auto status              # what's included, is it running, recent log
.venv/bin/python -m pressbox auto remove "paper 1"    # skip a save
.venv/bin/python -m pressbox auto add "paper 1"       # include it again
.venv/bin/python -m pressbox auto only                # only update saves you `auto add` (auto all to go back)
.venv/bin/python -m pressbox auto off                 # stop background updates (auto on to restart)
```

In the menu, **Stop background updates for this save** skips just that save.

Two small background services start at login and restart themselves if anything stops them:

- **the web server** (`com.pressbox.web`) serves all sites at http://localhost:8000/, with the ⇄ switcher in each
  header. It only serves files, so it stays up while sites rebuild or Press Box updates itself.
- **the updater** (`com.pressbox.autoupdate`) checks each save every minute and rebuilds its site after OOTP finishes
  a sim day (and after Press Box itself is updated). A failed check or build is logged and retried; it never takes
  the site down.

No window needs to stay open. The log for both is in `data/autoupdate.log`. The site is only reachable while the Mac
is awake: on a laptop, closing the lid or letting it sleep pauses it until it wakes.

**One-time macOS permission:** OOTP keeps its saves inside its own protected app folder, and macOS doesn't let
background processes read other apps' folders. Add Python to System Settings > Privacy & Security > Full Disk
Access (`auto status` and the log show the exact Python.app to add). Until then, the log says it's waiting.

**What OOTP writes, and when.** While it sims, OOTP writes each day's box scores, but it only rewrites the full
report set (standings pages, player pages, rosters, contracts, transactions, injuries) when you press **Create
Reports** in its *Create Reports & FTP Upload* screen. Press Box uses both:

- **After every sim day** (no button needed): the new box scores are added to the save's database, so games, recaps,
  feats, standings, season stats, leaders, hot/cold and the weekly power rankings all move forward.
- **After Create Reports**: everything is re-read from scratch, which also picks up roster moves, signings, trades,
  injuries, ratings changes and OOTP's own news. Doing this once a week or so is plenty.

**Each save needs one full set of reports to start.** A save with no reports (or only a few pages and no league
index) is skipped until you press Create Reports for it once.

**Adding a save:** click **+ Add save** in any site's header (or on http://localhost:8000/). New OOTP saves appear
there automatically with what each is waiting on; once its reports exist, it builds within a few minutes, or click
**Build now**. **Skip** leaves a save out; **Include** brings it back.


### Auto-update in a terminal window

Create OOTP's HTML reports for the save once (Create Reports). Then leave this running:

```bash
.venv/bin/python -m pressbox watch "Angels Rebuild"    # serves http://localhost:8000 and rebuilds after each sim day
```

It checks every minute, waits until OOTP has finished writing, imports the reports (about 3 minutes for a full
MLB save), writes new articles, and swaps in the new site.

### One-off builds

A CSV dump (OOTP's **Dump league data to CSV**) also works. `build` uses whichever is newer, or pass `--source html|csv`.

```bash
.venv/bin/python -m pressbox saves                    # shows every save and whether its CSV dump is current
.venv/bin/python -m pressbox build "Angels Rebuild"   # any save name, partial is fine
.venv/bin/python -m pressbox serve "Angels Rebuild"   # opens http://localhost:8000
```

Useful flags: `--rewrite` (redo this week's stories), `--league <id>` (cover a different league in the save),
`--reimport`.

## Optional: AI-written articles

To have Claude write the big stories instead of templates: on the dashboard, set **Article writing** to **Claude AI**
and paste an Anthropic API key (make one at <https://console.anthropic.com/>; usage is billed to your Anthropic
account). From the command line, set `"writing": "ai"` in `press.json` (or pass `--ai`) and export
`ANTHROPIC_API_KEY`. AI articles are cached, so you only pay once per story. Each build writes at most 25 new ones
(`max_articles` in `press.json`), roughly 2-4 cents each on Claude Opus 5.5. Only stories from the last 10 days go
to Claude (`ai_max_age_days`); the season backfill always uses templates.

## How it works

| Step | File | What it does |
|---|---|---|
| Find saves | `pressbox/saves.py` | Looks in the Mac App Store container, Steam and Windows locations for every OOTP version |
| Import | `pressbox/html_import.py` | Reads OOTP's HTML reports: standings, rosters, contracts, 14,000+ player pages, every box score, transactions, news, injuries, free agents |
| Import (CSV) | `pressbox/importer.py` | Or loads a CSV dump. Both produce the same `data/<save>/league.db` (SQLite) |
| Read | `pressbox/league.py` | Standings, box scores, splits, contracts, injuries, prospects. Checks which columns exist, since OOTP versions differ |
| Find stories | `pressbox/stories.py` | Decides what's newsworthy and computes every number: walk-offs, comebacks, hot streaks, sellers vs buyers, team needs, FA contract projections |
| Write | `pressbox/writer.py` | Sends each story's facts to Claude with a fixed byline voice and gets back a headline, dek and body. Claude is told to use only those facts |
| Render | `pressbox/site.py`, `templates/` | Static HTML, so you can open it locally or upload a save's folder from `sites/` to any static host, or publish from the dashboard (PUBLISHING.md) |

The writers are fictional and generated per league (`pressbox/staff.py`). Rename them, set a site name, or allow
invented player quotes in `press.json` (see `press.example.json`).
