"""Check each English section against its Sinhala source, then combine them.

For every si_partNN.txt / en_partNN.txt pair it checks that:
  - the "[h:mm:ss] Speaker N" prefixes are identical and in the same order,
  - no Sinhala characters remain in the English text,
  - no English turn is much shorter than its Sinhala turn (a sign of omission).
The combined file is written only if every section passes.

Usage:  py -I -X utf8 verify_and_combine.py            check all parts, combine if all pass
        py -I -X utf8 verify_and_combine.py 03 05      check only these parts, do not combine
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / ("SVR V5 - Wallet Admin Walkthrough Series 02 - Session 02-20261201_114451"
                     "-Meeting Recording - English.txt")
TURN = re.compile(r"(?m)^(\[\d+:\d{2}:\d{2}\] Speaker \d+):[ \t]*(.*?)(?=^\[\d+:\d{2}:\d{2}\] |\Z)", re.S)
SINHALA = re.compile(r"[඀-෿]")


def turns(path):
    return [(p, body.strip()) for p, body in TURN.findall(path.read_text(encoding="utf-8"))]


only = [a.zfill(2) for a in sys.argv[1:] if a.isdigit()]
all_ok = True
sections = []
for si_path in sorted(HERE.glob("si_part*.txt")):
    if only and si_path.stem[-2:] not in only:
        continue
    en_path = HERE / si_path.name.replace("si_", "en_")
    if not en_path.exists():
        print(f"{en_path.name}: MISSING")
        all_ok = False
        continue
    si, en = turns(si_path), turns(en_path)
    problems = []
    if [p for p, _ in si] != [p for p, _ in en]:
        si_set, en_set = [p for p, _ in si], [p for p, _ in en]
        missing = [p for p in si_set if p not in en_set]
        extra = [p for p in en_set if p not in si_set]
        problems.append(f"prefix mismatch ({len(si)} vs {len(en)} turns; missing {missing[:5]}, extra {extra[:5]})")
    left = len(SINHALA.findall(en_path.read_text(encoding="utf-8")))
    if left:
        problems.append(f"{left} Sinhala characters left")
    short = [p for (p, s), (_, e) in zip(si, en) if len(s) >= 120 and len(e) < 0.55 * len(s)]
    if short:
        problems.append(f"possibly shortened turns: {short}")
    first = en_path.read_text(encoding="utf-8").lstrip().splitlines()[0]
    si_first = si_path.read_text(encoding="utf-8").lstrip().splitlines()[0]
    if first != si_first:
        problems.append(f"header line differs: {first!r}")
    unsure = en_path.read_text(encoding="utf-8").count("[?]")
    print(f"{en_path.name}: {len(en)}/{len(si)} turns, [?]={unsure} -> {'OK' if not problems else '; '.join(problems)}")
    all_ok &= not problems
    sections.append(en_path.read_text(encoding="utf-8").strip())

if only:
    sys.exit(0 if all_ok else 1)
if not all_ok and "--force" not in sys.argv:
    sys.exit("\nNot combined: fix the sections above first (or pass --force).")
OUT.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
print(f"\nCombined English transcript: {OUT}")
