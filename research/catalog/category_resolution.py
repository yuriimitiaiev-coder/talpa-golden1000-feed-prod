"""Conservative draft taxonomy reconciliation, private in memory only."""
from collections import Counter, defaultdict
import json
from normalize_catalog import BASE, clean, parse

def normalized_name(value):
    return " ".join(clean(value).casefold().split())

def draft_rows():
    return json.loads((BASE / "category_mapping_draft.json").read_text(encoding="utf-8"))["mappings"]

def resolve(supplier, data, base, history=None):
    """Known IDs retained unless live labels conflict. Unknown IDs require an
    exact unambiguous same-supplier label match; no fuzzy/parent inheritance."""
    root = parse(data)
    known = {key: value for key, value in base.items() if key[0] == supplier}
    rows = [r for r in (draft_rows() if history is None else history) if r["supplier"] == supplier]
    names = defaultdict(set)
    named_ids = defaultdict(set)
    for row in rows:
        label = normalized_name(row["source_name"])
        if label:
            names[label].add(row["category"])
            named_ids[row["source_category_id"]].add(label)
    live = defaultdict(set)
    declared = set()
    for node in root.findall(".//categories/category"):
        key = clean(node.get("id"))
        if key:
            declared.add(key)
            live[key].add(normalized_name(node.text))
    modes = {}
    used = {clean(o.findtext("categoryId")) for o in root.findall(".//offer")}
    for key in used:
        k = (supplier, key)
        labels = live[key]
        label = next(iter(labels)) if len(labels) == 1 else ""
        prior = known.get(k)
        if key and prior and prior != "review" and (key not in declared or
                (label and (not named_ids[key] or label in named_ids[key]))):
            modes[key] = "known_id" if key in declared else "known_id_unverified_label"
        elif key and prior and prior != "review":
            known[k] = "review"
            modes[key] = "conflict"
        elif key and not prior and label and len(names.get(label, set())) == 1 and "review" not in names[label]:
            known[k] = next(iter(names[label]))
            modes[key] = "exact_label"
        else:
            known[k] = "review"
            modes[key] = "unresolved"
    return known, modes

def category_report(records, modes):
    return {"categories": dict(Counter(r["category"] for r in records)),
            "record_resolution": dict(Counter(modes[r["source_category"]] for r in records)),
            "category_resolution": dict(Counter(modes.values()))}
