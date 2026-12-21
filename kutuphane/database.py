"""SQLite bağlantısı, tablo tanımları ve örnek veriler."""
import sqlite3
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

DB_PATH = "library.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    title     TEXT NOT NULL,
    author    TEXT NOT NULL,
    item_type TEXT NOT NULL CHECK (item_type IN ('book', 'magazine', 'ebook')),
    copies    INTEGER NOT NULL CHECK (copies >= 1),
    extra     TEXT NOT NULL DEFAULT '',
    isbn      TEXT NOT NULL DEFAULT ''          -- kapak görseli için (isteğe bağlı)
);

CREATE TABLE IF NOT EXISTS members (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    member_type TEXT NOT NULL CHECK (member_type IN ('student', 'librarian', 'academic')),
    username    TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS loans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     INTEGER NOT NULL REFERENCES items(id),
    member_id   INTEGER NOT NULL REFERENCES members(id),
    borrow_date TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    return_date TEXT,                                   -- NULL = henüz iade edilmedi
    fine        REAL NOT NULL DEFAULT 0 CHECK (fine >= 0),
    fine_paid   INTEGER NOT NULL DEFAULT 0 CHECK (fine_paid IN (0, 1))
);

CREATE TABLE IF NOT EXISTS reservations (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id   INTEGER NOT NULL REFERENCES items(id),
    member_id INTEGER NOT NULL REFERENCES members(id),
    status    TEXT NOT NULL DEFAULT 'pending'
              CHECK (status IN ('pending', 'fulfilled', 'cancelled'))
);
"""


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = connect()
    with conn:
        # Giriş sistemi eklenmeden önceki eski şema varsa (demo verisi) sıfırdan kur.
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(members)")]
        if cols and "username" not in cols:
            conn.executescript(
                "DROP TABLE IF EXISTS reservations; DROP TABLE IF EXISTS loans;"
                "DROP TABLE IF EXISTS members; DROP TABLE IF EXISTS items;"
            )
        conn.executescript(SCHEMA)
        # Kapak (isbn) sütunu eklenmeden önce oluşturulmuş veritabanlarını koruyarak güncelle.
        if "isbn" not in [r["name"] for r in conn.execute("PRAGMA table_info(items)")]:
            conn.execute("ALTER TABLE items ADD COLUMN isbn TEXT NOT NULL DEFAULT ''")
            for title, isbn in SEED_ISBN.items():
                conn.execute("UPDATE items SET isbn = ? WHERE title = ? AND isbn = ''", (isbn, title))
        if conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            seed(conn)
    conn.close()


# Örnek materyallerin ISBN numaraları (kapak görselleri Open Library'den gelir).
SEED_ISBN = {
    "Clean Code": "9780132350884",
    "Design Patterns": "9780201633610",
    "Database System Concepts": "9780078022159",
    "Designing Data-Intensive Applications": "9781449373320",
}


def seed(conn):
    conn.executemany(
        "INSERT INTO items (title, author, item_type, copies, extra, isbn) VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("Clean Code", "Robert C. Martin", "book", 3, "464", SEED_ISBN.get("Clean Code", "")),
            ("Design Patterns", "Erich Gamma", "book", 1, "395", SEED_ISBN.get("Design Patterns", "")),
            ("Database System Concepts", "Abraham Silberschatz", "book", 2, "1376", SEED_ISBN.get("Database System Concepts", "")),
            ("Tutunamayanlar", "Oğuz Atay", "book", 2, "724", SEED_ISBN.get("Tutunamayanlar", "")),
            ("Bilim ve Teknik - Yapay Zeka Sayısı", "TÜBİTAK", "magazine", 3, "698", SEED_ISBN.get("Bilim ve Teknik - Yapay Zeka Sayısı", "")),
            ("Designing Data-Intensive Applications", "Martin Kleppmann", "ebook", 5, "PDF", SEED_ISBN.get("Designing Data-Intensive Applications", "")),
        ],
    )
    conn.executemany(
        "INSERT INTO members (name, email, member_type, username, password_hash) VALUES (?, ?, ?, ?, ?)",
        [
            (name, email, kind, user, generate_password_hash(pw))
            for name, email, kind, user, pw in [
                ("Elif Yılmaz", "elif@uni.edu.tr", "student", "elif", "elif123"),
                ("Ahmet Demir", "ahmet@uni.edu.tr", "student", "ahmet", "ahmet123"),
                ("Prof. Dr. Zeynep Kaya", "zeynep@uni.edu.tr", "academic", "zeynep", "zeynep123"),
                ("Murat Öztürk", "murat@uni.edu.tr", "librarian", "kutuphaneci", "kutuphane123"),
            ]
        ],
    )
    today = date.today()
    d = lambda days: (today + timedelta(days=days)).isoformat()
    # Ahmet "Design Patterns" kitabını 6 gün geciktirdi (tek kopya, şu an dışarıda)
    conn.execute(
        "INSERT INTO loans (item_id, member_id, borrow_date, due_date) VALUES (2, 2, ?, ?)",
        (d(-20), d(-6)),
    )
    # Elif zamanında okuyor
    conn.execute(
        "INSERT INTO loans (item_id, member_id, borrow_date, due_date) VALUES (1, 1, ?, ?)",
        (d(-4), d(10)),
    )
    # Zeynep "Design Patterns" için sırada
    conn.execute("INSERT INTO reservations (item_id, member_id) VALUES (2, 3)")
