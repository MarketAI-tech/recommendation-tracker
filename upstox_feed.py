from datetime import date, timedelta

import pandas as pd
import requests


INSTRUMENT_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.csv.gz"
_INSTRUMENTS = None


def load_instruments():
    global _INSTRUMENTS
    if _INSTRUMENTS is not None:
        return _INSTRUMENTS
    df = pd.read_csv(INSTRUMENT_URL)
    _INSTRUMENTS = df[(df["exchange"] == "NSE_EQ") & (df["instrument_type"] == "EQUITY")].copy()
    return _INSTRUMENTS


def resolve_instrument_key(symbol):
    df = load_instruments()
    match = df[df["tradingsymbol"].str.upper() == symbol.upper()]
    if match.empty:
        return None
    return match.iloc[0]["instrument_key"]


def resolve_symbol_from_name(stock_name):
    df = load_instruments()
    cleaned = _normalize_name(stock_name)
    if not cleaned:
        return ""

    exact_symbol = df[df["tradingsymbol"].str.upper() == cleaned]
    if not exact_symbol.empty:
        return exact_symbol.iloc[0]["tradingsymbol"]

    normalized_symbols = df["tradingsymbol"].fillna("").map(_normalize_name)
    exact_normalized_symbol = df[normalized_symbols == cleaned]
    if not exact_normalized_symbol.empty:
        return exact_normalized_symbol.iloc[0]["tradingsymbol"]

    names = df["name"].fillna("").map(_normalize_name)
    exact_name = df[names == cleaned]
    if not exact_name.empty:
        return exact_name.iloc[0]["tradingsymbol"]

    contains_mask = names.str.contains(cleaned, regex=False) | names.apply(lambda name: bool(name) and name in cleaned)
    contains_mask = contains_mask & (names.str.len() > 4)
    contains_name = df[contains_mask]
    if not contains_name.empty:
        return contains_name.iloc[0]["tradingsymbol"]

    words = [word for word in cleaned.split() if len(word) > 2]
    if words:
        mask = names.apply(lambda value: sum(1 for word in words if word in value.split()) >= max(1, min(3, len(words))))
        word_match = df[mask]
        if not word_match.empty:
            return word_match.iloc[0]["tradingsymbol"]
    return ""


def _normalize_name(value):
    text = str(value or "").upper()
    for old, new in {"&": " AND ", ".": " ", "-": " ", "'": " "}.items():
        text = text.replace(old, new)
    words = [word for word in text.split() if word not in {"LTD", "LIMITED", "THE", "CO", "COMPANY"}]
    return " ".join(words)


def fetch_daily_ohlc(symbol, token, days=7, from_date=None, to_date=None):
    instrument_key = resolve_instrument_key(symbol)
    if not instrument_key:
        raise ValueError(f"Instrument key not found for {symbol}.")

    to_date = to_date or date.today().isoformat()
    from_date = from_date or (date.today() - timedelta(days=days)).isoformat()
    url = f"https://api.upstox.com/v2/historical-candle/{instrument_key}/day/{to_date}/{from_date}"
    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    response = requests.get(url, headers=headers, timeout=20)
    response.raise_for_status()

    candles = response.json().get("data", {}).get("candles", [])
    rows = []
    for candle in candles:
        rows.append(
            {
                "symbol": symbol.upper(),
                "date": pd.to_datetime(candle[0]).date().isoformat(),
                "open": candle[1],
                "high": candle[2],
                "low": candle[3],
                "close": candle[4],
                "volume": candle[5] if len(candle) > 5 else None,
            }
        )
    return rows


def fetch_ltp(symbol, token):
    instrument_key = resolve_instrument_key(symbol)
    if not instrument_key:
        raise ValueError(f"Instrument key not found for {symbol}.")

    headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
    response = requests.get(
        "https://api.upstox.com/v2/market-quote/ltp",
        params={"instrument_key": instrument_key},
        headers=headers,
        timeout=20,
    )
    response.raise_for_status()
    data = response.json().get("data", {})
    quote = data.get(instrument_key) or data.get(f"NSE_EQ:{symbol.upper()}")
    if not quote or quote.get("last_price") is None:
        raise ValueError(f"LTP was not available for {symbol}.")
    return float(quote["last_price"])
