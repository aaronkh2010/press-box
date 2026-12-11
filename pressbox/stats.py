"""Baseball rate stats and formatting."""
from __future__ import annotations

import numpy as np
import pandas as pd

BAT_COUNT = ["g", "gs", "pa", "ab", "h", "d", "t", "hr", "r", "rbi", "bb", "ibb", "k", "sb", "cs", "hp", "sf", "sh", "gdp", "war"]
PIT_COUNT = ["g", "gs", "w", "l", "s", "svo", "bs", "hld", "outs", "ip", "ipf", "ha", "r", "er", "bb", "k", "hra", "bf", "cg", "sho", "qs", "hp", "war", "pi"]

POS = {1: "P", 2: "C", 3: "1B", 4: "2B", 5: "3B", 6: "SS", 7: "LF", 8: "CF", 9: "RF", 10: "DH"}
HAND = {1: "R", 2: "L", 3: "S"}


def ensure(df: pd.DataFrame, cols) -> pd.DataFrame:
    for c in cols:
        if c not in df.columns:
            df[c] = 0
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df


def _div(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b > 0, a / np.where(b == 0, 1, b), np.nan)


def outs_of(df: pd.DataFrame) -> pd.Series:
    ensure(df, ["outs", "ip", "ipf"])
    calc = df["ip"] * 3 + df["ipf"]
    return pd.Series(np.where(df["outs"] > 0, df["outs"], calc), index=df.index)


def add_batting_rates(df: pd.DataFrame) -> pd.DataFrame:
    df = ensure(df.copy(), BAT_COUNT)
    if (df["pa"] == 0).all():
        df["pa"] = df["ab"] + df["bb"] + df["hp"] + df["sf"] + df["sh"]
    df["1b"] = df["h"] - df["d"] - df["t"] - df["hr"]
    df["tb"] = df["1b"] + 2 * df["d"] + 3 * df["t"] + 4 * df["hr"]
    df["avg"] = _div(df["h"], df["ab"])
    df["obp"] = _div(df["h"] + df["bb"] + df["hp"], df["ab"] + df["bb"] + df["hp"] + df["sf"])
    df["slg"] = _div(df["tb"], df["ab"])
    df["ops"] = df["obp"] + df["slg"]
    df["iso"] = df["slg"] - df["avg"]
    return df


def add_pitching_rates(df: pd.DataFrame, fip_const=3.15) -> pd.DataFrame:
    df = ensure(df.copy(), PIT_COUNT)
    df["outs"] = outs_of(df)
    inn = df["outs"] / 3
    df["era"] = _div(df["er"] * 9, inn)
    df["whip"] = _div(df["bb"] + df["ha"], inn)
    df["k9"] = _div(df["k"] * 9, inn)
    df["bb9"] = _div(df["bb"] * 9, inn)
    df["fip"] = _div(13 * df["hra"] + 3 * (df["bb"] + df["hp"]) - 2 * df["k"], inn) + fip_const
    df["ipd"] = df["outs"].apply(fmt_ip)
    return df


def fmt_ip(outs) -> str:
    try:
        o = int(outs)
    except (TypeError, ValueError):
        return "0.0"
    return f"{o // 3}.{o % 3}"


def fmt_rate(x, digits=3) -> str:
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "---"
    s = f"{x:.{digits}f}"
    return s[1:] if s.startswith("0.") else s


def fmt_era(x) -> str:
    if x is None or (isinstance(x, float) and (np.isnan(x) or np.isinf(x))):
        return "-.--"
    return f"{x:.2f}"


def fmt_money(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "-"
    if x >= 1_000_000:
        return f"${x / 1_000_000:.1f}M"
    if x >= 1_000:
        return f"${x / 1_000:.0f}K"
    return f"${x:,.0f}"


def batting_line(r) -> str:
    """'2-for-4, HR, 3 RBI' style summary of a single game or stretch."""
    bits = [f"{int(r['h'])}-for-{int(r['ab'])}"]
    for col, label in (("hr", "HR"), ("t", "3B"), ("d", "2B")):
        n = int(r.get(col, 0) or 0)
        if n:
            bits.append(label if n == 1 else f"{n} {label}")
    for col, label in (("rbi", "RBI"), ("r", "R"), ("bb", "BB"), ("sb", "SB")):
        n = int(r.get(col, 0) or 0)
        if n:
            bits.append(f"{n} {label}")
    return ", ".join(bits)


def pitching_line(r) -> str:
    return (f"{fmt_ip(r['outs'])} IP, {int(r['ha'])} H, {int(r['er'])} ER, "
            f"{int(r['bb'])} BB, {int(r['k'])} K")
