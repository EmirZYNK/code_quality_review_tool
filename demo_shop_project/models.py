"""Veri modelleri ve dogrulama yardimcilari (temiz ornek modul)."""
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
