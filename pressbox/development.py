"""What has to go right for a prospect to reach his ceiling, tool by tool.

OOTP rates every tool twice on the 20-80 scale: where it is now and its potential. A prospect's FV is his median
outcome and his potential is the ceiling; the distance between them is made of specific tools that may or may
not arrive. This module reads those ratings (from OOTP's data dump; see csv_overlay) and says which tools carry
the profile, which ones are basically done, and which ones the ceiling depends on.
"""
from __future__ import annotations

import pandas as pd

HIT = [("contact", "Contact", 1.0), ("power", "Power", 1.0), ("eye", "Eye", 0.8), ("strikeouts", "Avoid K", 0.8),
       ("gap", "Gap power", 0.6)]
PITCH_TOOLS = [("stuff", "Stuff", 1.0), ("movement", "Movement", 0.9), ("control", "Control", 0.9)]
PITCHES = ["fastball", "slider", "curveball", "changeup", "cutter", "sinker", "splitter", "knucklecurve", "circlechange",
           "forkball", "screwball", "knuckleball"]
PITCH_NAME = {"knucklecurve": "knuckle curve", "circlechange": "circle change"}
POS_NUM = {"C": 2, "1B": 3, "2B": 4, "3B": 5, "SS": 6, "LF": 7, "CF": 8, "RF": 9}
PREMIUM = {"C", "SS", "CF", "2B"}
PITCHER_POS = {"SP", "RP", "CL", "P"}


def _row(L, table, pid):
    cache = L.__dict__.setdefault("_ratings_cache", {})
    if table not in cache:
        cache[table] = L.q(f'select * from "{table}"').set_index("player_id") if L.has(table, "player_id") else pd.DataFrame()
    df = cache[table]
    return df.loc[pid].to_dict() if len(df) and pid in df.index else None


def _v(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x or x <= 0 else int(round(x))


def tools(L, pid) -> dict:
    """{'kind': 'hit'|'pitch', 'rows': [dict(key, label, now, pot, weight)], 'extra': {...}} or {}."""
    pid = int(pid)
    p = L.player(pid) or {}
    pos = p.get("pos") or ""
    if pos in PITCHER_POS:
        r = _row(L, "ratings_pitching", pid)
        if not r:
            return {}
        rows = [dict(key=k, label=lab, now=_v(r.get(f"pitching_ratings_overall_{k}")), pot=_v(r.get(f"pitching_ratings_talent_{k}")),
                     weight=w) for k, lab, w in PITCH_TOOLS]
        pitches = []
        for k in PITCHES:
            now, pot = _v(r.get(f"pitching_ratings_pitches_{k}")), _v(r.get(f"pitching_ratings_pitches_talent_{k}"))
            if pot and pot >= 25:
                pitches.append(dict(key=k, label=PITCH_NAME.get(k, k).capitalize(), now=now or 20, pot=pot, weight=0.5))
        pitches.sort(key=lambda x: -x["pot"])
        return dict(kind="pitch", pos=pos, rows=[x for x in rows if x["now"] and x["pot"]], pitches=pitches[:5],
                    extra=dict(stamina=_v(r.get("pitching_ratings_misc_stamina"))))
    r = _row(L, "ratings_batting", pid)
    if not r:
        return {}
    rows = [dict(key=k, label=lab, now=_v(r.get(f"batting_ratings_overall_{k}")), pot=_v(r.get(f"batting_ratings_talent_{k}")),
                 weight=w) for k, lab, w in HIT]
    rows = [x for x in rows if x["now"] and x["pot"]]
    f = _row(L, "ratings_fielding", pid)
    n = POS_NUM.get(pos)
    if f and n:
        now, pot = _v(f.get(f"fielding_rating_pos{n}")), _v(f.get(f"fielding_rating_pos{n}_pot"))
        if now and pot:
            rows.append(dict(key="defense", label=f"Defense ({pos})", now=now, pot=pot, weight=0.7 if pos in PREMIUM else 0.4))
    return dict(kind="hit", pos=pos, rows=rows, pitches=[], extra=dict(speed=_v(r.get("running_ratings_speed"))))


def _lw(r):
    """A tool's name for the middle of a sentence."""
    if r["key"] == "strikeouts":
        return "strikeout avoidance"
    if r["key"] == "defense":
        return "defense at " + r["label"].split("(")[1].rstrip(")")
    return r["label"].lower()


def _join(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def development(L, pid, fv=None, name=None) -> dict:
    """Rows for a table plus a few sentences on what the ceiling depends on."""
    t = tools(L, pid)
    if not t:
        return {}
    p = L.player(int(pid)) or {}
    who = (name or p.get("name") or "He").split()[-1]
    rows = t["rows"] + t["pitches"]
    for r in rows:
        r["gap"] = max(0, (r["pot"] or 0) - (r["now"] or 0))
    core = t["rows"]
    if not core:
        return {}
    need = sorted([r for r in core if r["gap"] >= 10], key=lambda r: -r["gap"] * r["weight"])
    done = [r for r in core if r["gap"] <= 5 and r["now"] >= 45]
    carry = sorted([r for r in core if r["pot"] >= 60], key=lambda r: -r["pot"])
    text = []
    arc = archetype(t)
    if arc:
        text.append(f"**{arc['label']}.** {arc['line']}")
    fvv, ceil = (fv or {}).get("fv"), (fv or {}).get("ceiling") or p.get("pot")
    if need:
        top = need[:2]
        lead = (f"The distance between his {fvv} FV and his {ceil} ceiling is mostly " if fvv and ceil and ceil > fvv
                else "His ceiling depends mostly on ")
        text.append(lead + _join(f"{_lw(r)} ({r['now']} now, {r['pot']} potential)" for r in top) + ".")
        if len(need) > 2:
            text.append("Also still developing: " + _join(f"{_lw(r)} ({r['now']} to {r['pot']})" for r in need[2:4]) + ".")
    if carry:
        c = carry[0]
        text.append(f"The carrying tool is {_lw(c)}, with {c['pot']} potential"
                    + (" and already big-league caliber." if c["now"] >= 50 else "."))
    if done:
        text.append("Already close to finished: " + _join("%s (%d)" % (_lw(r), r["now"]) for r in done) + ".")
    if t["kind"] == "pitch":
        good = [x for x in t["pitches"] if x["pot"] >= 45]
        if t["pos"] == "SP" and len(good) < 3:
            text.append(f"To stay in a rotation he needs a third pitch: only {_join(x['label'].lower() for x in good) or 'one pitch'} "
                        f"project{'s' if len(good) == 1 else ''} as average or better.")
        raw = [x for x in t["pitches"] if x["pot"] >= 50 and x["pot"] - x["now"] >= 15]
        if raw:
            x = raw[0]
            text.append(f"The {x['label'].lower()} is the pitch to watch: {x['now']} now, {x['pot']} potential.")
        st = t["extra"].get("stamina")
        if st and t["pos"] == "SP" and st < 45:
            text.append(f"His stamina ({st}) is a question for a starter and could push him to the bullpen.")
    else:
        d = next((r for r in core if r["key"] == "defense"), None)
        if d and d["pot"] < 45 and t["pos"] in PREMIUM:
            text.append(f"The glove may not stay at {t['pos']}: his defense there projects to only {d['pot']}.")
        sp = t["extra"].get("speed")
        if sp and sp >= 65:
            text.append(f"Speed ({sp}) is a real asset and adds value on the bases.")
    if fv and fv.get("p_star") is not None and ceil and fvv and ceil - fvv >= 15:
        text.append(f"Everything has to break right for the ceiling: we give him about a {fv['p_star']}% chance to become a star.")
    return dict(rows=rows, text=text, kind=t["kind"], date=_ratings_date(L), archetype=arc)


def short_note(L, pid, fv=None) -> str:
    """One sentence for prospect lists: what the ceiling hinges on."""
    d = development(L, pid, fv)
    if not d:
        return ""
    core = [r for r in d["rows"] if r["key"] in {k for k, _, _ in HIT + PITCH_TOOLS} | {"defense"}]
    arc = d.get("archetype") or {}
    lead = (arc.get("short") + " ") if arc.get("short") else ""
    focus = [r for r in core if r["key"] in (arc.get("focus") or [])]
    need = sorted([r for r in core if r["gap"] >= 10], key=lambda r: -r["gap"] * r["weight"])[:2]
    if focus and any(r["gap"] >= 5 for r in focus):
        return lead + "What to watch: " + _join(f"{_lw(r)} ({r['now']} now, {r['pot']} potential)" for r in focus) + "."
    if not need:
        return (lead + ("" if lead else "Mostly a finished product; what you see is close to what you get.")).strip()
    return lead + "The ceiling hinges on " + _join(f"{_lw(r)} ({r['now']} to {r['pot']})" for r in need) + "."


def archetype(t) -> dict:
    """The prospect's profile from his tool grades: {'key', 'label', 'line' (a sentence), 'short' (for lists), 'focus' (tool keys)}.
    Potential grades decide the profile; current grades say how far along he is."""
    if not t or not t.get("rows"):
        return {}
    g = {r["key"]: r for r in t["rows"]}
    pot = lambda k: (g.get(k) or {}).get("pot") or 0
    now = lambda k: (g.get(k) or {}).get("now") or 0
    core = t["rows"]
    raw = sum(r["now"] for r in core) / len(core) <= 32 and sum(r["pot"] for r in core) / len(core) >= 52
    polished = all(r["pot"] - r["now"] <= 5 for r in core)
    out = None
    if t["kind"] == "pitch":
        S, M, C = pot("stuff"), pot("movement"), pot("control")
        arsenal = max(S, M)
        good = [x for x in t.get("pitches", []) if x["pot"] >= 50]
        st = t["extra"].get("stamina") or 0
        names = _join(x["label"].lower() for x in good[:3])
        if S >= 55 and M >= 55 and C >= 55 and len(good) >= 3 and st >= 50:
            out = dict(key="starter_kit", label="Front-line starter's kit",
                       line=f"He has everything a starter needs: stuff ({S}), movement ({M}) and command ({C}) all project above average, "
                            f"with a deep arsenal ({names}) and the stamina ({st}) to go deep into games.",
                       short="A complete starter's kit.", focus=[])
        elif arsenal >= 55 and arsenal >= C + 10:
            out = dict(key="stuff_over_command", label="Stuff over command",
                       line=(f"He has the stuff to succeed (stuff {S}, movement {M} potential), but needs the command: control projects only to {C}"
                             + (f" and sits at {now('control')} today." if now("control") else ".")
                             + " If the strikes come, he's a weapon; if they don't, he's likely a reliever who walks too many.")
                       if C - now("control") >= 5 else
                            (f"He has the stuff to succeed (stuff {S}, movement {M} potential), but the command isn't coming: control is "
                             f"already at its {C} ceiling. He'll have to win with stuff in the zone, and that usually plays best in short relief."),
                       short=f"Has the stuff ({arsenal} potential), needs the command (control {C}).", focus=["control"])
        elif C >= 55 and C >= arsenal + 10:
            out = dict(key="command_over_stuff", label="Command over stuff",
                       line=f"A strike-thrower: command ({C} potential) is the calling card, but the raw stuff ({S}) and movement ({M}) are "
                            "modest, so the ceiling depends on whether he can miss bats against big-league hitters.",
                       short=f"Throws strikes (control {C}); the question is whether the stuff ({S}) misses bats.", focus=["stuff", "movement"])
        elif S >= 60 and (len(good) <= 2 or st < 40):
            out = dict(key="power_reliever", label="Power reliever profile",
                       line=f"The stuff is real ({S} potential), but "
                            + ("the arsenal is thin" if len(good) <= 2 else f"the stamina ({st}) is short")
                            + ", which points to high-leverage relief rather than a rotation spot.",
                       short=f"Big stuff ({S}) in a reliever's profile.", focus=["control"] if C < 50 else [])
        elif t.get("pitches") and max(x["pot"] for x in t["pitches"]) >= 70 and max(x["pot"] for x in t["pitches"]) >= arsenal + 15:
            best = max(t["pitches"], key=lambda x: x["pot"])
            others = [x for x in good if x is not best]
            weak = min(("stuff", S), ("movement", M), ("control", C), key=lambda x: x[1])
            path = (f"With his {_join(x['label'].lower() for x in others[:2])} behind it and starter stamina ({st}), there's a rotation path "
                    "if the rest of the arsenal catches up." if others and st >= 50 else
                    "Without much behind it, that pitch may play best in short bursts out of the bullpen.")
            out = dict(key="plus_pitch", label="One plus pitch",
                       line=f"His {best['label'].lower()} is the carrying tool: it projects to {best['pot']}, a true out pitch, well ahead of his "
                            f"overall stuff ({S}), movement ({M}) and control ({C}). " + path,
                       short=f"Plus {best['label'].lower()} ({best['pot']} potential); {weak[0]} ({weak[1]}) has to come along.",
                       focus=[weak[0]])
        elif len([x for x in t.get("pitches", []) if x["pot"] >= 45]) >= 3 and st >= 50:
            reps = [x for x in t.get("pitches", []) if x["pot"] >= 45]
            out = dict(key="starter_repertoire", label="Starter's repertoire",
                       line=f"He has a starter's tools: {len(reps)} pitches that project as average or better ("
                            + _join(x["label"].lower() for x in reps[:4]) + f") and the stamina ({st}) to turn a lineup over. "
                            f"There's no single plus trait (stuff {S}, movement {M}, control {C}): he wins with depth and by mixing pitches, not with one put-away offering.",
                       short=f"Starter's repertoire ({len(reps)} pitches, stamina {st}); no plus trait yet.", focus=[min(("stuff", S), ("movement", M), ("control", C), key=lambda x: x[1])[0]])
        elif polished and max(S, M, C) <= 50:
            out = dict(key="polished_arm", label="Polished, limited ceiling",
                       line="What you see is close to what you get: the grades are near their potential, so the "
                            "floor is safe but there isn't much left to unlock.",
                       short="Polished but limited; a depth arm.", focus=[])
        else:
            weak = min(("stuff", S), ("movement", M), ("control", C), key=lambda x: x[1])
            out = dict(key="balanced_arm", label="Balanced arm",
                       line=f"No single carrying pitch trait: stuff {S}, movement {M}, control {C} by potential. {weak[0].capitalize()} "
                            f"({weak[1]}) is the limiting trait.",
                       short=f"Balanced arm; {weak[0]} ({weak[1]}) is the limiting trait.", focus=[weak[0]])
    else:
        Ct, P, E, K, D = pot("contact"), pot("power"), pot("eye"), pot("strikeouts"), pot("defense")
        sp = t["extra"].get("speed") or 0
        pos = t.get("pos") or ""
        hit = max(Ct, P)
        if Ct >= 55 and P >= 55 and E >= 50 and (D >= 55 or sp >= 60):
            out = dict(key="complete", label="Complete player",
                       line=f"Tools across the board: contact {Ct}, power {P} and eye {E} by potential"
                            + (f", plus {D} defense at {pos}" if D >= 55 else f", plus {sp} speed") + ". There's no glaring hole to cover.",
                       short="Tools across the board, no glaring hole.", focus=[])
        elif P >= 55 and E >= 55 and K and K <= 45:
            out = dict(key="three_true", label="Three true outcomes",
                       line=f"Power ({P}) and patience ({E}) with swing-and-miss (strikeout avoidance {K}): walks, homers and strikeouts. "
                            "He'll get on base and hit for power, but the batting average may never be pretty.",
                       short=f"Power ({P}) and patience ({E}), with swing-and-miss.", focus=["strikeouts"])
        elif P >= 55 and P >= Ct + 10:
            out = dict(key="power_over_hit", label="Power over hit",
                       line=f"The raw power is real ({P} potential), but the hit tool decides whether it plays in games: contact projects to {Ct}"
                            + (f" and strikeout avoidance to {K}" if K else "") + ". If he makes enough contact, it's a middle-of-the-order bat.",
                       short=f"Real power ({P}); the hit tool ({Ct}) decides if it plays.", focus=["contact", "strikeouts"])
        elif Ct >= 55 and Ct >= P + 10:
            out = dict(key="hit_over_power", label="Hit over power",
                       line=f"Barrel control comes first: contact {Ct}" + (f" and eye {E}" if E else "") + f" by potential. The question is power ({P}): "
                            f"whether enough of it comes to profile as a regular at {pos}.",
                       short=f"Hit-first (contact {Ct}); power ({P}) is the question.", focus=["power"])
        elif D >= 60 and hit <= 50:
            out = dict(key="glove_first", label="Glove first",
                       line=f"The glove carries him ({D} defense at {pos} by potential). The bat (contact {Ct}, power {P}) only needs to get to "
                            "fringe-average for him to play every day.",
                       short=f"Glove-first ({D} at {pos}); the bat needs to be just enough.", focus=["contact", "power"])
        elif hit >= 55 and D and D < 45:
            out = dict(key="bat_first", label="Bat first, position question",
                       line=f"The bat is the draw (contact {Ct}, power {P}), but the defense at {pos} projects to only {D}, so he may end up at "
                            "first base, a corner outfield spot or DH, where the bar for the bat is higher.",
                       short=f"Bat-first; the glove ({D}) may force a move.", focus=["defense"])
        elif sp >= 65 and D >= 55 and P <= 45:
            out = dict(key="speed_defense", label="Speed and defense",
                       line=f"Speed ({sp}) and defense ({D}) give him a floor as a useful big leaguer; how much he hits (contact {Ct}, power {P}) "
                            "decides whether he's a regular or a fourth outfielder/utility type.",
                       short=f"Speed ({sp}) and defense ({D}) for a floor; the bat decides the rest.", focus=["contact"])
        else:
            weak = min([(k, pot(k)) for k in ("contact", "power", "eye") if pot(k)], key=lambda x: x[1], default=("contact", Ct))
            out = dict(key="balanced_bat", label="Balanced profile",
                       line=f"An even mix without a carrying tool: contact {Ct}, power {P}, eye {E} by potential. "
                            f"{_lw(g[weak[0]]).capitalize()} ({weak[1]}) is the limiting tool.",
                       short=f"Even mix of tools; {_lw(g[weak[0]])} ({weak[1]}) is the limiting tool.", focus=[weak[0]])
    if raw and out["key"] not in ("polished_arm",):
        out["line"] += " For now it's mostly projection: the current grades are well below the potential across the board."
        out["short"] = "Raw. " + out["short"]
    elif polished and out["key"] not in ("polished_arm",):
        out["line"] += " He's already close to his potential, so the floor is high and the risk is low."
    return out


def _ratings_date(L):
    try:
        r = L.q("select value from _meta where key='ratings_date'")
        return r.value.iloc[0] if len(r) else None
    except Exception:
        return None
