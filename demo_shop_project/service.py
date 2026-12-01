"""Is mantigi katmani: sepet, fiyatlandirma, stok ve siparis islemleri."""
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
