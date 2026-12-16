"""Draft policy: eligibility classification only, never issue or enable invoices.
All external approvals remain false in live research.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation

# Narrow source categories for preliminary logistics triage, not shipping approval.
SMALL_ITEM_CANDIDATES = {
    "SIGMA": {"106","112","124","148","1356","667","668","670","671","672","674","677","678","679","676","161","630","659","662","663"},
    "ZAINSTRUMENTOM": {"115881077","116005632","116006177","116006442","116085057","116085155","137379642"},
}

def evaluate(record, *, publication_rights=False, taxonomy_approved=False,
             commercial_policy_approved=False, source_fresh=False,
             quantity_confirmed=False, logistics_confirmed=False,
             unit_and_minimum_confirmed=False, price_and_margin_confirmed=False):
    flags = set(record["flags"])
    hard = flags & {"classification_review","missing_name","missing_photo",
                    "duplicate_source_sku","pickup_only_review","oversize_review"}
    if not record.get("candidate_rrp_uah"):
        hard.add("price_unconfirmed")
    if record["logistics"] in {"pickup_only_review","oversize_review"}:
        hard.add(record["logistics"])
    candidate = not hard
    if record["logistics"] == "dimensions_within_limit":
        triage = "explicit_dimensions_within_limit"
    elif record["logistics"] in {"pickup_only_review","oversize_review"}:
        triage = "restricted_review"
    elif record["source_category"] in SMALL_ITEM_CANDIDATES.get(record["supplier"], set()):
        triage = "small_item_candidate"
    else:
        triage = "logistics_review"
    display = candidate and publication_rights and taxonomy_approved and commercial_policy_approved
    request_candidate = candidate and record["availability"] == "supplier_available"
    request = display and request_candidate and source_fresh
    invoice_checks = {
        "request_allowed": request,
        "quantity_confirmed": quantity_confirmed,
        "logistics_confirmed": logistics_confirmed,
        "unit_and_minimum_confirmed": unit_and_minimum_confirmed,
        "price_and_margin_confirmed": price_and_margin_confirmed,
    }
    # This is a line-level checklist only. Whole order total, delivery charges,
    # customer data, idempotency and payment terms belong to the order service.
    line_checks_pass = all(invoice_checks.values())
    return {
        "display_candidate": candidate,
        "request_candidate": request_candidate,
        "display_allowed": display,
        "request_allowed": request,
        "invoice_line_checks_pass": line_checks_pass,
        "invoice_enabled": False,
        "logistics_triage": triage,
        "blocking_flags": sorted(hard),
    }

def audit_policy(records):
    counts = Counter()
    for r in records:
        p = evaluate(r)
        for field in ("display_candidate","request_candidate","display_allowed",
                      "request_allowed","invoice_line_checks_pass","invoice_enabled"):
            counts[field] += bool(p[field])
        counts["logistics_" + p["logistics_triage"]] += 1
        for reason in p["blocking_flags"]:
            counts["blocked_" + reason] += 1
    return dict(counts)
