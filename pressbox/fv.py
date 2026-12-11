"""Future Value (FV): a prospect's median big-league outcome on the 20-80 scouting scale.

Scale: 50 is a big-league average regular, 55 above average, 60 a borderline All-Star, 65 an All-Star, 70 a fringe
MVP candidate, 75 an MVP-level star, 80 one of the best players in the game year after year; 45 platoon / utility,
40 bench / up-and-down, 30 organizational.

OOTP gives two grades: OA (what he is today) and POT (what he could become). POT reads best as roughly an
80th-percentile outcome, not the expected one, so the median sits below it. The model:

    outcome = OA + r * (POT - OA)        r = share of the gap he closes

r is taken as normal with its 80th percentile at 1 (he reaches POT one time in five), truncated to [0, 1.15]
(development itself doesn't go backwards; a few beat their grade). On top of that, a minor-league grade has to
translate: each level adds a small downward drag and noise (Triple-A 1.5 +/- 4 points up to rookie ball and amateurs
3 +/- 7), which covers injuries, busts and grades that don't carry over. Its spread s grows with the years of
development left (more time, more can go wrong or right) and with the size of the gap; amateurs get extra spread
for the scouting uncertainty before they face pro pitching or hitting:

    s = 0.15 + 0.03 * years_left + 0.004 * gap (+ 0.10 for amateurs)      (capped at 0.62)
    median r = 1 - 0.84 * s

OOTP is generous with potential grades, so each build also fits one multiplier (kappa) on that spread so the number
of FV 70/65/60/55/50/45 prospects matches what real-life prospect lists carry (about 2 / 6 / 22 / 60 / 170 / 480
across 30 organizations; draft classes have their own benchmark). See fit_kappa. A 27-year-old 60/60 is simply a 60
either way: the adjustment only touches the part of the grade that is still projection. Peak WAR per season ~ (grade - 40) / 5, so 50 = 2 WAR, 60 = 4, 70 = 6; relievers carry a
little under half that value.
"""
from __future__ import annotations

import math

Z80 = 0.8416
RELIEF = {"RP", "CL", "MR", "SU"}


def _cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _ppf(p):
    # Acklam-style rational approximation, plenty for grades
    a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.3577518672690, -30.66479806614716, 2.506628277459239]
    b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572]
    c = [-0.007784894002430293, -0.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783]
    d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416]
    pl = 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - pl:
        return -_ppf(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def war_at(grade, reliever=False):
    w = max(0.0, (grade - 40) / 5)
    return w * (0.45 if reliever else 1.0)


def role(grade, pos):
    rp = pos in RELIEF
    sp = pos in ("SP", "P") and not rp
    if rp:
        return ("one of the game's best closers" if grade >= 77.5 else "elite closer" if grade >= 67.5
                else "closer" if grade >= 60 else "setup man" if grade >= 52
                else "middle reliever" if grade >= 45 else "up-and-down arm" if grade >= 40 else "organizational arm")
    if sp:
        return ("Cy Young-caliber ace" if grade >= 77.5 else "ace" if grade >= 67.5 else "No. 2 starter" if grade >= 57.5
                else "No. 3 starter" if grade >= 52.5 else "No. 4 starter" if grade >= 48.5 else "back-end starter or long man" if grade >= 46
                else "swingman" if grade >= 40 else "organizational arm")
    return ("perennial MVP-level superstar" if grade >= 77.5 else "MVP candidate" if grade >= 72.5
            else "star and fringe MVP candidate" if grade >= 67.5 else "All-Star" if grade >= 62.5
            else "borderline All-Star" if grade >= 57.5 else "above-average regular" if grade >= 52.5
            else "average regular" if grade >= 47.5 else "platoon or utility player" if grade >= 44
            else "bench player" if grade >= 40 else "organizational player")


def risk_label(p_bust):
    """Risk = the chance he never becomes a useful big leaguer (median outcome below a 45 grade).

    Raw spread made every high-ceiling amateur "Extreme"; what a reader means by risk is the chance it doesn't work."""
    return "Low" if p_bust < 0.15 else "Medium" if p_bust < 0.30 else "High" if p_bust < 0.50 else "Extreme"


# Translation risk: a minor-league grade is a projection of big-league ability, and some players get hurt or simply
# don't carry it over. Each level adds a downward drag (bias) and noise (sigma), in grade points.
LEVEL_RISK = {1: (0.0, 2.0), 2: (1.5, 4.0), 3: (2.0, 5.0), 4: (2.5, 6.0), 5: (3.0, 6.0), 6: (3.0, 7.0), "amateur": (3.0, 7.0)}
_RQ = [(i + 0.5) / 21 for i in range(21)]
_EZ = [_ppf((i + 0.5) / 7) for i in range(7)]


def _risk(level, amateur):
    if amateur:
        return LEVEL_RISK["amateur"]
    try:
        return LEVEL_RISK.get(int(level), LEVEL_RISK[4])
    except (TypeError, ValueError):
        return LEVEL_RISK[4]


PITCHERS = {"SP", "RP", "CL", "P", "MR", "SU"}
# fewest seasons from now before a debut is realistic, by level (2 = Triple-A ... 6 = rookie ball)
LEVEL_MIN_YEARS = {2: 0, 3: 0, 4: 1, 5: 1, 6: 2}


def eta_years(age, med, oa, pos="", level=None, amateur=False, perf=None):
    """Seasons from now until his big-league debut (0 = this season), or None if he likely never gets there.

    Hitters usually debut at 23-25 and pitchers at 24-26, the better ones at the young end. The level sets a floor
    (nobody jumps from Single-A to the majors in one go), and a young player already handling Triple-A or Double-A is
    on the doorstep whatever his age."""
    try:
        level = int(level) if level is not None and not (isinstance(level, float) and math.isnan(level)) else None
    except (TypeError, ValueError):
        level = None
    if level == 1:
        return 0
    if med < 42:
        return None
    pitcher = str(pos) in PITCHERS
    quality = min(max((med - 45) / 20, 0.0), 1.0)  # 0 for a FV-45 type, 1 for a 65+
    target = (26.0 if pitcher else 25.0) - 2.0 * quality  # debut age: 25 -> 23 (hitters), 26 -> 24 (pitchers)
    years = max(0, math.floor(target - age + 0.25))
    if amateur:
        floor = 1 if age >= 21 else 2  # college players move faster than high schoolers
    else:
        floor = LEVEL_MIN_YEARS.get(level, 1)
    years = max(years, floor)
    hot = perf is not None and not (isinstance(perf, float) and math.isnan(perf)) and perf >= 0.8
    if level == 2:  # Triple-A: one phone call away
        years = min(years, 0 if (hot or oa >= 47 or age >= 24) else 1)
    elif level == 3:  # Double-A
        years = min(years, 1 if (hot or oa >= 45) else 2)
    if age + years > 28:  # nobody is still "on the way" at 29
        return None if med < 47 else max(floor, 28 - int(age))
    return years


def fv(oa, pot, age, pos="", level=None, season=None, amateur=False, kappa=1.0, perf=None):
    """Return the FV profile for one player, or None without grades."""
    try:
        oa, pot, age = float(oa), float(pot), float(age)
    except (TypeError, ValueError):
        return None
    if math.isnan(oa) or math.isnan(pot) or math.isnan(age):
        return None
    pot = max(pot, oa)
    gap = pot - oa
    years = min(max(27 - age, 0.0), 10.0)
    s = _spread(years, gap, amateur, kappa)
    mu = 1 - Z80 * s
    bias, sig = _risk(level, amateur)
    # outcome = OA + r * gap (development) + e (translation), sampled on a grid of equal-probability points
    devs = [oa + min(max(mu + s * _ppf(q), 0.0), 1.15) * gap if gap > 0 else oa for q in _RQ]
    outs = sorted(d - bias + sig * z for d in devs for z in _EZ)
    n = len(outs)

    def pct(p):
        return outs[min(n - 1, max(0, int(p * n)))]

    def p_reach(g):
        return sum(o >= g for o in outs) / n

    med = pct(0.5)
    rp = pos in RELIEF
    exp_war = sum(war_at(o, rp) for o in outs) / n
    eta = eta_years(age, med, oa, pos, level, amateur, perf)
    value = exp_war * 6 * (0.93 ** (eta or 0))  # rough surplus: ~six controlled years, discounted for the wait
    fv5 = int(5 * round(med / 5))
    if fv5 > pot:  # never show an FV above the ceiling
        fv5 = int(5 * (pot // 5))
    spread = (pct(0.84) - pct(0.16)) / 2
    out = dict(fv=fv5, median=round(med, 1), ceiling=int(round(pot)), floor=round(pct(0.2), 1),
               upside=round(pct(0.95), 1), p_regular=round(p_reach(50) * 100), p_plus=round(p_reach(60) * 100),
               p_star=round(p_reach(70) * 100), sd=round(spread, 1), p_bust=round((1 - p_reach(45)) * 100),
               risk=risk_label(1 - p_reach(45)),
               role=role(med, pos), ceiling_role=role(pot, pos), war=round(war_at(med, rp), 1), exp_war=round(exp_war, 2),
               value=round(value, 2), eta=None if eta is None else (season + eta if season else eta), oa=int(oa), pot=int(pot))
    return out


def _spread(years, gap, amateur, kappa):
    if gap <= 0:
        return 0.0
    return min((0.15 + 0.03 * years + 0.004 * gap + (0.10 if amateur else 0.0)) * kappa, 0.95)


def _median(oa, pot, age, amateur, kappa, level=None):
    pot = max(pot, oa)
    gap = pot - oa
    s = _spread(min(max(27 - age, 0.0), 10.0), gap, amateur, kappa)
    mu = 1 - Z80 * s
    med = oa + min(max(mu, 0.0), 1.15) * gap - _risk(level, amateur)[0]
    f = int(5 * round(med / 5))
    return f if f <= pot else int(5 * (pot // 5))


# Real-life benchmarks (public prospect lists, scaled to a 30-team league): how many prospects grade at or above each FV.
PROSPECT_TARGETS = {70: 2, 65: 6, 60: 22, 55: 60, 50: 170, 45: 480}
# ... and in a single draft class
AMATEUR_TARGETS = {60: 1, 55: 3, 50: 12, 45: 40}


def fit_kappa(df, targets, scale=1.0, amateur=False):
    """Widen the outcome spread until FV counts match the real-life benchmarks.

    OOTP hands out high potential grades much more freely than real scouting departments do, so with POT still read
    as an ~80th-percentile outcome, the honest fix is a wider spread below it: kappa multiplies the spread. Picked by
    least squares on log counts over the benchmark thresholds; never below 1 (we never make prospects look better)."""
    import math as _m
    import numpy as np
    oa = np.asarray(df.oa, dtype=float)
    pot = np.asarray(df.pot, dtype=float)
    age = np.asarray(df.age, dtype=float)
    lv = list(df.level) if "level" in df.columns else [None] * len(df)
    ok = ~(np.isnan(oa) | np.isnan(pot) | np.isnan(age))
    lv = [x for x, k in zip(lv, ok) if k]
    oa, pot, age = oa[ok], pot[ok], age[ok]
    if len(oa) < 50:
        return 1.0
    best, best_loss = 1.0, None
    for k in np.arange(1.0, 3.01, 0.05):
        fvs = np.array([_median(o, p, a, amateur, k, l) for o, p, a, l in zip(oa, pot, age, lv)])
        loss = sum((_m.log1p((fvs >= t).sum()) - _m.log1p(c * scale)) ** 2 for t, c in targets.items())
        if best_loss is None or loss < best_loss - 1e-9:
            best, best_loss = float(k), loss
    return round(best, 2)


def fv_frame(df, season=None, amateur=False, kappa=1.0):
    """Add FV columns to a frame with oa, pot, age, pos (and optional level)."""
    import pandas as pd
    rows = [fv(o, p, a, str(ps or ""), lv, season, amateur, kappa, pf) for o, p, a, ps, lv, pf in
            zip(df.oa, df.pot, df.age, df.get("pos", [""] * len(df)), df.get("level", [None] * len(df)),
                df.get("perf", [None] * len(df)))]
    keys = ["fv", "median", "ceiling", "floor", "upside", "p_regular", "p_plus", "p_star", "risk", "role", "ceiling_role",
            "war", "exp_war", "value", "eta"]
    out = df.copy()
    for k in keys:
        out[k] = [r[k] if r else None for r in rows]
    return out[[r is not None for r in rows]] if len(out) else out


def scale_note():
    return ("Grades use the 20-80 scouting scale: 50 is an average regular, 60 a borderline All-Star, 70 a fringe MVP "
            "candidate and 80 one of the best players in the game year after year. FV (future value) is the median outcome; OOTP's potential grade is closer to an 80th-percentile "
            "ceiling, so FV usually sits below it.")
