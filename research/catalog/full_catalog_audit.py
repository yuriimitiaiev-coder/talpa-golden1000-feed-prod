"""B.5 private in-memory import rehearsal. No persistent file, cloud write,
artifact, activation, or public projection. Retrieval time is not feed freshness.
"""
import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from normalize_catalog import SUPPLIERS, normalize_with_audit, fetch, mapping, parse
from catalog_policy import audit_policy, evaluate
from snapshot_store import stable_json
from category_resolution import resolve, category_report

def source_date_status(data, now=None):
    """Report format/age of declared feed date, never assert verified freshness."""
    raw = parse(data).get("date")
    if not raw:
        return "missing"
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return "unparseable"
    if stamp.tzinfo is None:
        return "timezone_unspecified"
    age = ((now or datetime.now(timezone.utc)) - stamp).total_seconds()
    return "future" if age < 0 else "within_8h_unverified" if age <= 28800 else "older_than_8h"

def dry_run(sources, categories):
    if set(sources) != set(SUPPLIERS):
        raise ValueError("both sources required")
    db = sqlite3.connect(":memory:")
    try:
        db.execute("""CREATE TABLE private_items (
            id TEXT PRIMARY KEY, supplier TEXT NOT NULL, sku TEXT NOT NULL,
            category TEXT NOT NULL, private_json TEXT NOT NULL,
            UNIQUE(supplier, sku))""")
        db.execute("""CREATE TABLE private_exceptions (
            supplier TEXT NOT NULL, source_row INTEGER NOT NULL, reason TEXT NOT NULL,
            private_json TEXT NOT NULL, PRIMARY KEY(supplier,source_row))""")
        reports = {}
        all_records = []
        all_exceptions = []
        for supplier in SUPPLIERS:
            resolved, modes = resolve(supplier, sources[supplier], categories)
            exceptions = []
            records, audit = normalize_with_audit(supplier, sources[supplier], resolved, exceptions=exceptions)
            if Counter(e["reason"] for e in exceptions) != Counter({k: n for k, n in
                    (("missing_sku", audit["missing_sku_rows"]), ("duplicate_sku", audit["duplicate_rows"])) if n}):
                raise ValueError("exception reconciliation mismatch")
            db.executemany("INSERT INTO private_exceptions VALUES (?,?,?,?)",
                [(e["supplier"],e["source_row"],e["reason"],stable_json(e)) for e in exceptions])
            all_exceptions.extend(exceptions)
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
                                 "policy": audit_policy(records), "taxonomy": category_report(records,modes), "declared_date_status": source_date_status(sources[supplier])}
            all_records.extend(records)
        # Check canonical data byte-for-byte, not only row counts.
        actual = db.execute("SELECT id,supplier,sku,category,private_json FROM private_items ORDER BY id").fetchall()
        expected = sorted((r["id"],r["supplier"],r["sku"],r["category"],stable_json(r)) for r in all_records)
        if actual != expected:
            raise ValueError("private import round-trip mismatch")
        exception_rows = db.execute("SELECT supplier,source_row,reason,private_json FROM private_exceptions ORDER BY supplier,source_row").fetchall()
        if exception_rows != sorted((e["supplier"],e["source_row"],e["reason"],stable_json(e)) for e in all_exceptions):
            raise ValueError("exception round-trip mismatch")
        sizes = [len(row[4].encode("utf-8")) for row in actual] + [len(row[3].encode("utf-8")) for row in exception_rows]
        total_bytes = sum(sizes)
        return {"status":"PASS", "scope":"LOCAL_MEMORY_ONLY", "suppliers":reports,
                "private_count":len(actual), "private_exception_count":len(exception_rows), "public_count":0, "orders_enabled":False,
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
