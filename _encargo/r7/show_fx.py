import json
import sys

path = sys.argv[1]
with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
for p in data.get("placement_points", []):
    print("PLACEMENT", json.dumps(p, sort_keys=True))
surf = data.get("certifying_capture", {}).get("surfaces", {})
for sid, s in surf.items():
    slim = {k: v for k, v in s.items() if k not in ("place_ground_op",)}
    print("SURFACE", sid, json.dumps(slim, sort_keys=True))
    op = s.get("place_ground_op")
    if op:
        print("   op order args keys", list(op["order"]["args"].keys()))
        print("   op read keys", list(op["result"]["read"].keys()))
        print("   op read sv", op["result"]["read"].get("sv"))
        print("   op read nv", op["result"]["read"].get("nv"))
print("ACCRED", json.dumps(data.get("accreditation"), sort_keys=True))
cert = data.get("certifying_capture", {})
print("CERT keys", sorted(cert.keys()))
print("CERT hello", json.dumps(cert.get("certifying_hello"), sort_keys=True))
for pid, p in cert.get("patches", {}).items():
    print("PATCH", pid, "keys", sorted(p.keys()))
