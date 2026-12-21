"""Kütüphane Yönetim Sistemi - Flask uygulaması (rotalar + iş kuralları)."""
import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from functools import wraps

from flask import (Flask, flash, g, redirect, render_template, request, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from database import connect, init_db
from models import (ITEM_TYPES, MEMBER_TYPES, LibraryError, make_item,
                    make_member)

app = Flask(__name__)
app.secret_key = "ders-projesi"


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.before_request
def load_user():
    """Oturumdaki üyeyi yükler; giriş yapılmamışsa giriş sayfasına yönlendirir."""
    g.user = None
    if session.get("member_id"):
        try:
            g.user = get_member(session["member_id"])
        except LibraryError:
            session.clear()
    if g.user is None and request.endpoint not in ("login", None):
        return redirect(url_for("login"))


def staff_only(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not g.user.is_staff:
            flash("Bu işlem için kütüphaneci yetkisi gerekir.", "error")
            return redirect(url_for("home"))
        return view(*args, **kwargs)
    return wrapper


# ------------------------------------------------------------ yardımcılar
def parse_date(text):
    """Boşsa bugün; gelecekteki tarihleri reddeder."""
    try:
        d = date.fromisoformat(text) if text else date.today()
    except ValueError:
        raise LibraryError("Geçersiz tarih.")
    if d > date.today():
        raise LibraryError("Tarih bugünden ileri olamaz.")
    return d


def get_item(item_id):
    r = db().execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if r is None:
        raise LibraryError("Materyal bulunamadı.")
    return make_item(r["item_type"], r["id"], r["title"], r["author"], r["copies"], r["extra"])


def get_member(member_id):
    r = db().execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if r is None:
        raise LibraryError("Üye bulunamadı.")
    return make_member(r["member_type"], r["id"], r["name"], r["email"])


def free_copies(item):
    """Rafta kalan kopya = toplam kopya - iade edilmemiş ödünçler."""
    out = db().execute(
        "SELECT COUNT(*) FROM loans WHERE item_id = ? AND return_date IS NULL", (item.id,)
    ).fetchone()[0]
    return item.copies - out


def queue(item_id):
    """Bekleyen rezervasyonların üye id'leri (ilk gelen ilk sırada)."""
    rows = db().execute(
        "SELECT member_id FROM reservations WHERE item_id = ? AND status = 'pending' ORDER BY id",
        (item_id,),
    ).fetchall()
    return [r["member_id"] for r in rows]


def can_borrow_now(free, waiting, member_id):
    """Boş kopyalar önce sıradakilere ayrılır (FIFO)."""
    if member_id in waiting:
        return waiting.index(member_id) < free
    return free > len(waiting)


def overdue_days(loan_row):
    end = date.fromisoformat(loan_row["return_date"]) if loan_row["return_date"] else date.today()
    return max(0, (end - date.fromisoformat(loan_row["due_date"])).days)


# --------------------------------------------------------------- iş kuralları
def do_borrow(item_id, member_id, date_text):
    item, member = get_item(item_id), get_member(member_id)
    if member.is_staff:
        raise LibraryError("Kütüphaneciler ödünç alamaz.")
    borrow_date = parse_date(date_text)
    conn = db()

    unpaid = conn.execute(
        "SELECT COALESCE(SUM(fine), 0) FROM loans WHERE member_id = ? AND fine > 0 AND fine_paid = 0",
        (member_id,),
    ).fetchone()[0]
    if unpaid > 0:
        raise LibraryError(f"{member.name} için {unpaid:.2f} TL ödenmemiş ceza var. Önce ceza ödenmeli.")

    active = conn.execute(
        "SELECT COUNT(*) FROM loans WHERE member_id = ? AND return_date IS NULL", (member_id,)
    ).fetchone()[0]
    if active >= member.max_loans:
        raise LibraryError(f"{member.name} en fazla {member.max_loans} materyal ödünç alabilir.")

    if conn.execute(
        "SELECT 1 FROM loans WHERE member_id = ? AND item_id = ? AND return_date IS NULL",
        (member_id, item_id),
    ).fetchone():
        raise LibraryError("Bu materyal zaten bu üyede.")

    if not can_borrow_now(free_copies(item), queue(item_id), member_id):
        raise LibraryError("Stokta boş kopya yok (ya da sıra başka üyede). Rezervasyon yapabilirsiniz.")

    due = borrow_date + timedelta(days=item.loan_days(member))
    conn.execute(
        "INSERT INTO loans (item_id, member_id, borrow_date, due_date) VALUES (?, ?, ?, ?)",
        (item_id, member_id, borrow_date.isoformat(), due.isoformat()),
    )
    conn.execute(
        "UPDATE reservations SET status = 'fulfilled' "
        "WHERE item_id = ? AND member_id = ? AND status = 'pending'",
        (item_id, member_id),
    )
    return f"'{item.title}' ödünç verildi. Son iade tarihi: {due.isoformat()}"


def do_return(loan_id, date_text):
    conn = db()
    loan = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if loan is None or loan["return_date"] is not None:
        raise LibraryError("Ödünç kaydı bulunamadı ya da zaten iade edilmiş.")
    return_date = parse_date(date_text)
    if return_date < date.fromisoformat(loan["borrow_date"]):
        raise LibraryError("İade tarihi ödünç tarihinden önce olamaz.")

    item, member = get_item(loan["item_id"]), get_member(loan["member_id"])
    days = max(0, (return_date - date.fromisoformat(loan["due_date"])).days)
    fine = item.late_fee(days, member)
    conn.execute(
        "UPDATE loans SET return_date = ?, fine = ? WHERE id = ?",
        (return_date.isoformat(), fine, loan_id),
    )
    if fine > 0:
        return f"İade alındı. {days} gün gecikme, ceza: {fine:.2f} TL"
    return "İade alındı."


def do_reserve(item_id, member_id):
    item, member = get_item(item_id), get_member(member_id)
    if member.is_staff:
        raise LibraryError("Kütüphaneciler rezervasyon yapamaz.")
    waiting = queue(item_id)
    if member_id in waiting:
        raise LibraryError("Bu üye zaten sırada.")
    if db().execute(
        "SELECT 1 FROM loans WHERE member_id = ? AND item_id = ? AND return_date IS NULL",
        (member_id, item_id),
    ).fetchone():
        raise LibraryError("Bu materyal zaten bu üyede.")
    if can_borrow_now(free_copies(item), waiting, member_id):
        raise LibraryError("Materyal stokta var; rezervasyon yerine doğrudan ödünç verin.")
    db().execute("INSERT INTO reservations (item_id, member_id) VALUES (?, ?)", (item_id, member_id))
    return f"{member.name} '{item.title}' için sıraya alındı (sıra: {len(waiting) + 1})."


def run(action, *args):
    """İş kuralını transaction içinde çalıştırır, sonucu flash mesajı olarak gösterir."""
    try:
        with db():
            flash(action(*args))
    except (LibraryError, sqlite3.IntegrityError, ValueError) as e:
        flash(str(e), "error")


# --------------------------------------------------------------------- giriş / çıkış
@app.route("/login", methods=["GET", "POST"])
def login():
    role = request.form.get("role", "student")
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        row = db().execute("SELECT * FROM members WHERE username = ?", (username,)).fetchone()
        if row is None or not check_password_hash(row["password_hash"], request.form.get("password", "")):
            flash("Kullanıcı adı veya şifre hatalı.", "error")
        elif row["member_type"] != role:
            flash(f"Bu hesap '{MEMBER_TYPES[row['member_type']].label}' rolünde. Lütfen doğru sekmeyi seçin.", "error")
        else:
            session.clear()
            session["member_id"] = row["id"]
            return redirect(url_for("home"))
    return render_template("login.html", role=role)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --------------------------------------------------------------------- sayfalar
@app.route("/")
def home():
    conn, me, today = db(), g.user, date.today().isoformat()

    def one(sql, *params):
        return conn.execute(sql, params).fetchone()[0]

    if me.is_staff:
        stats = [
            ("Materyal", one("SELECT COUNT(*) FROM items"), ""),
            ("Üye", one("SELECT COUNT(*) FROM members WHERE member_type != 'librarian'"), ""),
            ("Ödünçte", one("SELECT COUNT(*) FROM loans WHERE return_date IS NULL"), ""),
            ("Geciken", one("SELECT COUNT(*) FROM loans WHERE return_date IS NULL AND due_date < ?", today), "bad"),
            ("Bekleyen rezervasyon", one("SELECT COUNT(*) FROM reservations WHERE status = 'pending'"), ""),
        ]
        active, _ = load_loans()
        active, title = [l for l in active if l["days"] > 0], "Geciken Ödünçler"
    else:
        unpaid = one("SELECT COALESCE(SUM(fine), 0) FROM loans WHERE member_id = ? AND fine_paid = 0", me.id)
        stats = [
            ("Elimdeki materyal", one("SELECT COUNT(*) FROM loans WHERE member_id = ? AND return_date IS NULL", me.id), ""),
            ("Geciken", one("SELECT COUNT(*) FROM loans WHERE member_id = ? AND return_date IS NULL AND due_date < ?", me.id, today), "bad"),
            ("Ödenmemiş ceza", f"{unpaid:.2f} TL", "bad" if unpaid > 0 else ""),
            ("Sıradaki rezervasyon", one("SELECT COUNT(*) FROM reservations WHERE member_id = ? AND status = 'pending'", me.id), ""),
        ]
        active, _ = load_loans(me.id)
        title = "Elimdeki Materyaller"
    return render_template("home.html", stats=stats, active=active, title=title)


@app.route("/items")
def items():
    q = f"%{request.args.get('q', '').strip()}%"
    rows = db().execute(
        """SELECT i.*, i.copies - (SELECT COUNT(*) FROM loans l
                                   WHERE l.item_id = i.id AND l.return_date IS NULL) AS available
           FROM items i WHERE i.title LIKE ? OR i.author LIKE ? ORDER BY i.id DESC""",
        (q, q),
    ).fetchall()
    return render_template("items.html", items=rows, types=ITEM_TYPES, q=request.args.get("q", ""))


@app.post("/items")
@staff_only
def add_item():
    f = request.form
    run(lambda: _add_item(f))
    return redirect(url_for("items"))


def _add_item(f):
    if not f["title"].strip() or not f["author"].strip():
        raise LibraryError("Başlık ve yazar boş olamaz.")
    db().execute(
        "INSERT INTO items (title, author, item_type, copies, extra, isbn) VALUES (?, ?, ?, ?, ?, ?)",
        (f["title"].strip(), f["author"].strip(), f["item_type"], int(f["copies"]), f["extra"].strip(),
         "".join(c for c in f.get("isbn", "") if c.isalnum())),
    )
    return "Materyal eklendi."


def lookup_isbns(isbns):
    """Open Library'den {isbn: (başlık, yazar, sayfa)} döner; bulunamayanlar sözlükte olmaz."""
    found = {}
    for i in range(0, len(isbns), 20):                      # tek istekte 20 ISBN
        batch = isbns[i:i + 20]
        query = urllib.parse.urlencode({"bibkeys": ",".join("ISBN:" + x for x in batch),
                                        "format": "json", "jscmd": "data"})
        try:
            with urllib.request.urlopen("https://openlibrary.org/api/books?" + query, timeout=15) as r:
                data = json.load(r)
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise LibraryError("Open Library'ye ulaşılamadı. İnternet bağlantınızı kontrol edin.")
        for isbn in batch:
            book = data.get("ISBN:" + isbn)
            if book and book.get("title"):
                authors = ", ".join(a["name"] for a in book.get("authors", []))
                found[isbn] = (book["title"], authors or "Bilinmiyor", book.get("number_of_pages") or "")
    return found


@app.post("/items/import")
@staff_only
def import_items():
    """ISBN listesi (txt/csv) yükle; başlık, yazar ve sayfa sayısı Open Library'den bulunur."""
    f = request.files.get("file")
    if f is None or not f.filename:
        flash("Lütfen bir dosya seçin.", "error")
        return redirect(url_for("items"))
    run(_import_items, f.read().decode("utf-8-sig", errors="ignore"),
        request.form.get("item_type", "book"), request.form.get("copies", "1"))
    return redirect(url_for("items"))


def _import_items(text, item_type, copies):
    if item_type not in ITEM_TYPES:
        raise LibraryError("Geçersiz tür.")
    copies = int(copies)
    if copies < 1:
        raise LibraryError("Kopya sayısı en az 1 olmalı.")
    # 10 veya 13 haneli ISBN'leri (tire ve boşluklu da olabilir) bul, tekrarları at.
    isbns = list(dict.fromkeys(
        re.sub(r"[-\s]", "", m).upper()
        for m in re.findall(r"\b\d[\d\- ]{8,15}[\dXx]\b", text)
        if len(re.sub(r"[-\s]", "", m)) in (10, 13)))
    if not isbns:
        raise LibraryError("Dosyada geçerli bir ISBN bulunamadı.")
    if len(isbns) > 200:
        raise LibraryError("Tek seferde en fazla 200 ISBN yüklenebilir.")
    have = {r["isbn"] for r in db().execute("SELECT isbn FROM items WHERE isbn != ''")}
    new = [x for x in isbns if x not in have]
    found = lookup_isbns(new) if new else {}
    for isbn, (title, author, pages) in found.items():
        db().execute(
            "INSERT INTO items (title, author, item_type, copies, extra, isbn) VALUES (?, ?, ?, ?, ?, ?)",
            (title, author, item_type, copies, str(pages), isbn))
    msg = f"{len(found)} materyal eklendi."
    if len(isbns) - len(new):
        msg += f" {len(isbns) - len(new)} tanesi zaten kayıtlıydı."
    missing = [x for x in new if x not in found]
    if missing:
        msg += f" Bulunamayan ISBN'ler (elle ekleyin): {', '.join(missing)}."
    return msg


@app.post("/items/<int:item_id>/delete")
@staff_only
def delete_item(item_id):
    run(lambda: _delete("items", item_id, "Materyal silindi.", "Ödünç/rezervasyon geçmişi olan materyal silinemez."))
    return redirect(url_for("items"))


@app.route("/members")
@staff_only
def members():
    rows = db().execute(
        """SELECT m.*,
                  (SELECT COUNT(*) FROM loans l WHERE l.member_id = m.id AND l.return_date IS NULL) AS active,
                  (SELECT COALESCE(SUM(fine), 0) FROM loans l
                   WHERE l.member_id = m.id AND l.fine_paid = 0) AS unpaid
           FROM members m ORDER BY m.id DESC"""
    ).fetchall()
    return render_template("members.html", members=rows, types=MEMBER_TYPES)


@app.post("/members")
@staff_only
def add_member():
    f = request.form
    run(lambda: _add_member(f))
    return redirect(url_for("members"))


def _add_member(f):
    username = f["username"].strip().lower()
    if not f["name"].strip() or "@" not in f["email"] or not username:
        raise LibraryError("Ad, e-posta ve kullanıcı adı zorunludur.")
    if len(f["password"]) < 4:
        raise LibraryError("Şifre en az 4 karakter olmalı.")
    try:
        db().execute(
            "INSERT INTO members (name, email, member_type, username, password_hash) VALUES (?, ?, ?, ?, ?)",
            (f["name"].strip(), f["email"].strip().lower(), f["member_type"], username,
             generate_password_hash(f["password"])),
        )
    except sqlite3.IntegrityError:
        raise LibraryError("Bu e-posta veya kullanıcı adı zaten kayıtlı.")
    return "Üye eklendi."


@app.post("/members/<int:member_id>/delete")
@staff_only
def delete_member(member_id):
    if member_id == g.user.id:
        flash("Kendi hesabınızı silemezsiniz.", "error")
    else:
        run(lambda: _delete("members", member_id, "Üye silindi.", "Ödünç/rezervasyon geçmişi olan üye silinemez."))
    return redirect(url_for("members"))


def _delete(table, row_id, ok_msg, fk_msg):
    try:
        db().execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
    except sqlite3.IntegrityError:
        raise LibraryError(fk_msg)
    return ok_msg


def load_loans(member_id=None):
    """(elde olanlar, iade edilenler). member_id verilirse yalnızca o üyenin kayıtları."""
    where, params = ("WHERE l.member_id = ?", (member_id,)) if member_id else ("", ())
    rows = db().execute(
        f"""SELECT l.*, i.title, i.author, i.item_type, i.copies, i.extra, i.isbn,
                   m.name AS member_name, m.email, m.member_type
            FROM loans l JOIN items i ON i.id = l.item_id JOIN members m ON m.id = l.member_id
            {where} ORDER BY l.id DESC""",
        params,
    ).fetchall()
    active, history = [], []
    for r in rows:
        days = overdue_days(r)
        if r["return_date"] is None:
            item = make_item(r["item_type"], r["item_id"], r["title"], r["author"], r["copies"], r["extra"])
            member = make_member(r["member_type"], r["member_id"], r["member_name"], r["email"])
            active.append({**r, "days": days, "fine": item.late_fee(days, member)})
        else:
            history.append({**r, "days": days})
    return active, history


@app.route("/loans")
def loans():
    active, history = load_loans(None if g.user.is_staff else g.user.id)
    all_items = db().execute(
        """SELECT i.id, i.title, i.copies - (SELECT COUNT(*) FROM loans l
                  WHERE l.item_id = i.id AND l.return_date IS NULL) AS available
           FROM items i ORDER BY i.title"""
    ).fetchall()
    all_members = db().execute(
        "SELECT id, name FROM members WHERE member_type != 'librarian' ORDER BY name"
    ).fetchall()
    return render_template("loans.html", active=active, history=history, items=all_items,
                           members=all_members, today=date.today().isoformat())


@app.post("/loans/borrow")
@staff_only
def borrow():
    run(do_borrow, int(request.form["item_id"]), int(request.form["member_id"]),
        request.form.get("borrow_date"))
    return redirect(url_for("loans"))


@app.post("/loans/<int:loan_id>/return")
@staff_only
def return_loan(loan_id):
    run(do_return, loan_id, request.form.get("return_date"))
    return redirect(url_for("loans"))


@app.post("/loans/<int:loan_id>/pay")
@staff_only
def pay_fine(loan_id):
    run(lambda: _pay(loan_id))
    return redirect(url_for("loans"))


def _pay(loan_id):
    cur = db().execute("UPDATE loans SET fine_paid = 1 WHERE id = ? AND fine > 0 AND fine_paid = 0", (loan_id,))
    if cur.rowcount == 0:
        raise LibraryError("Ödenecek ceza bulunamadı.")
    return "Ceza ödendi."


@app.route("/reservations")
def reservations():
    rows = db().execute(
        """SELECT r.id, r.item_id, r.member_id, i.title, i.author, i.item_type, i.isbn, m.name AS member_name
           FROM reservations r JOIN items i ON i.id = r.item_id JOIN members m ON m.id = r.member_id
           WHERE r.status = 'pending' ORDER BY r.id"""
    ).fetchall()
    position, pending = {}, []
    for r in rows:
        pos = position.get(r["item_id"], 0)
        position[r["item_id"]] = pos + 1
        if g.user.is_staff or r["member_id"] == g.user.id:  # sıra tüm kuyruğa göre hesaplanır
            pending.append({**r, "position": pos + 1, "ready": pos < free_copies(get_item(r["item_id"]))})
    all_items = db().execute("SELECT id, title FROM items ORDER BY title").fetchall()
    all_members = db().execute(
        "SELECT id, name FROM members WHERE member_type != 'librarian' ORDER BY name"
    ).fetchall()
    return render_template("reservations.html", pending=pending, items=all_items, members=all_members)


@app.post("/reservations")
def reserve():
    member_id = int(request.form["member_id"]) if g.user.is_staff else g.user.id
    run(do_reserve, int(request.form["item_id"]), member_id)
    return redirect(url_for("reservations"))


@app.post("/reservations/<int:res_id>/cancel")
def cancel_reservation(res_id):
    run(lambda: _cancel(res_id))
    return redirect(url_for("reservations"))


def _cancel(res_id):
    sql, params = "UPDATE reservations SET status = 'cancelled' WHERE id = ? AND status = 'pending'", [res_id]
    if not g.user.is_staff:  # üyeler yalnızca kendi rezervasyonunu iptal edebilir
        sql, params = sql + " AND member_id = ?", params + [g.user.id]
    if db().execute(sql, params).rowcount == 0:
        raise LibraryError("Rezervasyon bulunamadı.")
    return "Rezervasyon iptal edildi."


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
