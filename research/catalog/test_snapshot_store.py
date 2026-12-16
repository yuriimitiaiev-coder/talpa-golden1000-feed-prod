import sqlite3
import unittest
from snapshot_store import init, stage, activate, rollback, pointer, read_state, public_projection
from test_normalize_catalog import row

T1="2026-12-16T10:00:00+00:00"
T2="2026-12-16T14:00:00+00:00"
LATE="2026-12-17T01:00:00+00:00"
BASE={"SIGMA":1,"ZAINSTRUMENTOM":1}
def times(t): return dict.fromkeys(BASE,t)
def records(price="100"):
    return [row(price=price),row("ZAINSTRUMENTOM",price=price)]

class TestSnapshot(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        init(self.db)
    def tearDown(self): self.db.close()
    def add(self,t=T1,price="100"):
        return stage(self.db,records(price),times(t),t,BASE)
    def test_stage_not_active(self):
        self.add()
        self.assertEqual(pointer(self.db),(None,None))
    def test_activate_and_read(self):
        v=self.add()
        activate(self.db,v,None,T1)
        self.assertEqual(read_state(self.db,T1)["item_count"],2)
        self.assertTrue(read_state(self.db,T1)["fresh"])
        self.assertEqual(public_projection(self.db),[])
    def test_idempotent(self):
        self.assertEqual(self.add(),self.add())
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0],1)
    def test_missing_source(self):
        with self.assertRaises(ValueError): stage(self.db,records()[:1],times(T1),T1,BASE)
        self.assertEqual(pointer(self.db),(None,None))
    def test_stale(self):
        with self.assertRaises(ValueError): stage(self.db,records(),times(T1),LATE,BASE)
    def test_duplicate(self):
        with self.assertRaises(ValueError): stage(self.db,records()+records(),times(T1),T1,BASE)
    def test_bad_identity(self):
        data=records();data[0]["id"]="bad"
        with self.assertRaises(ValueError): stage(self.db,data,times(T1),T1,BASE)
    def test_rollback(self):
        a=self.add();activate(self.db,a,None,T1)
        b=self.add(T2,"150");activate(self.db,b,a,T2)
        self.assertEqual(rollback(self.db,b),a)
        self.assertEqual(pointer(self.db),(a,b))
    def test_old_source_cannot_replace(self):
        a=self.add();b=self.add(T2,"150");activate(self.db,b,None,T2)
        with self.assertRaises(ValueError): activate(self.db,a,b,T2)
        self.assertEqual(pointer(self.db)[0],b)
    def test_compare_and_swap(self):
        a=self.add();activate(self.db,a,None,T1)
        b=self.add(T2,"150")
        with self.assertRaises(ValueError): activate(self.db,b,None,T2)
        self.assertEqual(pointer(self.db)[0],a)
    def test_corrupt_snapshot(self):
        a=self.add()
        with self.db: self.db.execute("UPDATE product_versions SET record_json='{}' WHERE snapshot_id=?",(a,))
        with self.assertRaises(ValueError): activate(self.db,a,None,T1)
        self.assertIsNone(pointer(self.db)[0])
    def test_stale_rollback_remains_closed(self):
        a=self.add();activate(self.db,a,None,T1)
        b=self.add(T2,"150");activate(self.db,b,a,T2)
        rollback(self.db,b)
        self.assertFalse(read_state(self.db,LATE)["fresh"])
        self.assertFalse(read_state(self.db,LATE)["orders_enabled"])
    def test_drop_protection(self):
        data=records()+[row(sku="B"),row(sku="C")]
        a=stage(self.db,data,times(T1),T1,BASE);activate(self.db,a,None,T1)
        with self.assertRaises(ValueError): self.add(T2)
        self.assertEqual(pointer(self.db)[0],a)
    def test_catalog_scale(self):
        data=[row(sku=f"S{i}") for i in range(7783)]+[row("ZAINSTRUMENTOM",sku=f"Z{i}") for i in range(1161)]
        v=stage(self.db,data,times(T1),T1,{"SIGMA":7783,"ZAINSTRUMENTOM":1161})
        activate(self.db,v,None,T1)
        self.assertEqual(read_state(self.db,T1)["item_count"],8944)
        self.assertEqual(public_projection(self.db),[])
    def test_reject_unapproved_status(self):
        data=records();data[0]["publication_status"]="approved"
        with self.assertRaises(ValueError): stage(self.db,data,times(T1),T1,BASE)

if __name__=="__main__":
    unittest.main()
