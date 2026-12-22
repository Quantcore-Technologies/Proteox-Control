"""Build fridge_gateway/decs_catalog.json from the Proteox manual's DECS API tables.

Input: text extracted from manual-api-values.pdf (MAN-NS-0002 rev H, "Components APIs").
Type column (manual p.377): T topic, E getter (call without parameters), W setter, H hybrid
(get without parameters / set with parameters). Only entries with E or H are kept as readable;
W-only (setters) are dropped entirely - this service never calls them.

    python tools/build_decs_catalog.py <manual text file>
"""
import json
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
start = next(i for i, l in enumerate(text) if re.sub(r"\s+", " ", l).strip() == "Components APIs")
TYPE = re.compile(r"^\s*([EHWT](?:\s+[EHWT])*)\s*(oi\.decs\..*)?$")
REC = re.compile(r"(Oi[A-Za-z]+)")
entries, section, i = [], None, start
while i < len(text):
    line = text[i].strip()
    m = TYPE.match(line)
    if not m:
        if line and not line.startswith(("=== PAGE", "System Manual", "Type WAMP")) and not line.startswith("oi.") \
                and len(line) < 60 and not REC.search(line) and line[0].isupper():
            section = line  # component heading, e.g. "PTR compressor(s)"
        i += 1
        continue
    types = set(m.group(1).split())
    parts, rec = [], None
    rest = (m.group(2) or "").strip()
    j = i
    while True:
        r = REC.search(rest)
        if r:
            parts.append(rest[:r.start()])
            rec = r.group(1)
            break
        parts.append(rest)
        j += 1
        if j >= len(text) or j - i > 6:
            break
        rest = text[j].strip()
        if rest.startswith(("=== PAGE", "System Manual")):
            rest = ""
    i = j + 1
    uri = re.sub(r"\s+", "", "".join(parts))
    if not uri.startswith("oi.decs.") or not rec:
        continue
    entries.append({"uri": uri, "types": sorted(types), "record": rec, "section": section,
                    "readable": bool(types & {"E", "H"})})

seen, out = set(), []
for e in entries:
    if e["readable"] and e["uri"] not in seen and "set_" not in e["uri"]:
        seen.add(e["uri"])
        out.append({k: e[k] for k in ("uri", "types", "record", "section")})
dest = Path(__file__).resolve().parents[1] / "fridge_gateway" / "decs_catalog.json"
dest.write_text(json.dumps({"source": "Proteox System Manual MAN-NS-0002 rev H, Components APIs (pp.377-410)",
                            "note": "Getters only (types E/H). Setters (W) excluded.", "entries": out}, indent=1),
                encoding="utf-8")
print(len(entries), "rows parsed;", len(out), "readable unique URIs ->", dest)
