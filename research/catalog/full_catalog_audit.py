"""B.5 private in-memory import rehearsal. No persistent file, cloud write,
artifact, activation, or public projection. Retrieval time is not feed freshness.
"""
import hashlib
import json
import sqlite3
from collections import Counter
from normalize_catalog import SUPPLIERS, normalize_with_audit, fetch, mapping
from catalog_policy import audit_policy, evaluate
from snapshot_store import stable_json

def dry_run(sources, categories):
    if set(sources) != set(SUPPLIERS):
        raise ValueError("both sources required")
    db = sqlite3.connect(":memory:")
    try:
        db.execute("""CREATE TABLE private_items (
            id TEXT PRIMARY KEY, supplier TEXT NOT NULL, sku TEXT NOT NULL,
            category TEXT NOT NULL, private_json TEXT NOT NULL,
            UNIQUE(supplier, sku))""")
        reports = {}
        all_records = []
        for supplier in SUPPLIERS:
            records, audit = normalize_with_audit(supplier, sources[supplier], categories)
            if not records:
                raise ValueError("empty normalized source")
            for r in records:
                if r["id"] != hashlib.sha256((supplier+"\0"+r["sku"]).encode()).hexdigest():
                    raise ValueError("identity mismatch")
                p = r["procurement"]
                if p["supplier"] != supplier or p["supplier_sku"] != r["sku"]:
                    raise ValueError("procurement identity mismatch")
                if r["publication_status"] != "review_required" or r["order_status"] != "blocked_pending_policy":
                    raise ValueError("publication gate violation")
                policy = evaluate(r)
                if not policy["display_candidate"] or not policy["request_candidate"] or any(policy[k] for k in ("display_allowed","request_allowed","invoice_enabled")):
                    raise ValueError("coverage or publication gate violation")
            db.executemany("INSERT INTO private_items VALUES (?,?,?,?,?)",
                [(r["id"],r["supplier"],r["sku"],r["category"],stable_json(r)) for r in records])
            reports[supplier] = {**audit, "availability": dict(Counter(r["availability"] for r in records)),
                                 "policy": audit_policy(records)}
            all_records.extend(records)
        # Check canonical data byte-for-byte, not only row counts.
        actual = db.execute("SELECT id,supplier,sku,category,private_json FROM private_items ORDER BY id").fetchall()
        expected = sorted((r["id"],r["supplier"],r["sku"],r["category"],stable_json(r)) for r in all_records)
        if actual != expected:
            raise ValueError("private import round-trip mismatch")
        sizes = [len(row[4].encode("utf-8")) for row in actual]
        total_bytes = sum(sizes)
        return {"status":"PASS", "scope":"LOCAL_MEMORY_ONLY", "suppliers":reports,
                "private_count":len(actual), "public_count":0, "orders_enabled":False,
                "payload_bytes":total_bytes, "largest_record_bytes":max(sizes),
                "within_draft_d1_caps":len(actual)<=20000 and total_bytes<=8*1024*1024 and max(sizes)<=16*1024,
                "source_freshness_verified":False}
    finally:
        db.close()

def main():
    try:
        report=dry_run({"SIGMA":fetch("SIGMA_FEED_URL"), "ZAINSTRUMENTOM":fetch("ZA_FEED_URL")},mapping())
    except Exception as exc:
        print("FULL_CATALOG_IMPORT_AUDIT "+json.dumps({"status":"HOLD","error_type":type(exc).__name__}))
        return 1
    print("FULL_CATALOG_IMPORT_AUDIT "+json.dumps(report,ensure_ascii=False,sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
