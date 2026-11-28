from __future__ import annotations
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pool_builder import effective_selling_price, sigma_rotation_profit, overlay_commercial

def source(price):
    return etree.fromstring(f'<offer available="true"><price>{price}</price><currencyId>UAH</currencyId><name>Test product</name></offer>')

def row(sku="7034491"):
    return {"sku":sku,"supplier":"SIGMA","prom_offer_id":"8702","prom_group_id":"896","fallback_price":"539"}

class RotationPriceTests(unittest.TestCase):
    @patch.dict(os.environ, {"GOLDEN980_MODE":"1"})
    def test_approved_prices(self):
        for sku, rrp, expected in [("7034491",556,539),("8340341",184,178),("6075342",307,298),("1129902",318,308)]:
            self.assertEqual(float(effective_selling_price(source(rrp),row(sku))),expected)

    @patch.dict(os.environ, {"GOLDEN980_MODE":"1"})
    def test_increased_supplier_price_falls_back_to_rrp(self):
        self.assertEqual(float(effective_selling_price(source(700),row())),700)

    @patch.dict(os.environ, {"GOLDEN980_MODE":"1"})
    def test_lower_supplier_price_not_exceeded(self):
        self.assertEqual(float(effective_selling_price(source(500),row())),500)

    @patch.dict(os.environ, {"GOLDEN980_MODE":"1"})
    def test_unprofitable_offer_is_unavailable(self):
        o=overlay_commercial(etree.Element("offer"),source(50),row())
        self.assertEqual(o.get("available"),"false")
        self.assertEqual(o.findtext("quantity_in_stock"),"0")

    @patch.dict(os.environ, {"GOLDEN980_MODE":"1"})
    def test_unrelated_sku_unchanged(self):
        self.assertEqual(effective_selling_price(source(321),row("unrelated")), "321")

if __name__ == "__main__":
    unittest.main()
