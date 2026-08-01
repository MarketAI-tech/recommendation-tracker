import csv
import io
import os
from datetime import date
from pathlib import Path

import pandas as pd
from flask import Flask, Response, flash, redirect, render_template, request, url_for

from db import get_conn, init_db
from parser import parse_recommendation
from tracker import (
    add_recommendation,
    delete_recommendation,
    get_summary,
    import_price_file,
    import_recommendation_file,
    list_recommendations,
    recent_events,
    recalc_all,
    update_recommendation,
)
from upstox_feed import fetch_daily_ohlc, fetch_ltp

app = Flask(__name__)
app.secret_key = os.environ.get("TRACKER_SECRET_KEY", "change-me-local")
UPLOAD_DIR = Path(__file__).resolve().parent / "data" / "uploads"
TOKEN_PATH = Path(__file__).resolve().parent / "data" / "upstox_token.txt"


@app.before_request
def ensure_db():
    init_db()


@app.route("/")
def index():
    status = request.args.get("status", "All")
    return render_template(
        "index.html",
        summary=get_summary(),
        recommendations=list_recommendations(status),
        events=recent_events(),
        selected_status=status,
        has_saved_token=bool(_read_saved_token()),
    )


@app.route("/parse", methods=["POST"])
def parse_message():
    message = request.form.get("message", "")
    try:
        parsed = parse_recommendation(message)
        parsed["recommendation_date"] = request.form.get("recommendation_date")
        return render_template("review.html", parsed=parsed)
    except Exception as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))


@app.route("/recommendations", methods=["POST"])
def create_recommendation():
    data = {
        "recommendation_date": request.form.get("recommendation_date"),
        "raw_message": request.form.get("raw_message", ""),
        "category": request.form.get("category"),
        "period": request.form.get("period"),
        "action": request.form.get("action"),
        "symbol": request.form.get("symbol", ""),
        "stock_name": request.form.get("stock_name", ""),
        "cmp": float(request.form.get("cmp")),
        "sl": float(request.form.get("sl")),
        "tgt1": _optional_float(request.form.get("tgt1")),
        "tgt2": _optional_float(request.form.get("tgt2")),
        "source": request.form.get("source"),
        "notes": request.form.get("notes"),
    }
    add_recommendation(data)
    flash("Recommendation saved. Status will update after price data is available.", "success")
    return redirect(url_for("index"))


@app.route("/recommendations/import", methods=["POST"])
def import_recommendations():
    file = request.files.get("recommendation_file")
    if not file or not file.filename:
        flash("Please select a recommendation CSV, Excel, or text file.", "error")
        return redirect(url_for("index"))

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    target = UPLOAD_DIR / safe_name
    file.save(target)
    try:
        imported, errors = import_recommendation_file(target)
        flash(f"{imported} recommendations imported.", "success")
        if errors:
            flash("Some rows were skipped: " + " | ".join(errors[:5]), "error")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("index"))


@app.route("/recommendations/<int:rec_id>/delete", methods=["POST"])
def delete_recommendation_route(rec_id):
    delete_recommendation(rec_id)
    flash("Recommendation deleted.", "success")
    return redirect(url_for("index"))


@app.route("/recommendations/<int:rec_id>/edit")
def edit_recommendation(rec_id):
    with get_conn() as conn:
        rec = conn.execute("SELECT * FROM recommendations WHERE id = ?", (rec_id,)).fetchone()
    if not rec:
        flash("Recommendation not found.", "error")
        return redirect(url_for("index"))
    return render_template("edit.html", rec=dict(rec))


@app.route("/recommendations/<int:rec_id>/edit", methods=["POST"])
def update_recommendation_route(rec_id):
    data = {
        "recommendation_date": request.form.get("recommendation_date"),
        "category": request.form.get("category"),
        "period": request.form.get("period"),
        "action": request.form.get("action"),
        "symbol": request.form.get("symbol", ""),
        "stock_name": request.form.get("stock_name", ""),
        "cmp": float(request.form.get("cmp")),
        "sl": float(request.form.get("sl")),
        "tgt1": _optional_float(request.form.get("tgt1")),
        "tgt2": _optional_float(request.form.get("tgt2")),
        "source": request.form.get("source"),
        "notes": request.form.get("notes"),
    }
    update_recommendation(rec_id, data)
    flash("Recommendation updated. Run the historical price fetch after correcting a symbol.", "success")
    return redirect(url_for("index"))


@app.route("/symbols/missing.csv")
def download_missing_symbols():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "recommendation_id",
            "recommendation_date",
            "stock_name",
            "current_symbol",
            "corrected_symbol",
            "status",
            "current_price",
            "last_price_date",
        ]
    )
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT r.id, r.recommendation_date, r.stock_name, r.symbol, r.status,
                r.current_price, r.last_price_date, COUNT(p.id) AS price_rows
            FROM recommendations r
            LEFT JOIN prices p ON p.symbol = r.symbol
            GROUP BY r.id
            HAVING price_rows = 0 OR r.current_price IS NULL
            ORDER BY r.recommendation_date, r.stock_name
            """
        ).fetchall()
    for row in rows:
        writer.writerow(
            [
                row["id"],
                row["recommendation_date"],
                row["stock_name"],
                row["symbol"],
                "",
                row["status"],
                row["current_price"] or "",
                row["last_price_date"] or "",
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=symbol_review_list.csv"},
    )


@app.route("/symbols/import", methods=["POST"])
def import_symbol_corrections():
    file = request.files.get("symbol_file")
    if not file or not file.filename:
        flash("Please select a completed symbol review CSV or Excel file.", "error")
        return redirect(url_for("index"))

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = UPLOAD_DIR / Path(file.filename).name
    file.save(target)
    try:
        updated = _apply_symbol_corrections(target)
        recalc_all()
        flash(f"{updated} symbol corrections imported.", "success")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("index"))


@app.route("/reports/client.html")
def download_client_report():
    context = _build_report_context()
    html = render_template("client_report.html", **context)
    filename = f"recommendation_performance_report_{date.today().isoformat()}.html"
    return Response(
        html,
        mimetype="text/html",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/prices/import", methods=["POST"])
def import_prices():
    file = request.files.get("price_file")
    if not file or not file.filename:
        flash("Please select a CSV or Excel price file.", "error")
        return redirect(url_for("index"))

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename).name
    target = UPLOAD_DIR / safe_name
    file.save(target)
    try:
        count = import_price_file(target)
        flash(f"{count} price rows imported and recommendations recalculated.", "success")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("index"))


@app.route("/prices/data-api", methods=["POST"])
def import_data_api():
    typed_token = request.form.get("api_token", "").strip()
    if typed_token and request.form.get("save_token") == "on":
        _save_token(typed_token)
    token = typed_token or _read_saved_token() or os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    fallback_days = int(request.form.get("days", 10))
    if not token:
        flash("Please enter or save a data API access token.", "error")
        return redirect(url_for("index"))

    with get_conn() as conn:
        symbol_rows = conn.execute(
            """
            SELECT symbol, MIN(recommendation_date) AS from_date
            FROM recommendations
            WHERE symbol IS NOT NULL AND symbol != ''
            GROUP BY symbol
            ORDER BY symbol
            """
        ).fetchall()

    imported = 0
    ltp_updated = 0
    errors = []
    for item in symbol_rows:
        symbol = item["symbol"]
        from_date = item["from_date"]
        try:
            rows = fetch_daily_ohlc(symbol, token, days=fallback_days, from_date=from_date)
            with get_conn() as conn:
                conn.executemany(
                    """
                    INSERT INTO prices (symbol, price_date, open, high, low, close, volume, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'Data API')
                    ON CONFLICT(symbol, price_date) DO UPDATE SET
                        open = excluded.open,
                        high = excluded.high,
                        low = excluded.low,
                        close = excluded.close,
                        volume = excluded.volume,
                        source = excluded.source
                    """,
                    [
                        (
                            row["symbol"],
                            row["date"],
                            row["open"],
                            row["high"],
                            row["low"],
                            row["close"],
                            row["volume"],
                        )
                        for row in rows
                    ],
                )
            imported += len(rows)
        except Exception as exc:
            errors.append(f"{symbol} daily: {exc}")

        try:
            ltp = fetch_ltp(symbol, token)
            with get_conn() as conn:
                conn.execute(
                    """
                    UPDATE recommendations
                    SET current_price = ?, last_price_date = DATE('now')
                    WHERE symbol = ?
                    """,
                    (ltp, symbol),
                )
            ltp_updated += 1
        except Exception as exc:
            errors.append(f"{symbol} LTP: {exc}")

    recalc_all()
    if imported or ltp_updated:
        flash(f"{imported} daily candles imported and {ltp_updated} symbols updated with live LTP.", "success")
    if errors:
        flash("Some symbols failed: " + " | ".join(errors[:5]), "error")
    return redirect(url_for("index"))


@app.route("/recalculate", methods=["POST"])
def recalculate():
    recalc_all()
    flash("All recommendations recalculated.", "success")
    return redirect(url_for("index"))


def _optional_float(value):
    return float(value) if value not in (None, "") else None


def _read_saved_token():
    if TOKEN_PATH.exists():
        return TOKEN_PATH.read_text(encoding="utf-8").strip()
    return ""


def _save_token(token):
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(token.strip(), encoding="utf-8")


def _apply_symbol_corrections(path):
    if str(path).lower().endswith(".csv"):
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    else:
        df = pd.read_excel(path, dtype=str, keep_default_na=False)
    normalized = {
        str(col).strip().lower().replace("\ufeff", "").replace(" ", "_"): col
        for col in df.columns
    }
    id_col = normalized.get("recommendation_id") or normalized.get("id")
    corrected_col = (
        normalized.get("corrected_symbol")
        or normalized.get("new_symbol")
        or normalized.get("symbol")
        or normalized.get("current_symbol")
    )
    fallback_col = normalized.get("current_symbol")
    if not id_col or not corrected_col:
        raise ValueError("File must contain recommendation_id and corrected_symbol columns.")

    updated = 0
    with get_conn() as conn:
        for _, row in df.iterrows():
            raw_id = str(row[id_col]).strip()
            corrected = str(row[corrected_col]).strip().upper()
            if not corrected and fallback_col:
                corrected = str(row[fallback_col]).strip().upper()
            if not raw_id or not corrected:
                continue
            try:
                rec_id = int(float(raw_id))
            except ValueError:
                continue
            cur = conn.execute(
                """
                UPDATE recommendations
                SET symbol = ?, status = 'Active', sl_hit_date = NULL, tgt1_hit_date = NULL,
                    tgt2_hit_date = NULL, closed_date = NULL
                WHERE id = ?
                """,
                (corrected, rec_id),
            )
            if cur.rowcount:
                conn.execute("DELETE FROM events WHERE recommendation_id = ?", (rec_id,))
                updated += 1
    return updated


def _build_report_context():
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM recommendations ORDER BY recommendation_date").fetchall()]

    total = len(rows)
    active = len([r for r in rows if r["status"] == "Active"])
    history_needed = len([r for r in rows if r["status"] == "History Needed"])
    target_hit = len([r for r in rows if r["tgt1_hit_date"] or r["tgt2_hit_date"]])
    sl_hit = len([r for r in rows if r["sl_hit_date"]])
    measured = max(1, target_hit + sl_hit)
    success_ratio = round((target_hit / measured) * 100, 1) if total else 0

    completed = []
    for row in rows:
        exit_price = None
        exit_date = None
        if row["tgt2_hit_date"] and row["tgt2"]:
            exit_price = row["tgt2"]
            exit_date = row["tgt2_hit_date"]
        elif row["tgt1_hit_date"] and row["tgt1"]:
            exit_price = row["tgt1"]
            exit_date = row["tgt1_hit_date"]
        elif row["sl_hit_date"]:
            exit_price = row["sl"]
            exit_date = row["sl_hit_date"]
        if exit_price:
            multiplier = 1 if row["action"].lower() == "buy" else -1
            return_pct = round(((exit_price - row["cmp"]) / row["cmp"]) * 100 * multiplier, 2)
            item = dict(row)
            item["exit_price"] = exit_price
            item["exit_date"] = exit_date
            item["return_pct"] = return_pct
            completed.append(item)

    winners = sorted([r for r in completed if r["return_pct"] > 0], key=lambda r: r["return_pct"], reverse=True)[:8]
    closed_recent = sorted(completed, key=lambda r: r["exit_date"] or "", reverse=True)[:12]
    avg_return = round(sum(r["return_pct"] for r in completed) / len(completed), 2) if completed else 0

    return {
        "generated_on": date.today().strftime("%d %b %Y"),
        "total": total,
        "active": active,
        "history_needed": history_needed,
        "target_hit": target_hit,
        "sl_hit": sl_hit,
        "success_ratio": success_ratio,
        "avg_return": avg_return,
        "winners": winners,
        "closed_recent": closed_recent,
    }


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5055, debug=True)
