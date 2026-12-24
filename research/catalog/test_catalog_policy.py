import unittest
from catalog_policy import evaluate, audit_policy
from test_normalize_catalog import row

def record(**kw):
    r=row()
    r.update(kw)
    return r

APPROVED=dict(publication_rights=True,taxonomy_approved=True,commercial_policy_approved=True)
ALL=dict(**APPROVED,source_fresh=True,quantity_confirmed=True,logistics_confirmed=True,unit_and_minimum_confirmed=True,price_and_margin_confirmed=True)

class TestPolicy(unittest.TestCase):
    def test_default_closed(self):
        p=evaluate(record())
        self.assertTrue(p["display_candidate"])
        self.assertTrue(p["request_candidate"])
        self.assertFalse(p["display_allowed"])
        self.assertFalse(p["request_allowed"])
        self.assertFalse(p["invoice_enabled"])
    def test_each_display_gate(self):
        for k in APPROVED:
            args=dict(APPROVED); args[k]=False
            self.assertFalse(evaluate(record(),**args)["display_allowed"])
    def test_unavailable_visible_not_orderable(self):
        p=evaluate(record(availability="supplier_unavailable"),**ALL)
        self.assertTrue(p["display_allowed"])
        self.assertTrue(p["request_allowed"])
        self.assertFalse(p["invoice_line_checks_pass"])
    def test_stale(self):
        p=evaluate(record(),**APPROVED)
        self.assertTrue(p["display_allowed"])
        self.assertTrue(p["request_allowed"])
        self.assertFalse(p["invoice_line_checks_pass"])
    def test_restrictions(self):
        for flag in ("classification_review","missing_name","missing_photo","duplicate_source_sku","pickup_only_review","oversize_review"):
            p=evaluate(record(flags=[flag]),**APPROVED)
            self.assertTrue(p["display_candidate"])
            self.assertTrue(p["display_allowed"])
            self.assertIn(flag,p["review_flags"])
            self.assertFalse(p["invoice_line_checks_pass"])
    def test_missing_price(self):
        p=evaluate(record(candidate_rrp_uah=None),**ALL)
        self.assertTrue(p["display_candidate"])
        self.assertFalse(p["invoice_line_checks_pass"])
    def test_narrow_small_category(self):
        self.assertEqual(evaluate(record(source_category="106"))["logistics_triage"],"small_item_candidate")
        self.assertEqual(evaluate(record(source_category="999",category="hand"))["logistics_triage"],"logistics_review")
    def test_explicit_oversize_overrides_category(self):
        p=evaluate(record(source_category="106",logistics="oversize_review"),**ALL)
        self.assertTrue(p["display_allowed"])
        self.assertEqual(p["logistics_triage"],"restricted_review")
    def test_uncertain_logistics_does_not_block_candidate(self):
        self.assertTrue(evaluate(record())["display_candidate"])
    def test_every_invoice_check(self):
        for k in ("quantity_confirmed","logistics_confirmed","unit_and_minimum_confirmed","price_and_margin_confirmed","source_fresh"):
            args=dict(ALL); args[k]=False
            self.assertFalse(evaluate(record(),**args)["invoice_line_checks_pass"])
    def test_line_not_whole_invoice(self):
        p=evaluate(record(),**ALL)
        self.assertTrue(p["invoice_line_checks_pass"])
        self.assertFalse(p["invoice_enabled"])
    def test_aggregate_closed(self):
        p=audit_policy([record(),record(flags=["missing_photo"])])
        self.assertEqual(p["display_candidate"],2)
        self.assertEqual(p["display_allowed"],0)
        self.assertEqual(p["invoice_enabled"],0)
if __name__=="__main__":
    unittest.main()
