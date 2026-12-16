import unittest
from xml.etree import ElementTree as ET
from normalize_catalog import normalize, normalize_offer, mapping, positive, integer, parse, summarize

MAP={("SIGMA","1"):"hand",("ZAINSTRUMENTOM","1"):"hand"}
def offer(extra="", attrs='available="true"', sku="A", category="1", price="100", currency="UAH"):
    return f'<offer {attrs}><vendorCode>{sku}</vendorCode><name>Test</name><categoryId>{category}</categoryId><currencyId>{currency}</currencyId><price>{price}</price><picture>https://example.test/image.jpg</picture>{extra}</offer>'
def row(supplier="SIGMA", **kw):
    return normalize_offer(supplier,ET.fromstring(offer(**kw)),MAP)
def feed(*offers):
    return ("<yml_catalog><shop><offers>"+"".join(offers)+"</offers></shop></yml_catalog>").encode()

class TestCatalog(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(len(mapping()),264)
    def test_no_sigma_fake_stock(self):
        self.assertIsNone(row()["quantity_reported"])
        self.assertIn("quantity_unconfirmed",row()["flags"])
    def test_za_stock(self):
        self.assertEqual(row("ZAINSTRUMENTOM",extra="<quantity_in_stock>4</quantity_in_stock>")["quantity_reported"],4)
    def test_za_zero_conflict(self):
        self.assertEqual(row("ZAINSTRUMENTOM",extra="<quantity_in_stock>0</quantity_in_stock>")["availability"],"unknown")
    def test_za_promo(self):
        r=row("ZAINSTRUMENTOM",extra="<oldprice>125</oldprice>")
        self.assertEqual(r["candidate_rrp_uah"],"125")
        self.assertIn("supplier_promotion_review",r["flags"])
    def test_unknown_category(self):
        self.assertEqual(row(category="bad")["category"],"review")
    def test_currency(self):
        self.assertIsNone(row(currency="USD")["candidate_rrp_uah"])
    def test_price(self):
        for p in ("0","-10","NaN","Infinity","wrong"):
            self.assertIsNone(row(price=p)["candidate_rrp_uah"])
    def test_pack_dimensions(self):
        attrs='<param name="Довжина упаковки, мм">1200</param><param name="Ширина упаковки, мм">100</param><param name="Висота упаковки, мм">10</param>'
        self.assertEqual(row(extra=attrs)["logistics"],"dimensions_within_limit")
        self.assertEqual(row(extra=attrs.replace("1200","1201"))["logistics"],"oversize_review")
    def test_hose_length_not_package(self):
        self.assertEqual(row(extra='<param name="Довжина шланга, м">20</param>')["logistics"],"package_dimensions_unknown")
    def test_pickup(self):
        self.assertEqual(row(extra="<description>Тільки самовивіз</description>")["logistics"],"pickup_only_review")
    def test_minimum(self):
        self.assertEqual(row(extra='<param name="Мінімальна партія замовлення, шт">5</param>')["minimum_quantity_reported"],5)
    def test_duplicate(self):
        records, missing=normalize("SIGMA",feed(offer(attrs='available="false"'),offer(),offer(sku="")),MAP)
        self.assertEqual(len(records),1)
        self.assertEqual(missing,1)
        self.assertEqual(records[0]["availability"],"supplier_available")
        self.assertIn("duplicate_source_sku",records[0]["flags"])
    def test_stable_key(self):
        self.assertNotEqual(row()["id"],row("ZAINSTRUMENTOM")["id"])
        self.assertEqual(row()["id"],row(price="200")["id"])
    def test_fail_closed(self):
        r=row()
        self.assertEqual(r["publication_status"],"review_required")
        self.assertEqual(r["order_status"],"blocked_pending_policy")
        self.assertEqual(summarize([r],0)["order_enabled"],0)
    def test_no_urls_or_raw_description(self):
        r=row(extra="<description>private</description>")
        self.assertNotIn("https://",str(r))
        self.assertNotIn("private",str(r))
    def test_entity(self):
        with self.assertRaises(ValueError):
            parse(b'<!DOCTYPE a [<!ENTITY x "bad">]><a/>')

if __name__ == "__main__":
    unittest.main()
