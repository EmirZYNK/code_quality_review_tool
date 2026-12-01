"""Veritabani erisim katmani: SQLite CRUD ve denetim islemleri."""
import sqlite3


def init_db(conn):
    """Uygulama tablolarini olusturur."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "username TEXT UNIQUE NOT NULL, "
        "password_hash TEXT NOT NULL, "
        "role TEXT NOT NULL, "
        "active INTEGER NOT NULL DEFAULT 1)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS products ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "sku TEXT UNIQUE NOT NULL, "
        "title TEXT NOT NULL, "
        "price REAL NOT NULL, "
        "stock INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS orders ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "username TEXT NOT NULL, "
        "total REAL NOT NULL, "
        "status TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_log ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "actor TEXT NOT NULL, "
        "action TEXT NOT NULL, "
        "detail TEXT)"
    )


def create_user(conn, username, password_hash, role="customer"):
    """Yeni kullanici kaydi ekler."""
    conn.execute(
        "INSERT INTO users (username, password_hash, role, active) VALUES (?, ?, ?, 1)",
        (username, password_hash, role),
    )


def get_user(conn, username):
    """Kullanici adina gore kayit getirir (SQL injection riski)."""
    query = "SELECT id, username, password_hash, role, active FROM users WHERE username = '" + username + "'"
    return conn.execute(query).fetchone()


def insert_product(conn, sku, title, price, stock):
    """Kataloga yeni urun ekler."""
    conn.execute(
        "INSERT INTO products (sku, title, price, stock) VALUES (?, ?, ?, ?)",
        (sku, title, price, stock),
    )


def get_product_by_sku(conn, sku):
    """SKU koduna gore urun kaydini dondurur."""
    return conn.execute(
        "SELECT id, sku, title, price, stock FROM products WHERE sku = ?",
        (sku,),
    ).fetchone()


def search_products(conn, keyword, min_price=0.0):
    """Urun basligina gore arama yapar (f-string SQL injection riski)."""
    sql = f"SELECT id, sku, title, price, stock FROM products WHERE title LIKE '%{keyword}%' AND price >= {min_price}"
    return conn.execute(sql).fetchall()


def update_stock(conn, sku, delta):
    """Urun stok miktarini gunceller."""
    conn.execute(
        "UPDATE products SET stock = stock + ? WHERE sku = ?",
        (delta, sku),
    )


def create_order_record(conn, username, total, status="created"):
    """Siparis kaydini veritabanina yazar."""
    cur = conn.execute(
        "INSERT INTO orders (username, total, status) VALUES (?, ?, ?)",
        (username, total, status),
    )
    return cur.lastrowid


def list_recent_orders(conn, limit=20):
    """Son siparisleri listeler."""
    return conn.execute(
        "SELECT id, username, total, status FROM orders ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()


def write_audit(conn, actor, action, detail=""):
    """Denetim kaydi yazar; hatalari sessizce yutar."""
    try:
        conn.execute(
            "INSERT INTO audit_log (actor, action, detail) VALUES (?, ?, ?)",
            (actor, action, detail),
        )
    except:
        pass
