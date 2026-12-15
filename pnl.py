#!/usr/bin/env python3
"""Toby Terminal P/L feed.

Reads your Alpaca paper account and prints a small JSON summary that the
iPhone widget reads. The keys come from the APCA_API_KEY_ID and
APCA_API_SECRET_KEY environment variables (GitHub secrets). They are never
printed or saved, and the account number is left out on purpose.

Optional: set START_EQUITY (a GitHub variable or secret) if you want total P/L
measured from a different starting balance than the account's first day.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
    NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # no tz database: fall back to UTC dates
    NEW_YORK = timezone.utc

BASE = os.environ.get("APCA_API_BASE_URL", "https://paper-api.alpaca.markets").rstrip("/")
KEY = os.environ.get("APCA_API_KEY_ID", "")
SECRET = os.environ.get("APCA_API_SECRET_KEY", "")
START_OVERRIDE = os.environ.get("START_EQUITY", "").strip()
MAX_POSITIONS = 30
CHART_DAYS = 30
# OCC option symbol, e.g. AAPL261218C00250000
OCC = re.compile(r"^([A-Z.]{1,6})(\d{2})(\d{2})(\d{2})([CP])(\d{8})$")


def get(path, **params):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "APCA-API-KEY-ID": KEY,
        "APCA-API-SECRET-KEY": SECRET,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def money(x):
    return round(x, 2)


def describe(symbol, asset_class):
    """Returns (label, underlying, kind, expiry) for a position."""
    if asset_class == "us_option":
        m = OCC.match(symbol)
        if m:
            root, _yy, mm, dd, cp, strike = m.groups()
            k = f"{int(strike) / 1000:g}"
            return f"{root} {k}{cp}", root, "option", f"{int(mm)}/{int(dd)}"
        return symbol, symbol, "option", None
    if asset_class == "crypto":
        return symbol, symbol, "crypto", None
    return symbol, symbol, "stock", None


def main():
    if not KEY or not SECRET:
        sys.exit("Add APCA_API_KEY_ID and APCA_API_SECRET_KEY as repository secrets.")

    try:
        acct = get("/v2/account")
        clock = get("/v2/clock")
        positions = get("/v2/positions")
        hist = get("/v2/account/portfolio/history", period="all", timeframe="1D")
    except urllib.error.HTTPError as err:
        sys.exit(f"Alpaca answered {err.code}. Check that the secrets hold your PAPER keys.")

    try:
        intra = get("/v2/account/portfolio/history", period="1D", timeframe="15Min")
    except Exception:
        intra = {}

    equity = num(acct.get("equity"))
    last_equity = num(acct.get("last_equity"))
    now = datetime.now(timezone.utc)
    today_ny = now.astimezone(NEW_YORK).strftime("%Y-%m-%d")

    days = []
    for stamp, value in zip(hist.get("timestamp") or [], hist.get("equity") or []):
        if value is None or num(value) <= 0:
            continue
        day = datetime.fromtimestamp(stamp, timezone.utc).astimezone(NEW_YORK).strftime("%Y-%m-%d")
        days.append([day, num(value)])
    if days and days[-1][0] == today_ny:
        days[-1][1] = equity
    elif equity > 0:
        days.append([today_ny, equity])

    if START_OVERRIDE:
        start, start_date = num(START_OVERRIDE), None
    elif days:
        start_date, start = days[0]
    else:
        start, start_date = (num(hist.get("base_value")) or equity), None

    today = [money(num(v)) for v in (intra.get("equity") or []) if v is not None and num(v) > 0]

    rows = []
    for p in positions:
        label, under, kind, exp = describe(p.get("symbol", ""), p.get("asset_class", "us_equity"))
        rows.append({
            "sym": p.get("symbol", ""),
            "label": label,
            "under": under,
            "kind": kind,
            "exp": exp,
            "side": p.get("side", "long"),
            "qty": num(p.get("qty")),
            "value": money(num(p.get("market_value"))),
            "pl": money(num(p.get("unrealized_pl"))),
            "pct": round(num(p.get("unrealized_plpc")), 4),
            "dayPL": money(num(p.get("unrealized_intraday_pl"))),
        })
    rows.sort(key=lambda r: abs(r["pl"]), reverse=True)

    out = {
        "v": 1,
        "asOf": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "marketOpen": bool(clock.get("is_open")),
        "nextOpen": clock.get("next_open"),
        "nextClose": clock.get("next_close"),
        "equity": money(equity),
        "start": money(start),
        "startDate": start_date,
        "totalPL": money(equity - start),
        "totalPct": round(equity / start - 1, 5) if start else 0,
        "dayPL": money(equity - last_equity),
        "dayPct": round(equity / last_equity - 1, 5) if last_equity else 0,
        "cash": money(num(acct.get("cash"))),
        "count": len(rows),
        "positions": rows[:MAX_POSITIONS],
        "days": [{"d": d, "e": money(e)} for d, e in days[-CHART_DAYS:]],
        "today": today,
    }
    json.dump(out, sys.stdout, separators=(",", ":"))


if __name__ == "__main__":
    main()
