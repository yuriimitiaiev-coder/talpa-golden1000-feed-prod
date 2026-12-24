import unittest
from category_resolution import resolve, category_report
from normalize_catalog import normalize_with_audit
from full_catalog_audit import dry_run, source_date_status
from datetime import datetime, timezone
from test_normalize_catalog import offer, feed, MAP

def with_categories(categories, *offers):
    return feed(*offers).replace(b'<offers>', ('<categories>'+categories+'</categories><offers>').encode())

HISTORY = [
    {"supplier":"ZAINSTRUMENTOM","source_category_id":"old","source_name":"Рулетки","category":"measuring"},
    {"supplier":"ZAINSTRUMENTOM","source_category_id":"amb1","source_name":"Інше","category":"hand"},
    {"supplier":"ZAINSTRUMENTOM","source_category_id":"amb2","source_name":"Інше","category":"power"},
]

class B6Test(unittest.TestCase):
    def test_exact_label_after_id_change(self):
        data=with_categories('<category id="new">  РУЛЕТКИ  </category>',offer(category="new"))
        m,modes=resolve("ZAINSTRUMENTOM",data,{},HISTORY)
        self.assertEqual(m[("ZAINSTRUMENTOM","new")],"measuring")
        self.assertEqual(modes["new"],"exact_label")
    def test_ambiguous_and_unknown(self):
        data=with_categories('<category id="new">Інше</category><category id="other">Рулетки великі</category>',offer(category="new"),offer(sku="B",category="other"))
        m,modes=resolve("ZAINSTRUMENTOM",data,{},HISTORY)
        self.assertEqual(set(m.values()),{"review"})
        self.assertEqual(set(modes.values()),{"unresolved"})
    def test_correct_known_id(self):
        data=with_categories('<category id="old">Рулетки</category>',offer(category="old"))
        m,modes=resolve("ZAINSTRUMENTOM",data,{("ZAINSTRUMENTOM","old"):"measuring"},HISTORY)
        self.assertEqual(modes["old"],"known_id")
    def test_conflicting_known_label(self):
        data=with_categories('<category id="old">Насоси</category>',offer(category="old"))
        m,modes=resolve("ZAINSTRUMENTOM",data,{("ZAINSTRUMENTOM","old"):"measuring"},HISTORY)
        self.assertEqual(m[("ZAINSTRUMENTOM","old")],"review")
        self.assertEqual(modes["old"],"conflict")
    def test_no_cross_supplier_guess(self):
        data=with_categories('<category id="new">Рулетки</category>',offer(category="new"))
        m,_=resolve("SIGMA",data,{},HISTORY)
        self.assertEqual(m[("SIGMA","new")],"review")
    def test_conflicting_live_category_definitions(self):
        data=with_categories('<category id="new">Рулетки</category><category id="new">Інше</category>',offer(category="new"))
        m,_=resolve("ZAINSTRUMENTOM",data,{},HISTORY)
        self.assertEqual(m[("ZAINSTRUMENTOM","new")],"review")
    def test_private_exceptions_retained_by_row(self):
        data=feed(offer(attrs='id="one" available="false"'),offer(attrs='id="two" available="true"'),offer(sku="",attrs='id="three"'),offer(attrs='id="four" available="true"'))
        ex=[]
        rows,audit=normalize_with_audit("SIGMA",data,MAP,exceptions=ex)
        self.assertEqual(rows[0]["procurement"]["source_offer_id"],"two")
        self.assertEqual([e["source_row"] for e in ex],[1,3,4])
        self.assertEqual([e["reason"] for e in ex],["duplicate_sku","missing_sku","duplicate_sku"])
        self.assertIsNone(ex[1]["supplier_sku"])
        self.assertTrue(all(len(e["source_row_sha256"])==64 for e in ex))
        self.assertNotIn("https://",str(ex))
        r=dry_run({"SIGMA":data,"ZAINSTRUMENTOM":feed(offer())},MAP)
        self.assertEqual(r["private_exception_count"],3)
        self.assertNotIn('"source_offer_id"',str(r))
        self.assertEqual(r["public_count"],0)
    def test_declared_date_not_freshness_proof(self):
        now=datetime(2026,12,24,12,tzinfo=timezone.utc)
        data=feed(offer())
        self.assertEqual(source_date_status(data,now),"missing")
        for value,expected in [("2026-12-24 11:00","timezone_unspecified"),("2026-12-24T11:00:00+00:00","within_8h_unverified"),("2026-12-24T01:00:00Z","older_than_8h"),("2026-12-24T13:00:00Z","future"),("bad","unparseable")]:
            self.assertEqual(source_date_status(data.replace(b"<yml_catalog>",f'<yml_catalog date="{value}">'.encode()),now),expected)
    def test_aggregate_counts(self):
        data=with_categories('<category id="new">Рулетки</category>',offer(category="new"))
        m,modes=resolve("ZAINSTRUMENTOM",data,{},HISTORY)
        records,_=normalize_with_audit("ZAINSTRUMENTOM",data,m)
        self.assertEqual(category_report(records,modes)["record_resolution"],{"exact_label":1})

if __name__=="__main__":
    unittest.main()
