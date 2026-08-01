import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "tracker.db"


def get_conn():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS recommendations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                recommendation_date TEXT NOT NULL,
                raw_message TEXT NOT NULL,
                category TEXT,
                period TEXT,
                action TEXT NOT NULL,
                symbol TEXT NOT NULL,
                stock_name TEXT NOT NULL,
                cmp REAL NOT NULL,
                sl REAL NOT NULL,
                tgt1 REAL,
                tgt2 REAL,
                source TEXT,
                status TEXT NOT NULL DEFAULT 'Active',
                current_price REAL,
                last_price_date TEXT,
                sl_hit_date TEXT,
                tgt1_hit_date TEXT,
                tgt2_hit_date TEXT,
                closed_date TEXT,
                notes TEXT
            );

            CREATE TABLE IF NOT EXISTS prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                price_date TEXT NOT NULL,
                open REAL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL,
                source TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(symbol, price_date)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recommendation_id INTEGER NOT NULL,
                event_date TEXT NOT NULL,
                event_type TEXT NOT NULL,
                event_price REAL NOT NULL,
                note TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(recommendation_id, event_type),
                FOREIGN KEY(recommendation_id) REFERENCES recommendations(id)
            );
            """
        )


def rows_to_dicts(rows):
    return [dict(row) for row in rows]
