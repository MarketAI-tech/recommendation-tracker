import re
from datetime import date, datetime, timedelta

import pandas as pd

from db import get_conn, rows_to_dicts
from parser import parse_recommendation
try:
    from upstox_feed import resolve_symbol_from_name
except Exception:
    resolve_symbol_from_name = None


def add_recommendation(data):
    with get_conn() as conn:
        existing = conn.execute(
            """
            SELECT id FROM recommendations
            WHERE recommendation_date = ? AND symbol = ? AND cmp = ? AND sl = ?
                AND COALESCE(tgt1, -1) = COALESCE(?, -1)
                AND COALESCE(tgt2, -1) = COALESCE(?, -1)
            """,
            (
                data.get("recommendation_date") or date.today().isoformat(),
                data["symbol"].upper().strip(),
                data["cmp"],
                data["sl"],
                data.get("tgt1"),
                data.get("tgt2"),
            ),
        ).fetchone()
        if existing:
            return existing["id"]
        cur = conn.execute(
            """
            INSERT INTO recommendations (
                recommendation_date, raw_message, category, period, action, symbol,
                stock_name, cmp, sl, tgt1, tgt2, source, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("recommendation_date") or date.today().isoformat(),
                data["raw_message"],
                data.get("category"),
                data.get("period"),
                data["action"],
                data["symbol"].upper().strip(),
                data["stock_name"],
                data["cmp"],
                data["sl"],
                data.get("tgt1"),
                data.get("tgt2"),
                data.get("source"),
                data.get("notes"),
            ),
        )
        rec_id = cur.lastrowid
    recalc_recommendation(rec_id)
    return rec_id


def delete_recommendation(rec_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM events WHERE recommendation_id = ?", (rec_id,))
        conn.execute("DELETE FROM recommendations WHERE id = ?", (rec_id,))


def update_recommendation(rec_id, data):
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE recommendations
            SET recommendation_date = ?, category = ?, period = ?, action = ?, symbol = ?,
                stock_name = ?, cmp = ?, sl = ?, tgt1 = ?, tgt2 = ?, source = ?, notes = ?
            WHERE id = ?
            """,
            (
                data["recommendation_date"],
                data.get("category"),
                data.get("period"),
                data["action"],
                data["symbol"].upper().strip(),
                data["stock_name"],
                data["cmp"],
                data["sl"],
                data.get("tgt1"),
                data.get("tgt2"),
                data.get("source"),
                data.get("notes"),
                rec_id,
            ),
        )
    recalc_recommendation(rec_id)


def cleanup_duplicate_recommendations():
    with get_conn() as conn:
        duplicate_rows = conn.execute(
            """
            SELECT MIN(id) AS keep_id, GROUP_CONCAT(id) AS ids
            FROM recommendations
            GROUP BY recommendation_date, symbol, cmp, sl, COALESCE(tgt1, -1), COALESCE(tgt2, -1)
            HAVING COUNT(*) > 1
            """
        ).fetchall()
        removed = 0
        for row in duplicate_rows:
            ids = [int(value) for value in row["ids"].split(",")]
            delete_ids = [rec_id for rec_id in ids if rec_id != row["keep_id"]]
            for rec_id in delete_ids:
                conn.execute("DELETE FROM events WHERE recommendation_id = ?", (rec_id,))
                conn.execute("DELETE FROM recommendations WHERE id = ?", (rec_id,))
                removed += 1
    return removed


def list_recommendations(status=None):
    where = ""
    params = []
    if status and status != "All":
        where = "WHERE status = ?"
        params.append(status)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM recommendations {where} ORDER BY recommendation_date DESC, id DESC",
            params,
        ).fetchall()
    return rows_to_dicts(rows)


def get_summary():
    with get_conn() as conn:
        recs = rows_to_dicts(conn.execute("SELECT * FROM recommendations").fetchall())
    total = len(recs)
    active = len([r for r in recs if r["status"] == "Active"])
    sl_hit = len([r for r in recs if r["sl_hit_date"]])
    tgt_hit = len([r for r in recs if r["tgt1_hit_date"] or r["tgt2_hit_date"]])
    completed = max(1, total - active)
    success_ratio = round((tgt_hit / completed) * 100, 2) if total else 0
    return {
        "total": total,
        "active": active,
        "sl_hit": sl_hit,
        "tgt_hit": tgt_hit,
        "success_ratio": success_ratio,
    }


def _find_col(columns, names):
    normalized = {str(c).strip().lower().replace(" ", "").replace("_", ""): c for c in columns}
    for name in names:
        key = name.lower().replace(" ", "").replace("_", "")
        if key in normalized:
            return normalized[key]
    return None


def import_recommendation_file(path):
    if str(path).lower().endswith(".txt"):
        return import_recommendation_text(path)

    df = pd.read_csv(path) if str(path).lower().endswith(".csv") else pd.read_excel(path)
    date_col = _find_col(df.columns, ["date", "recommendation_date", "recommendation date", "call_date", "call date"])
    message_col = _find_col(df.columns, ["message", "raw_message", "recommendation", "call", "text"])
    symbol_col = _find_col(df.columns, ["symbol", "tradingsymbol", "ticker"])
    stock_col = _find_col(df.columns, ["stock_name", "stock name", "stock", "company", "company_name"])
    action_col = _find_col(df.columns, ["action", "side", "buy_sell"])
    cmp_col = _find_col(df.columns, ["cmp", "entry", "entry_price"])
    sl_col = _find_col(df.columns, ["sl", "stoploss", "stop_loss"])
    tgt1_col = _find_col(df.columns, ["tgt1", "target1", "target_1", "target", "tgt"])
    tgt2_col = _find_col(df.columns, ["tgt2", "target2", "target_2"])
    category_col = _find_col(df.columns, ["category", "segment", "type"])
    period_col = _find_col(df.columns, ["period", "duration", "horizon"])
    source_col = _find_col(df.columns, ["source", "analyst", "advisor"])
    notes_col = _find_col(df.columns, ["notes", "remark", "remarks"])

    if not message_col and not all([date_col, symbol_col, stock_col, action_col, cmp_col, sl_col]):
        raise ValueError("Recommendation import requires either Date + Message columns, or Date, Symbol, Stock Name, Action, CMP, and SL columns.")

    imported = 0
    errors = []
    for index, row in df.iterrows():
        try:
            if message_col and pd.notna(row[message_col]):
                data = parse_recommendation(str(row[message_col]))
            else:
                data = {
                    "raw_message": "",
                    "category": _cell(row, category_col) or "POSITIONAL",
                    "period": _cell(row, period_col),
                    "action": (_cell(row, action_col) or "Buy").title(),
                    "symbol": _cell(row, symbol_col),
                    "stock_name": _cell(row, stock_col),
                    "cmp": float(row[cmp_col]),
                    "sl": float(row[sl_col]),
                    "tgt1": _optional_cell_float(row, tgt1_col),
                    "tgt2": _optional_cell_float(row, tgt2_col),
                    "source": _cell(row, source_col),
                }
                data["raw_message"] = f"{data['category']} {data['period']} {data['action']} {data['stock_name']} CMP {data['cmp']} SL {data['sl']} TGT {data.get('tgt1') or ''}"

            if date_col and pd.notna(row[date_col]):
                data["recommendation_date"] = pd.to_datetime(row[date_col]).date().isoformat()
            else:
                data["recommendation_date"] = date.today().isoformat()
            if symbol_col and pd.notna(row[symbol_col]):
                data["symbol"] = str(row[symbol_col]).strip().upper()
            if stock_col and pd.notna(row[stock_col]):
                data["stock_name"] = str(row[stock_col]).strip()
            data["symbol"] = _resolve_symbol(data.get("symbol"), data.get("stock_name"))
            if notes_col and pd.notna(row[notes_col]):
                data["notes"] = str(row[notes_col]).strip()
            add_recommendation(data)
            imported += 1
        except Exception as exc:
            errors.append(f"Row {index + 2}: {exc}")

    recalc_all()
    return imported, errors


def import_recommendation_text(path):
    text = open(path, "r", encoding="utf-8", errors="replace").read()
    entries = _extract_whatsapp_entries(text)
    imported = 0
    errors = []
    for index, (date_text, message) in enumerate(entries, start=1):
        try:
            data = parse_recommendation(message)
            data["recommendation_date"] = _parse_chat_date(date_text)
            data["symbol"] = _resolve_symbol(data.get("symbol"), data.get("stock_name"))
            add_recommendation(data)
            imported += 1
        except Exception as exc:
            errors.append(f"Entry {index}: {exc}")
    recalc_all()
    return imported, errors


def _extract_whatsapp_entries(text):
    pattern = re.compile(
        r"\[(?P<date>\d{1,2}/\d{1,2}/\d{2,4})[^\]]*\]\s*[^:]+:\s*(?P<msg>.*?)(?=\n\s*\[\d{1,2}/\d{1,2}/\d{2,4}[^\]]*\]\s*[^:]+:|\Z)",
        re.S,
    )
    entries = []
    for match in pattern.finditer(text):
        msg = " ".join(match.group("msg").split())
        if "CMP" in msg.upper() and "SL" in msg.upper() and "TGT" in msg.upper():
            entries.append((match.group("date"), msg))
    return entries


def _parse_chat_date(value):
    for fmt in ("%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return date.today().isoformat()


def _resolve_symbol(symbol, stock_name):
    symbol = (symbol or "").strip().upper()
    if resolve_symbol_from_name and stock_name:
        try:
            resolved = resolve_symbol_from_name(stock_name)
            if resolved:
                return resolved.upper()
        except Exception:
            pass
    return symbol


def _cell(row, col):
    if not col or pd.isna(row[col]):
        return ""
    return str(row[col]).strip()


def _optional_cell_float(row, col):
    if not col or pd.isna(row[col]) or row[col] == "":
        return None
    return float(row[col])


def import_price_file(path, source="CSV/Bhavcopy"):
    df = pd.read_csv(path) if str(path).lower().endswith(".csv") else pd.read_excel(path)
    symbol_col = _find_col(df.columns, ["symbol", "tradingsymbol", "ticker", "scrip", "SC_NAME"])
    date_col = _find_col(df.columns, ["date", "timestamp", "tradingdate", "price_date", "TradDt"])
    high_col = _find_col(df.columns, ["high", "high_price", "HIGH_PRICE", "HIGH"])
    low_col = _find_col(df.columns, ["low", "low_price", "LOW_PRICE", "LOW"])
    close_col = _find_col(df.columns, ["close", "close_price", "CLOSE_PRICE", "last", "ltp", "LTP"])
    open_col = _find_col(df.columns, ["open", "open_price", "OPEN_PRICE", "OPEN"])
    volume_col = _find_col(df.columns, ["volume", "ttl_trd_qnty", "NO_OF_SHRS"])

    required = [symbol_col, date_col, high_col, low_col, close_col]
    if any(col is None for col in required):
        raise ValueError("Price import requires Symbol, Date, High, Low, and Close columns.")

    rows = []
    for _, row in df.iterrows():
        symbol = str(row[symbol_col]).strip().upper()
        if not symbol or symbol == "NAN":
            continue
        rows.append(
            (
                symbol,
                pd.to_datetime(row[date_col]).date().isoformat(),
                float(row[open_col]) if open_col and pd.notna(row[open_col]) else None,
                float(row[high_col]),
                float(row[low_col]),
                float(row[close_col]),
                float(row[volume_col]) if volume_col and pd.notna(row[volume_col]) else None,
                source,
            )
        )

    with get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO prices (symbol, price_date, open, high, low, close, volume, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, price_date) DO UPDATE SET
                open = excluded.open,
                high = excluded.high,
                low = excluded.low,
                close = excluded.close,
                volume = excluded.volume,
                source = excluded.source
            """,
            rows,
        )

    recalc_all()
    return len(rows)


def recalc_all():
    with get_conn() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM recommendations").fetchall()]
    for rec_id in ids:
        recalc_recommendation(rec_id)


def recalc_recommendation(rec_id):
    with get_conn() as conn:
        rec = conn.execute("SELECT * FROM recommendations WHERE id = ?", (rec_id,)).fetchone()
        if not rec:
            return
        conn.execute("DELETE FROM events WHERE recommendation_id = ?", (rec_id,))
        prices = conn.execute(
            "SELECT * FROM prices WHERE symbol = ? AND price_date >= ? ORDER BY price_date ASC",
            (rec["symbol"].upper(), rec["recommendation_date"]),
        ).fetchall()

        sl_hit_date = None
        tgt1_hit_date = None
        tgt2_hit_date = None
        current_price = rec["current_price"]
        last_price_date = rec["last_price_date"]
        history_needed = False

        if prices:
            latest = prices[-1]
            current_price = latest["close"]
            last_price_date = latest["price_date"]

            recommendation_day = datetime.fromisoformat(rec["recommendation_date"]).date()
            first_price_day = datetime.fromisoformat(prices[0]["price_date"]).date()
            history_needed = first_price_day > recommendation_day + timedelta(days=7)

        scan_prices = [] if history_needed else prices
        for price in scan_prices:
            if rec["action"].lower() == "buy":
                sl_hit = price["low"] <= rec["sl"]
                tgt1_hit = rec["tgt1"] is not None and price["high"] >= rec["tgt1"]
                tgt2_hit = rec["tgt2"] is not None and price["high"] >= rec["tgt2"]
            else:
                sl_hit = price["high"] >= rec["sl"]
                tgt1_hit = rec["tgt1"] is not None and price["low"] <= rec["tgt1"]
                tgt2_hit = rec["tgt2"] is not None and price["low"] <= rec["tgt2"]

            if sl_hit and not sl_hit_date:
                sl_hit_date = price["price_date"]
                _insert_event(conn, rec_id, price["price_date"], "SL Hit", rec["sl"])
            if tgt1_hit and not tgt1_hit_date:
                tgt1_hit_date = price["price_date"]
                _insert_event(conn, rec_id, price["price_date"], "TGT1 Hit", rec["tgt1"])
            if tgt2_hit and not tgt2_hit_date:
                tgt2_hit_date = price["price_date"]
                _insert_event(conn, rec_id, price["price_date"], "TGT2 Hit", rec["tgt2"])

        status = "Active"
        closed_date = None
        if history_needed:
            status = "History Needed"
        else:
            if sl_hit_date:
                status = "SL Hit"
                closed_date = sl_hit_date
            if tgt1_hit_date:
                status = "TGT1 Hit"
                closed_date = tgt1_hit_date
            if tgt2_hit_date:
                status = "TGT2 Hit"
                closed_date = tgt2_hit_date

        conn.execute(
            """
            UPDATE recommendations
            SET status = ?, current_price = ?, last_price_date = ?, sl_hit_date = ?,
                tgt1_hit_date = ?, tgt2_hit_date = ?, closed_date = ?
            WHERE id = ?
            """,
            (
                status,
                current_price,
                last_price_date,
                sl_hit_date,
                tgt1_hit_date,
                tgt2_hit_date,
                closed_date,
                rec_id,
            ),
        )


def _insert_event(conn, rec_id, event_date, event_type, event_price):
    conn.execute(
        """
        INSERT OR IGNORE INTO events (recommendation_id, event_date, event_type, event_price, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (rec_id, event_date, event_type, event_price, "Auto detected from daily high/low"),
    )


def recent_events(limit=20):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT e.*, r.symbol, r.stock_name
            FROM events e
            JOIN recommendations r ON r.id = e.recommendation_id
            ORDER BY e.event_date DESC, e.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return rows_to_dicts(rows)
