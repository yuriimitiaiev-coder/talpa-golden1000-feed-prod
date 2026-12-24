"""CATALOG-001B.1: private in-memory normalization, aggregate output only.
No deploy, no source XML persistence, no public catalog or checkout.
"""
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from catalog_policy import audit_policy
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

BASE = Path(__file__).resolve().parent
SUPPLIERS = ("SIGMA", "ZAINSTRUMENTOM")
MAX_BYTES = 100_000_000

def clean(value):
    return unicodedata.normalize("NFC", (value or "").strip())

def positive(value):
    try:
        n = Decimal(clean(value).replace(",", "."))
        return n if n.is_finite() and n > 0 else None
    except (InvalidOperation, ValueError):
        return None

def integer(value, allow_zero=False):
    try:
        n = Decimal(clean(value).replace(",", "."))
        if n.is_finite() and n == n.to_integral_value() and (n >= 0 if allow_zero else n > 0):
            return int(n)
    except (InvalidOperation, ValueError, OverflowError):
        pass
    return None

def parse(data):
    if len(data) > MAX_BYTES or re.search(br"<!ENTITY", data, re.I):
        raise ValueError("unsafe or oversized XML")
    root = ET.fromstring(data)
    if not root.findall(".//offer"):
        raise ValueError("empty supplier feed")
    return root

def mapping():
    doc = json.loads((BASE / "category_mapping_draft.json").read_text(encoding="utf-8"))
    rows = {}
    for m in doc["mappings"]:
        key = (m["supplier"], m["source_category_id"])
        if key in rows or m["category"] not in doc["categories"]:
            raise ValueError("invalid mapping")
        rows[key] = m["category"]
    return rows

def normalize_offer(supplier, offer, categories, duplicate=False):
    sku = clean(offer.findtext("vendorCode"))
    if not sku:
        return None
    params = {}
    for p in offer.findall("param"):
        name = clean(p.get("name"))
        if name:
            params.setdefault(name, []).append(clean(p.text))
    def param(name):
        values = params.get(name, [])
        return values[0] if values and len(set(values)) == 1 else None
    flags = set()
    name_ua = clean(offer.findtext("name_ua"))
    name_original = clean(offer.findtext("name"))
    category_id = clean(offer.findtext("categoryId"))
    category = categories.get((supplier, category_id), "review")
    if category == "review":
        flags.add("classification_review")
    if not name_ua and not name_original:
        flags.add("missing_name")
    photos = sum(bool(clean(p.text)) for p in offer.findall("picture"))
    if not photos:
        flags.add("missing_photo")
    currency = clean(offer.findtext("currencyId"))
    price = positive(offer.findtext("price"))
    oldprice = positive(offer.findtext("oldprice"))
    if currency != "UAH":
        flags.add("currency_review")
    if price is None:
        flags.add("invalid_price")
    candidate = price if currency == "UAH" else None
    if supplier == "ZAINSTRUMENTOM" and price and oldprice and oldprice > price:
        if currency == "UAH":
            candidate = oldprice
        flags.add("supplier_promotion_review")
    elif supplier == "ZAINSTRUMENTOM" and (offer.find("oldprice") is not None or offer.find("discount") is not None):
        flags.add("supplier_promotion_review")
    if duplicate:
        flags.add("duplicate_source_sku")
    available = offer.get("available")
    stock = integer(offer.findtext("quantity_in_stock"), allow_zero=True) if supplier == "ZAINSTRUMENTOM" else None
    availability = {"true":"supplier_available", "false":"supplier_unavailable"}.get(available,"unknown")
    if availability == "unknown" or (supplier == "ZAINSTRUMENTOM" and availability == "supplier_available" and stock == 0):
        flags.add("availability_review")
        availability = "unknown"
    if stock is None and availability == "supplier_available":
        flags.add("quantity_unconfirmed")
    dimensions = [positive(param(k)) for k in ("Довжина упаковки, мм","Ширина упаковки, мм","Висота упаковки, мм")]
    if any(x is not None and x > 1200 for x in dimensions):
        logistics = "oversize_review"
        flags.add("oversize_review")
    elif all(x is not None for x in dimensions):
        logistics = "dimensions_within_limit"
    else:
        logistics = "package_dimensions_unknown"
        flags.add("package_dimensions_unknown")
    words = " ".join([name_ua, name_original, offer.findtext("description_ua") or "", offer.findtext("description") or ""])
    if re.search(r"(?:тільки|лише)\s+самовив[іо]з|только\s+самовывоз|самовывоз\s+только", words, re.I):
        logistics = "pickup_only_review"
        flags.add("pickup_only_review")
    minimum = integer(param("Мінімальна партія замовлення, шт"))
    if minimum is None:
        flags.add("minimum_quantity_unconfirmed")
    unit = param("Базова одиниця")
    if not unit:
        flags.add("unit_unconfirmed")
    if minimum and stock is not None and stock < minimum and availability == "supplier_available":
        flags.add("minimum_exceeds_stock")
    # Supplier price is a candidate, never a confirmed direct selling price.
    # No claim of publication rights, margin, logistics or reservable inventory.
    return {
        "id": hashlib.sha256((supplier + "\0" + sku).encode("utf-8")).hexdigest(),
        "supplier": supplier, "sku": sku, "category": category,
        # Private procurement identity; never serialize directly to the public API.
        # A source retail price is NOT a verified wholesale cost.
        "procurement": {
            "supplier": supplier, "supplier_sku": sku,
            "source_offer_id": clean(offer.get("id")) or None,
            "supplier_product_url": None,
            "purchase_price_uah": None,
        },
        "name_ua": name_ua or None, "name_original": name_original or None,
        "source_category": category_id, "photo_count": photos,
        "candidate_rrp_uah": str(candidate) if candidate is not None else None,
        "availability": availability, "quantity_reported": stock,
        "minimum_quantity_reported": minimum, "unit_reported": unit,
        "logistics": logistics, "flags": sorted(flags),
        "publication_status": "review_required",
        "order_status": "blocked_pending_policy",
    }

def normalize_with_audit(supplier, data, categories, *, exceptions=None):
    if supplier not in SUPPLIERS:
        raise ValueError("unknown supplier")
    root = parse(data)
    by_sku, counts = {}, Counter()
    raw_count = 0
    def retain_exception(ordinal, node, reason):
        if exceptions is not None:
            exceptions.append({
                "supplier": supplier, "source_row": ordinal, "reason": reason,
                "supplier_sku": clean(node.findtext("vendorCode")) or None,
                "source_offer_id": clean(node.get("id")) or None,
                "source_category": clean(node.findtext("categoryId")) or None,
                "name": clean(node.findtext("name_ua")) or clean(node.findtext("name")) or None,
                "source_available": node.get("available"),
                "source_row_sha256": hashlib.sha256(ET.tostring(node, encoding="utf-8")).hexdigest(),
            })
    for offer in root.findall(".//offer"):
        raw_count += 1
        sku = clean(offer.findtext("vendorCode"))
        if not sku:
            counts["missing_sku_rows"] += 1
            retain_exception(raw_count, offer, "missing_sku")
            continue
        counts[sku + "\0"] += 1
        prior = by_sku.get(sku)
        if prior is None:
            by_sku[sku] = (raw_count, offer)
        elif prior[1].get("available") != "true" and offer.get("available") == "true":
            retain_exception(prior[0], prior[1], "duplicate_sku")
            by_sku[sku] = (raw_count, offer)
        else:
            retain_exception(raw_count, offer, "duplicate_sku")
    records = [normalize_offer(supplier, offer, categories, counts[sku + "\0"] > 1)
               for sku, (_, offer) in sorted(by_sku.items())]
    duplicate_rows = sum(counts[sku + "\0"] - 1 for sku in by_sku)
    audit = {
        "raw_rows": raw_count, "unique_records": len(records),
        "missing_sku_rows": counts["missing_sku_rows"], "duplicate_rows": duplicate_rows,
    }
    if raw_count != len(records) + audit["missing_sku_rows"] + duplicate_rows:
        raise ValueError("source reconciliation mismatch")
    if len({r["id"] for r in records}) != len(records):
        raise ValueError("identity collision")
    return records, audit

def normalize(supplier, data, categories):
    records, audit = normalize_with_audit(supplier, data, categories)
    return records, audit["missing_sku_rows"]

def summarize(records, missing):
    return {
        "unique_records": len(records), "missing_sku_rows": missing,
        "availability": dict(Counter(r["availability"] for r in records)),
        "logistics": dict(Counter(r["logistics"] for r in records)),
        "flags": dict(Counter(f for r in records for f in r["flags"])),
        "categories": dict(Counter(r["category"] for r in records)),
        "public_records": sum(r["publication_status"] != "review_required" for r in records),
        "order_enabled": sum(r["order_status"] != "blocked_pending_policy" for r in records),
    }

def fetch(env):
    url = os.environ.get(env, "")
    if not url.startswith("https://"):
        raise ValueError("missing HTTPS feed")
    with urlopen(Request(url, headers={"User-Agent":"TALPA-Catalog-Research/1.0"}), timeout=120) as response:
        data = response.read(MAX_BYTES + 1)
    if not 500 <= len(data) <= MAX_BYTES:
        raise ValueError("unexpected feed size")
    return data

def main():
    categories = mapping()
    result = {}
    failed = False
    for supplier, env in (("SIGMA","SIGMA_FEED_URL"),("ZAINSTRUMENTOM","ZA_FEED_URL")):
        try:
            records, missing = normalize(supplier, fetch(env), categories)
            result[supplier] = summarize(records, missing)
            result[supplier]['commercial_policy_draft'] = audit_policy(records)
            del records
        except Exception as exc:
            result[supplier] = {"status":"HOLD","error_type":type(exc).__name__}
            failed = True
    # Only aggregate counters; no SKU, source URLs, supplier files or descriptions.
    print("NORMALIZATION_AUDIT " + json.dumps(result, ensure_ascii=False, sort_keys=True))
    return int(failed)

if __name__ == "__main__":
    sys.exit(main())
