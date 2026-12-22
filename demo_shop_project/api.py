"""HTTP uc nokta yonlendiricileri: kimlik, katalog, sepet ve siparis API'si."""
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
