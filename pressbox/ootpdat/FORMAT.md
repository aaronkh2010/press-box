# OOTP 26 save files (`*.lg/*.dat`): what's decoded so far

Pilot notes for reading a save directly, without reports, online mode or data dumps. Everything below was checked
against OOTP's own CSV dump of the same save (Cubs Historical, dump of 2017-06-01) and against the cubs save.

## General
- Little-endian, uncompressed, unencrypted. Every file starts with the same header: `\0OOTP\x1a\0\0\0` ... the
  file's own name ... then the game date (e.g. `e1 07 00 00` year 2017, then day/month) at about 0x4b.
- The header holds the game date as three int32s: day, month, year (Cubs Historical: 19, 7, 2017), followed by
  the real-world date the file was written.
- `players.dat` has a hash string (`d2 04 00 00 40 00 00 00` + 64 hex chars) and then one record per player,
  back to back, in player-id order, separated by zero padding, with no index. Records are found by scanning for
  player_id + first/last name ids that exist in names.dat + a birth date whose year and the stored age agree with
  the game year, preceded by 4 zero bytes; the longest run of increasing ids is kept. 8,830 of 8,831 hits are real
  before that filter, all after it. Retired players live in `retired.dat`, in exactly the same format (17,412
  records in Cubs Historical, the dump's retired players one for one). Their career lists match the dump for
  17,209 of 17,412 batters and 17,402 of 17,412 pitchers; the misses are early-1900s and Negro-league players
  whose list isn't picked out right yet (the sync keeps the base's lines for those).
- Strings are an int32 length followed by the bytes (no terminator).
- Many structures store a value only when it isn't zero: a bitmask says which fields follow, in a fixed order and
  size.

## names.dat (done)
Entries: tag byte (`0x07` or `0x27`), int32 length, text, int32 0, int32 **name id**, then a few frequency ints.
252,979 names, no clashing ids. Player records refer to first and last names by id.

## players.dat record: fixed start (done)
| offset | type | field |
|---|---|---|
| 0 | i32 | player_id |
| 4 | i32 | first-name id (names.dat) |
| 8 | i32 | last-name id |
| 12 | u8 u8 u16 | birth day, month, year |
| 19 | u8 | age |
| 21 | i32 | nation_id |
| 27 | i32 | city_of_birth_id |
| 31 | u16 | weight |
| 33 | u8 | height (cm) |
| 35 | u8 | uniform number |
| 36 | u8 | experience |
| 37–51 | | personality and similar (partly matched; intelligence at 49) |
| 55 | 24-bit mask | which of the fields below follow, in bit order |

Fields after the mask (each only if its bit is set; checked against the dump for all 8,831 players):
0 team_id i32, 1 last_team_id i32, 2 organization_id i32, 3 last_organization_id i32, 4 league_id i32,
5 last_league_id i32, 8 a flag with no bytes, 10 i32 (unknown), 12 language_ids0 u16, 13 language_ids1 u16,
14 bats u8 (absent = 1), 15 throws u8 (absent = 1), 18 u8, 20 u16, then if bit 17 the Baseball-Reference id string
(`baezja01`) and the franchise code string (`CHN`, may be empty).

After that: 21 fixed bytes, a second 9-byte mask (not decoded), and the rest of the record. Ratings are near the
**end** of the record (running speed at 174 bytes from the end, r=0.96; fielding ratings at -216..-182 as u16 pairs)
on OOTP's internal scale (e.g. speed 168 = 70 on the 20-80 scale). The dump's ratings are the *scouted* values, so
they can only be approximated from the true ones in the file.

All 8,831 active players in Cubs Historical were found this way (the same count as the site's player pages).

## Season stat lines (done for batting and pitching)
A list is a u16 count followed by that many lines. Each line:
`year u16, team_id i32, league_id i32, level_id u8`, then:

**Batting**: `ab h k pa g` (u16 each), then a 24-bit mask. Bits in order:
0 ?, 1 split_id (u8, default 1), 2 ?, 3 stint (u8), 4 pitches_seen (u16), 5 gs (u16), 6 d, 7 t, 8 hr (u8),
9 r, 10 rbi, 11 sb (u16), 12 cs (u8), 13 bb (u16), 14 ibb, 15 gdp, 16 sh, 17 sf, 18 hp, 19 ci (u8),
20 team code (string), 21 wpa (f32), 22 ubr (f32), 23 ? (f32).
**69,429 of 69,429** lines decode exactly against the dump.

**Pitching**: a 56-bit mask, then fields in bit order: 0 ?, 1 split_id, 2 stint (u8), then from bit 3 the dump's
column order `ip ab tb ha k bf rs bb r er gb fb pi` (u16) and `ipf g gs w l s sa da sh sf ta hra bk ci iw wp hp gf dp
qs svo bs ra cg sho sb cs hld` (u8); bit 44 team code (string).
**37,170 of 37,170** lines decode exactly.

**Picking the right lists.** A record holds several lists of the same shape (real-life history in historical
leagues, a second copy of some data near the end). The career list is the last valid list that is followed by a
game log (same line format with bit 0 = game_id) or by an empty list. Valid means: years not after the game year,
team ids that exist in teams.dat, at-bats <= plate appearances and hits <= at-bats, and for pitching a split_id
that isn't 0 and games > 0 on full-season lines. With that, every player's career batting and pitching lines in
Cubs Historical match the dump (8,831 / 8,831 each, all years before the current one), and every game-log line the
dump has matches (81,065 batting, 28,701 pitching), plus 84,075 newer batting lines the dump didn't have yet.
On the fictional `cubs` save, 16,583 of 16,587 players' career lines match Press Box's database (the 4 others look
like reused player ids).

WAR is not stored anywhere found so far; OOTP seems to compute it (the dump's WAR column has no stored source).

## Record layout seen so far (Báez, historical save)
1. fixed start, bio, ratings and other data (~4 KB, not decoded)
2. historical (real-life) batting list, pitching list, fielding list (historical leagues only)
3. ...
4. real career batting list, then an 88-entry list of this season's games (a game log)
5. ...

In a fictional save (cubs) the real batting list comes much earlier (~1.6 KB in). So lists must be found by
walking the record from the start, which means every section before them must be decoded too.

## teams.dat (ids and names done)
A team record: a flag byte (0x20, 0x28, 0x38, 0xa8 seen), int32 team_id, then strings name, abbr, nickname, logo
file (`*.png`) and full name. A team with no city name (the Athletics) leaves the name out entirely. Then city,
park, league, sub_league, nation ints (some only when non-zero), colors (ARGB), level, affiliates/parent, history
strings (not decoded). All-Star and Futures teams (223+ in Cubs Historical) aren't in teams.dat.

## world.dat: schedule and results (done for what the site needs)
A game record: a flag byte (0x08 set when attendance is stored), int32 game_id, [int32 attendance], int32 league_id,
int32 **away** team, int32 **home** team, u8 day, u8 month, u16 year, u16 start time (1905 = 7:05 pm), then winning
and losing pitcher (int32), save pitcher (when there is one), innings (u8), and per team the starter (int32), runs,
hits and a few more masked bytes. Unplayed games have no attendance. All 13,084 games of the 2017 season are there;
id, league, teams, date, time and attendance match the dump for every game it has. Runs, hits, starters and the
pitchers of record are taken from the players' game logs instead (99.7% match; the rest involve players now in
retired.dat).

## News: messages.dat and the messages/ folder (done)
messages.dat: one 115-byte record per message: int32 message_id, 10 player ids, 5 team ids, 2 league ids,
importance, message_type, sender_type, sender_id, recipient_id, trade_id (int32 each), then u8 day, u8 month,
u16 year, and a few bytes not decoded (hype, flags). Every news item's text is a plain file
`messages/message<id>.txt`: headline on the first line, then the body with links like
`<Javier Baez:player#20353>` and `<Chicago:team#18>`. All 1,167 messages read; the 515 the dump had match on
every field (12 dump headlines have a trailing space).

## Not decoded yet
- The rest of the player record: position, role, ratings (current/potential, by split), pitches, personality,
  contract (seen: nine `$20,000,000` int32s, years, start year, buyout for Báez), injuries, draft info,
  fielding stat lines (year u16, position u8, team i32, league i32, level u8, 5-byte mask).
- teams.dat beyond names (league/division, parent club, rosters, finances); leagues, sub-leagues and divisions;
  line scores and errors; coaches.dat; trades.dat; WAR (not stored: OOTP computes it).
