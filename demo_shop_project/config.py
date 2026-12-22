"""Uygulama yapilandirmasi ve sabitler."""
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
