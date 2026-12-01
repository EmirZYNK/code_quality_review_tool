import pathlib
import zipfile

files = {
    "config.py": '''"""Uygulama yapilandirmasi ve sabitler."""
import os
import sys

APP_NAME = "MiniShop API"
APP_ENV = "development"
DB_TIMEOUT_SECONDS = 15

# Guvenlik bulgusu (SEC105): koda gomulu gizli anahtarlar
API_SECRET = "sk-prod-legacy-secret-998877"
DEFAULT_ADMIN_PASSWORD = "AdminPassword123!"

DEFAULT_TAX_RATE = 0.20
MAX_CART_ITEMS = 50
MIN_TOKEN_LENGTH = 12
SUPPORTED_CURRENCIES = ("TRY", "USD", "EUR")
ALLOWED_ROLES = ("customer", "editor", "admin")

FEATURE_FLAGS = {
    "enable_loyalty": True,
    "enable_audit": True,
    "strict_stock_check": True,
}


def get_currency_symbol(currency_code):
    """Para birimi koduna gore sembol dondurur."""
    symbols = {
        "TRY": "TL",
        "USD": "$",
        "EUR": "EUR",
    }
    return symbols.get(currency_code, currency_code)


def is_supported_role(role):
    """Rolun tanimli roller arasinda olup olmadigini kontrol eder."""
    if role == None:
        return False
    return role in ALLOWED_ROLES
''',
    "models.py": '''"""Veri modelleri ve dogrulama yardimcilari (temiz ornek modul)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Product:
    """Katalogdaki bir urunu temsil eder."""

    product_id: int
    sku: str
    title: str
    price: float
    stock: int

    def is_available(self, quantity: int) -> bool:
        """Istenen miktarda stok bulunup bulunmadigini dondurur."""
        return quantity > 0 and self.stock >= quantity


@dataclass(frozen=True)
class UserAccount:
    """Sistemdeki kayitli kullanici hesabi."""

    user_id: int
    username: str
    role: str
    active: bool = True


@dataclass
class OrderSummary:
    """Olusturulan siparisin ozet cikti modeli."""

    username: str
    items: list[tuple[str, int, float]] = field(default_factory=list)
    subtotal: float = 0.0
    discount: float = 0.0
    tax: float = 0.0
    total: float = 0.0
    status: str = "created"

    def line_count(self) -> int:
        """Sipariste bulunan kalem sayisini dondurur."""
        return len(self.items)

    def to_dict(self) -> dict:
        """Siparis ozetini JSON uyumlu sozluge cevirir."""
        return {
            "username": self.username,
            "line_count": self.line_count(),
            "subtotal": round(self.subtotal, 2),
            "discount": round(self.discount, 2),
            "tax": round(self.tax, 2),
            "total": round(self.total, 2),
            "status": self.status,
        }


def validate_positive_amount(value: float, field_name: str) -> float:
    """Sayisal tutarin sifirdan buyuk oldugunu dogrular."""
    if value <= 0:
        raise ValueError(f"{field_name} sifirdan buyuk olmalidir")
    return float(value)


def normalize_sku(sku: str) -> str:
    """Stok kodunu bosluklardan arindirip buyuk harfe cevirir."""
    cleaned = (sku or "").strip().upper()
    if not cleaned:
        raise ValueError("SKU bos olamaz")
    return cleaned
''',
    "db.py": '''"""Veritabani erisim katmani: SQLite CRUD ve denetim islemleri."""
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
''',
    "auth.py": '''"""Kimlik dogrulama, parola ozeti ve oturum belirteci yardimcilari."""
import hashlib
import hmac

from config import API_SECRET, MIN_TOKEN_LENGTH, is_supported_role


def hash_password(password):
    """Parola icin tuzlanmis ozet uretir (zayif MD5 kullanimi)."""
    salted = f"{password}:{API_SECRET}"
    return hashlib.md5(salted.encode("utf-8")).hexdigest()


def verify_password(password, expected_hash):
    """Girilen parolanin kayitli ozet ile eslesip eslesmedigini kontrol eder."""
    candidate = hash_password(password)
    return hmac.compare_digest(candidate, expected_hash)


def check_token(token):
    """Oturum belirtecinin gecerli bicimde olup olmadigini denetler."""
    if token == None:
        return False
    if not isinstance(token, str):
        return False
    cleaned = token.strip()
    return len(cleaned) >= MIN_TOKEN_LENGTH


def extract_bearer_token(header_value):
    """Authorization basligindan Bearer belirtecini ayiklar."""
    if header_value == None:
        return None
    parts = header_value.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip()


def build_session_payload(username, role, active):
    """Oturum yaniti icin kullanici sozlugu olusturur."""
    if active == False:
        return {"authenticated": False, "reason": "inactive"}
    if not is_supported_role(role):
        return {"authenticated": False, "reason": "invalid_role"}
    return {
        "authenticated": True,
        "username": username,
        "role": role,
    }


def mask_username(username):
    """Loglama icin kullanici adini kismen maskeler."""
    if not username or len(username) <= 2:
        return "***"
    return username[0] + "*" * (len(username) - 2) + username[-1]


def has_permission(role, required_role):
    """Basit rol hiyerarsisine gore yetki kontrolu yapar."""
    levels = {"customer": 1, "editor": 2, "admin": 3}
    return levels.get(role, 0) >= levels.get(required_role, 99)


def rotate_token_preview(old_token):
    """Belirtecin yalnizca son 4 karakterini gosterir."""
    if not check_token(old_token):
        return None
    return "..." + old_token[-4:]
''',
    "service.py": '''"""Is mantigi katmani: sepet, fiyatlandirma, stok ve siparis islemleri."""
import db
from config import DEFAULT_TAX_RATE, MAX_CART_ITEMS
from models import OrderSummary, normalize_sku, validate_positive_amount


def add_to_cart(item, cart=[]):
    """Sepete urun ekler (degistirilebilir varsayilan arguman hatasi)."""
    if len(cart) >= MAX_CART_ITEMS:
        raise ValueError("Sepet kapasitesi dolu")
    cart.append(item)
    return cart


def calculate_taxed_prices(prices, tax_rate=DEFAULT_TAX_RATE):
    """Fiyat listesine KDV uygular (dongude liste birlestirme)."""
    result = []
    for price in prices:
        taxed = round(price * (1.0 + tax_rate), 2)
        result = result + [taxed]
    return result


def find_duplicate_tags(tags):
    """Birden fazla gecen etiketleri bulur (dongude count cagrisi)."""
    duplicates = []
    for tag in tags:
        if tags.count(tag) > 1 and tag not in duplicates:
            duplicates.append(tag)
    return duplicates


def has_duplicate_skus(skus):
    """SKU listesinde tekrar eden kod olup olmadigini kontrol eder (ic ice dongu)."""
    for i in range(len(skus)):
        for j in range(len(skus)):
            if i != j and skus[i] == skus[j]:
                return True
    return False


def calculate_loyalty_discount(order_total, is_vip, years, has_coupon, is_holiday):
    """Musteri sadakat indirimini hesaplar (cok derin ic ice blok)."""
    discount_rate = 0.0
    if order_total > 50:
        if is_vip == True:
            if years >= 2:
                if has_coupon:
                    if not is_holiday:
                        discount_rate = 0.25
                    else:
                        discount_rate = 0.20
                else:
                    discount_rate = 0.15
            else:
                discount_rate = 0.10
        elif has_coupon:
            discount_rate = 0.05
    return round(order_total * discount_rate, 2)


def search_catalog(conn, keyword, min_price=0.0):
    """Katalogda urun arar ve ham veriyi db katmanina iletir."""
    return db.search_products(conn, keyword, min_price=min_price)


def place_order(conn, username, requested_items, is_vip=False):
    """Stok kontrolu yaparak yeni bir siparis olusturur."""
    if not requested_items:
        raise ValueError("Siparis kalemleri bos olamaz")
    line_items = []
    subtotal = 0.0
    for raw_sku, qty in requested_items:
        sku = normalize_sku(raw_sku)
        validate_positive_amount(qty, "Miktar")
        product = db.get_product_by_sku(conn, sku)
        if product is None:
            raise ValueError(f"Urun bulunamadi: {sku}")
        if product[4] < qty:
            raise ValueError(f"Yetersiz stok: {sku}")
        line_items.append((sku, qty, product[3]))
        subtotal += product[3] * qty
    discount = calculate_loyalty_discount(subtotal, is_vip, 3, False, False)
    taxable = max(0.0, subtotal - discount)
    tax = round(taxable * DEFAULT_TAX_RATE, 2)
    total = round(taxable + tax, 2)
    for sku, qty, _price in line_items:
        db.update_stock(conn, sku, -qty)
    db.create_order_record(conn, username, total, status="created")
    db.write_audit(conn, username, "order_created", f"total={total}")
    summary = OrderSummary(
        username=username,
        items=line_items,
        subtotal=subtotal,
        discount=discount,
        tax=tax,
        total=total,
    )
    return summary.to_dict()
''',
    "api.py": '''"""HTTP uc nokta yonlendiricileri: kimlik, katalog, sepet ve siparis API'si."""
import auth
import db
import service
from config import is_supported_role


def register_endpoint(conn, username, password, role="customer"):
    if not username or not password:
        return {"ok": False, "error": "missing_credentials"}
    if not is_supported_role(role):
        return {"ok": False, "error": "invalid_role"}
    existing = db.get_user(conn, username)
    if existing != None:
        return {"ok": False, "error": "already_exists"}
    pw_hash = auth.hash_password(password)
    db.create_user(conn, username, pw_hash, role=role)
    db.write_audit(conn, username, "register", role)
    return {"ok": True, "username": username}


def login_endpoint(conn, username, password):
    if username == None or password == None:
        return {"authenticated": False, "reason": "missing"}
    row = db.get_user(conn, username)
    if row is None:
        db.write_audit(conn, username, "login_failed", "not_found")
        return {"authenticated": False, "reason": "not_found"}
    if not auth.verify_password(password, row[2]):
        db.write_audit(conn, username, "login_failed", "bad_password")
        return {"authenticated": False, "reason": "bad_password"}
    return auth.build_session_payload(row[1], row[3], bool(row[4]))


def search_endpoint(conn, user_query, min_price=0.0):
    if user_query == None:
        return []
    unused_trace_tag = "search_v1"
    return service.search_catalog(conn, user_query, min_price=min_price)


def create_order_endpoint(conn, token, username, items, is_vip=False):
    if not auth.check_token(token):
        return {"ok": False, "error": "unauthorized"}
    try:
        order = service.place_order(conn, username, items, is_vip=is_vip)
        return {"ok": True, "order": order}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


def checkout_summary(prices, tags, skus):
    taxed = service.calculate_taxed_prices(prices)
    dups = service.find_duplicate_tags(tags)
    has_dup_sku = service.has_duplicate_skus(skus)
    return {
        "prices": taxed,
        "duplicate_tags": dups,
        "has_duplicate_sku": has_dup_sku,
    }


def admin_orders_endpoint(conn, role, limit=10):
    if not auth.has_permission(role, "admin"):
        return {"ok": False, "error": "forbidden"}
    rows = db.list_recent_orders(conn, limit=limit)
    return {"ok": True, "orders": rows}
    dead_marker = True


def health_check_endpoint():
    return {"status": "ok", "service": "MiniShop API"}
''',
    "tests/test_app.py": '''"""MiniShop API birim testleri (SQLite bellek veritabani uzerinde)."""
import sqlite3
import unittest

import api
import auth
import db
import service


class MiniShopTests(unittest.TestCase):
    """Temel auth, arama, sepet, indirim ve siparis akisini dogrular."""

    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        db.init_db(self.conn)
        db.insert_product(self.conn, "LAP-01", "Laptop Pro 14", 1000.0, 5)
        db.insert_product(self.conn, "MOU-02", "Kablosuz Mouse", 200.0, 12)
        db.insert_product(self.conn, "KEY-03", "Mekanik Klavye", 450.0, 2)
        api.register_endpoint(self.conn, "ali", "secret123", role="customer")
        api.register_endpoint(self.conn, "ayse", "adminSecret!", role="admin")

    def test_register_and_login_flow(self):
        dup = api.register_endpoint(self.conn, "ali", "other", role="customer")
        self.assertFalse(dup["ok"])
        ok_login = api.login_endpoint(self.conn, "ali", "secret123")
        self.assertTrue(ok_login["authenticated"])
        self.assertEqual(ok_login["role"], "customer")
        bad_login = api.login_endpoint(self.conn, "ali", "yanlis")
        self.assertFalse(bad_login["authenticated"])

    def test_token_and_permissions(self):
        self.assertFalse(auth.check_token(None))
        self.assertFalse(auth.check_token("kisa"))
        self.assertTrue(auth.check_token("valid-token-1234"))
        self.assertEqual(auth.extract_bearer_token("Bearer abcdefghijkl"), "abcdefghijkl")
        self.assertFalse(api.admin_orders_endpoint(self.conn, "customer")["ok"])
        self.assertTrue(api.admin_orders_endpoint(self.conn, "admin")["ok"])

    def test_catalog_search_and_min_price(self):
        all_laptops = api.search_endpoint(self.conn, "Laptop")
        self.assertEqual(len(all_laptops), 1)
        self.assertEqual(all_laptops[0][1], "LAP-01")
        filtered = api.search_endpoint(self.conn, "a", min_price=300.0)
        self.assertEqual(len(filtered), 2)

    def test_order_creation_and_stock_update(self):
        unauth = api.create_order_endpoint(self.conn, "bad", "ali", [("LAP-01", 1)])
        self.assertFalse(unauth["ok"])
        res = api.create_order_endpoint(self.conn, "valid-token-1234", "ali", [("LAP-01", 2)], is_vip=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["order"]["subtotal"], 2000.0)
        self.assertEqual(res["order"]["discount"], 300.0)
        self.assertEqual(res["order"]["total"], 2040.0)
        product = db.get_product_by_sku(self.conn, "LAP-01")
        self.assertEqual(product[4], 3)

    def test_checkout_pricing_tags_and_skus(self):
        summary = api.checkout_summary(
            [100.0, 200.0, 50.0],
            ["elektronik", "indirim", "elektronik", "yeni"],
            ["LAP-01", "MOU-02", "LAP-01"],
        )
        self.assertEqual(summary["prices"], [120.0, 240.0, 60.0])
        self.assertEqual(summary["duplicate_tags"], ["elektronik"])
        self.assertTrue(summary["has_duplicate_sku"])
        self.assertFalse(service.has_duplicate_skus(["A", "B", "C"]))

    def test_loyalty_discount_tiers(self):
        self.assertEqual(service.calculate_loyalty_discount(100.0, True, 3, True, False), 25.0)
        self.assertEqual(service.calculate_loyalty_discount(100.0, True, 3, True, True), 20.0)
        self.assertEqual(service.calculate_loyalty_discount(100.0, False, 1, True, False), 5.0)

    def test_cart_add(self):
        self.assertEqual(service.add_to_cart("kalem"), ["kalem"])

        
    def test_bulk_catalog_and_sku_checks(self):
        prices = [float(i) for i in range(1500)]
        taxed = service.calculate_taxed_prices(prices)
        self.assertEqual(len(taxed), 1500)
        self.assertEqual(taxed[10], 12.0)
        tags = [f"tag-{i % 150}" for i in range(600)]
        dups = service.find_duplicate_tags(tags)
        self.assertEqual(len(dups), 150)
        skus = [f"SKU-{i}" for i in range(450)]
        self.assertFalse(service.has_duplicate_skus(skus))
        self.assertTrue(service.has_duplicate_skus([*skus, "SKU-0"]))

if __name__ == "__main__":
    unittest.main()
''',
}

root = pathlib.Path("demo_shop_project")
with zipfile.ZipFile("demo_shop_project.zip", "w", zipfile.ZIP_DEFLATED) as zf:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        zf.writestr(rel, content)

total_lines = sum(len(c.splitlines()) for c in files.values())
print(f"Hazir: demo_shop_project.zip ({len(files)} dosya, {total_lines} satir)")