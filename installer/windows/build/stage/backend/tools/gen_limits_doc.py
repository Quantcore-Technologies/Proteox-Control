"""Regenerate the default table at the end of docs/LIMITS.md from fridge_gateway/limits.py."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fridge_gateway.limits import DEFAULT_SETTINGS, effective  # noqa: E402

NI, PI, EL = "\u2212\u221e", "\u221e", " \u2026 "


def f(p):
    return (NI if p[0] is None else str(p[0])) + EL + (PI if p[1] is None else str(p[1]))


rows = ["| Channel | Unit | Better | Sensor range | Cold: optimal | Cold: alarm outside | Warm: optimal | Warm: alarm outside | Basis | Source |",
        "|---|---|---|---|---|---|---|---|---|---|"]
for ch, e in effective(DEFAULT_SETTINGS).items():
    c, w = e["profiles"]["cold"], e["profiles"]["warm"]
    basis = "PROVISIONAL" if e["source"].startswith("PROVISIONAL") else "derived" if e["derived"] else "manual / existing rule"
    rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (ch, e["unit"], e.get("better", "band"), f(e["sensorRange"]), f(c["optimal"]), f(c["alarm"]),
                                                             f(w["optimal"]), f(w["alarm"]), basis, e["source"].replace("|", "/")))
doc = ROOT.parent / "docs" / "LIMITS.md"
text = doc.read_text(encoding="utf-8")
head = text[:text.index("## Default table")] + "## Default table\n\n"
doc.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")
print(len(rows) - 2, "rows written to", doc)
