import json
d = json.load(open("pipeline_output.json", encoding="utf-8"))
for r in d:
    names = []
    for p in r.get("products", []):
        n = (p.get("sub_product") or p.get("category")) if isinstance(p, dict) else str(p)
        if n and n not in names:
            names.append(n)
    r["products"] = names
json.dump(d, open("pipeline_output_flat.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("done:", len(d), "records")