"""OOTP's news feed: messages.dat (who, what kind, when) plus the messages/ folder (headline and text).

A message record is 115 bytes: int32 message_id, 10 player ids, 5 team ids, 2 league ids, importance, message_type,
sender_type, sender_id, recipient_id, trade_id (int32 each), then u8 day, u8 month, u16 year. The text file
messages/message<id>.txt holds the headline on its first line and the body after it, with links written as
<Name:player#123> or <Name:team#18>.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

_LINK = re.compile(r"<([^:<>]+):(player|team|coach|league|manager)#\d+>")
_F = [f"player_id_{k}" for k in range(10)] + [f"team_id_{k}" for k in range(5)] + ["league_id_0", "league_id_1",
      "importance", "message_type", "sender_type", "sender_id", "recipient_id", "trade_id"]


def plain(text: str) -> str:
    """<Javier Baez:player#20353> -> Javier Baez"""
    return _LINK.sub(r"\1", text)


def read_messages(folder, year: int) -> list:
    folder = Path(folder)
    p = folder / "messages.dat"
    if not p.exists():
        return []
    b = p.read_bytes()
    out, seen = [], set()
    i = 0xa9
    end = len(b) - 115
    while i <= end:
        d, m, y = b[i + 96], b[i + 97], b[i + 98] | b[i + 99] << 8
        mid = struct.unpack_from("<i", b, i)[0]
        if 0 < mid < 10_000_000 and 1 <= d <= 31 and 1 <= m <= 12 and abs(y - year) <= 60 and mid not in seen:
            vals = struct.unpack_from("<25i", b, i + 4)
            if all(-2 <= v < 100_000_000 for v in vals[:17]):
                seen.add(mid)
                r = dict(message_id=mid, date=f"{y}-{m:02d}-{d:02d}", **dict(zip(_F, vals)))
                txt = folder / "messages" / f"message{mid}.txt"
                if txt.exists():
                    lines = txt.read_text(encoding="utf-8", errors="replace").split("\n", 1)
                    r["subject"] = plain(lines[0]).strip()
                    r["body"] = lines[1].strip() if len(lines) > 1 else ""
                out.append(r)
                i += 115
                continue
        i += 1
    return out
