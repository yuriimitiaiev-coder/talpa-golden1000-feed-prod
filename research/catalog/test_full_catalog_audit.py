import unittest
from full_catalog_audit import dry_run
from normalize_catalog import normalize_with_audit
from catalog_policy import evaluate
from test_normalize_catalog import offer, feed, MAP, row
from test_catalog_policy import ALL

class FullCatalogTest(unittest.TestCase):
    def test_all_states_and_reconciliation(self):
        s=feed(offer(sku="A"),offer(sku="A",attrs='available="false"'),offer(sku=""),offer(sku="B",category="unknown",price="0",attrs='available="false"'),offer(sku="C",extra="<description>Тільки самовивіз</description>"))
        z=feed(offer(sku="A",extra='<param name="Довжина упаковки, мм">2000</param>'),offer(sku="D",attrs=""))
        result=dry_run({"SIGMA":s,"ZAINSTRUMENTOM":z},MAP)
        self.assertEqual(result["private_count"],5)
        self.assertEqual(result["suppliers"]["SIGMA"]["raw_rows"],5)
        self.assertEqual(result["suppliers"]["SIGMA"]["duplicate_rows"],1)
        self.assertEqual(result["suppliers"]["SIGMA"]["missing_sku_rows"],1)
        self.assertEqual(result["suppliers"]["SIGMA"]["policy"]["display_candidate"],3)
        self.assertEqual(result["public_count"],0)
        self.assertFalse(result["orders_enabled"])
    def test_supplier_identity(self):
        s=feed(offer(attrs='id="supplier-123" available="true"',extra="<url>https://example.test/secret?token=hidden</url>"))
        one,_=normalize_with_audit("SIGMA",s,MAP)
        two,_=normalize_with_audit("ZAINSTRUMENTOM",s,MAP)
        self.assertNotEqual(one[0]["id"],two[0]["id"])
        p=one[0]["procurement"]
        self.assertEqual(p["supplier_sku"],"A")
        self.assertEqual(p["source_offer_id"],"supplier-123")
        self.assertIsNone(p["purchase_price_uah"])
        self.assertIsNone(p["supplier_product_url"])
        self.assertNotIn("token=hidden",str(one))
    def test_unresolved_duplicate_does_not_pass_invoice(self):
        r=row()
        r["flags"].append("duplicate_source_sku")
        p=evaluate(r,**ALL)
        self.assertTrue(p["request_allowed"])
        self.assertFalse(p["invoice_line_checks_pass"])
    def test_missing_supplier(self):
        with self.assertRaises(ValueError):
            dry_run({"SIGMA":feed(offer())},MAP)
    def test_scale(self):
        s=feed(*(offer(sku=f"S{i}") for i in range(7783)))
        z=feed(*(offer(sku=f"Z{i}") for i in range(1161)))
        r=dry_run({"SIGMA":s,"ZAINSTRUMENTOM":z},MAP)
        self.assertEqual(r["private_count"],8944)
        self.assertEqual(r["public_count"],0)
        self.assertTrue(r["within_draft_d1_caps"])
if __name__=="__main__":
    unittest.main()
