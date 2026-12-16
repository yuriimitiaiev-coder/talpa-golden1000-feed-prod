"""Local SQLite reference for D1 snapshot lifecycle, not deployed.
Uses synthetic data in tests only. No live data is saved or uploaded.
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
 id TEXT PRIMARY KEY, created_at TEXT NOT NULL, sigma_at TEXT NOT NULL,
 za_at TEXT NOT NULL, item_count INTEGER NOT NULL CHECK(item_count>0),
 digest TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('ready','rejected'))
);
CREATE TABLE IF NOT EXISTS product_versions (
 snapshot_id TEXT NOT NULL REFERENCES snapshots(id), product_id TEXT NOT NULL,
 supplier TEXT NOT NULL CHECK(supplier IN ('SIGMA','ZAINSTRUMENTOM')),
 sku TEXT NOT NULL, category TEXT NOT NULL, record_json TEXT NOT NULL,
 PRIMARY KEY(snapshot_id,product_id), UNIQUE(snapshot_id,supplier,sku)
);
CREATE INDEX IF NOT EXISTS products_category ON product_versions(snapshot_id,category);
CREATE TABLE IF NOT EXISTS catalog_pointer (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 active_id TEXT REFERENCES snapshots(id), previous_id TEXT REFERENCES snapshots(id)
);
INSERT OR IGNORE INTO catalog_pointer(singleton,active_id,previous_id) VALUES(1,NULL,NULL);
"""

def utc(value):
    d=datetime.fromisoformat(value.replace("Z","+00:00"))
    if d.tzinfo is None:
        raise ValueError("timestamp must include offset")
    return d.astimezone(timezone.utc)

def init(db):
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)

def pointer(db):
    return db.execute("SELECT active_id,previous_id FROM catalog_pointer WHERE singleton=1").fetchone()

def fresh(source_times, now, max_hours=8):
    if set(source_times)!={"SIGMA","ZAINSTRUMENTOM"}:
        return False
    try:
        return all(0 <= (utc(now)-utc(t)).total_seconds() <= max_hours*3600 for t in source_times.values())
    except (ValueError,TypeError,AttributeError):
        return False

def stable_json(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def stage(db, records, source_times, now, min_counts, max_drop_fraction=0.2):
    if not fresh(source_times, now):
        raise ValueError("source freshness not verified")
    if set(min_counts)!={"SIGMA","ZAINSTRUMENTOM"} or any(v<=0 for v in min_counts.values()):
        raise ValueError("required baseline missing")
    rows=sorted(records,key=lambda r:r["id"])
    counts={s:0 for s in min_counts}
    keys=set()
    ids=set()
    for r in rows:
        key=(r["supplier"],r["sku"])
        if key in keys or r["id"] in ids or not r["sku"] or r["supplier"] not in counts:
            raise ValueError("invalid product identity")
        expected=hashlib.sha256((r["supplier"]+"\0"+r["sku"]).encode()).hexdigest()
        if r["id"] != expected:
            raise ValueError("invalid stable id")
        if r["publication_status"]!="review_required" or r["order_status"]!="blocked_pending_policy":
            raise ValueError("prototype must remain closed")
        keys.add(key); ids.add(r["id"]); counts[r["supplier"]]+=1
    if any(counts[s]<min_counts[s] for s in counts):
        raise ValueError("missing or incomplete source")
    digest=hashlib.sha256(stable_json(rows).encode()).hexdigest()
    version=hashlib.sha256(stable_json([source_times,digest]).encode()).hexdigest()
    with db:
        active,_=pointer(db)
        if active:
            previous=dict(db.execute("SELECT supplier,COUNT(*) FROM product_versions WHERE snapshot_id=? GROUP BY supplier",(active,)))
            for s in counts:
                if counts[s]<previous.get(s,0)*(1-max_drop_fraction):
                    raise ValueError("unexpected supplier count drop")
        exists=db.execute("SELECT digest,state FROM snapshots WHERE id=?",(version,)).fetchone()
        if exists:
            if exists!=(digest,"ready"):
                raise ValueError("snapshot conflict")
            return version
        db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?)",(version,now,source_times["SIGMA"],source_times["ZAINSTRUMENTOM"],len(rows),digest,"ready"))
        db.executemany("INSERT INTO product_versions VALUES(?,?,?,?,?,?)",[
            (version,r["id"],r["supplier"],r["sku"],r["category"],stable_json(r)) for r in rows
        ])
        if db.execute("SELECT COUNT(*) FROM product_versions WHERE snapshot_id=?",(version,)).fetchone()[0]!=len(rows):
            raise ValueError("incomplete snapshot")
    return version

def activate(db, version, expected_active, now):
    with db:
        current,previous=pointer(db)
        if current!=expected_active:
            raise ValueError("active version changed")
        target=db.execute("SELECT sigma_at,za_at,item_count,state,digest FROM snapshots WHERE id=?",(version,)).fetchone()
        if not target or target[3]!="ready" or not fresh({"SIGMA":target[0],"ZAINSTRUMENTOM":target[1]},now):
            raise ValueError("snapshot missing or stale")
        stored=db.execute("SELECT record_json FROM product_versions WHERE snapshot_id=? ORDER BY product_id",(version,)).fetchall()
        if len(stored)!=target[2] or hashlib.sha256(stable_json([json.loads(r[0]) for r in stored]).encode()).hexdigest()!=target[4]:
            raise ValueError("snapshot integrity failure")
        if current==version:
            return
        if current:
            old=db.execute("SELECT sigma_at,za_at FROM snapshots WHERE id=?",(current,)).fetchone()
            if any(utc(a)<utc(b) for a,b in zip(target[:2],old)):
                raise ValueError("older source cannot replace active snapshot")
        changed=db.execute("UPDATE catalog_pointer SET active_id=?,previous_id=? WHERE singleton=1 AND active_id IS ?",(version,current,expected_active)).rowcount
        if changed!=1:
            raise ValueError("activation race")

def rollback(db, expected_active):
    with db:
        current,previous=pointer(db)
        if current!=expected_active or not previous:
            raise ValueError("rollback unavailable or active changed")
        target=db.execute("SELECT item_count,digest,state FROM snapshots WHERE id=?",(previous,)).fetchone()
        stored=db.execute("SELECT record_json FROM product_versions WHERE snapshot_id=? ORDER BY product_id",(previous,)).fetchall()
        if not target or target[2]!="ready" or len(stored)!=target[0] or hashlib.sha256(stable_json([json.loads(r[0]) for r in stored]).encode()).hexdigest()!=target[1]:
            raise ValueError("rollback integrity failure")
        changed=db.execute("UPDATE catalog_pointer SET active_id=?,previous_id=? WHERE singleton=1 AND active_id IS ?",(previous,current,expected_active)).rowcount
        if changed!=1:
            raise ValueError("rollback race")
    return previous

def read_state(db, now):
    active,_=pointer(db)
    if not active:
        return {"active_id":None,"fresh":False,"orders_enabled":False}
    s=db.execute("SELECT sigma_at,za_at,item_count FROM snapshots WHERE id=?",(active,)).fetchone()
    return {"active_id":active,"item_count":s[2],"fresh":fresh({"SIGMA":s[0],"ZAINSTRUMENTOM":s[1]},now),"orders_enabled":False}

def public_projection(db):
    # Release gate remains closed until external approvals and allowlist exist.
    return []
