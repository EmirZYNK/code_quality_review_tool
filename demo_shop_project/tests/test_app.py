"""MiniShop API birim testleri (SQLite bellek veritabani uzerinde)."""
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
