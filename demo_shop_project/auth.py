"""Kimlik dogrulama, parola ozeti ve oturum belirteci yardimcilari."""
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
