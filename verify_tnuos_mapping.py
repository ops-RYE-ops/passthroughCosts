"""
verify_tnuos_mapping.py  —  sanity check for the GSP -> TNUoS zone map
================================================================
The locational TNUoS zone for each GSP group is built automatically by
extract_tnuos.py (matching region NAME between the TNUoS charges file and
Elexon's Zones-to-GSP file, because the two sources number zones
differently). This script asserts the generated tnuos_gsp_zone.csv against a
known-good reference table, so a future yearly rebuild auto-flags any drift.

The reference below was independently cross-checked against a third-party
TNUoS tool (DEMAND_ZONE_FROM_GSP_GROUP) and agreed on all 14 groups.

USAGE
    python verify_tnuos_mapping.py
Exit code 0 = all good; 1 = a mismatch or missing group (details printed).
"""

import csv
import os
import sys

# Known-good GSP group -> TNUoS demand zone (1–14). Update only if the
# official zone definitions genuinely change — and re-verify if you do.
REFERENCE_GSP_ZONE = {
    "_A": 9,   # Eastern
    "_B": 7,   # East Midlands
    "_C": 12,  # London
    "_D": 6,   # N Wales & Mersey
    "_E": 8,   # Midlands
    "_F": 3,   # Northern
    "_G": 4,   # North West
    "_H": 13,  # Southern
    "_J": 11,  # South East
    "_K": 10,  # South Wales
    "_L": 14,  # South Western
    "_M": 5,   # Yorkshire
    "_N": 2,   # Southern Scotland
    "_P": 1,   # Northern Scotland
}

CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "tnuos_gsp_zone.csv")


def main():
    if not os.path.exists(CSV_PATH):
        print(f"✗ {CSV_PATH} not found — run extract_tnuos.py with the Elexon "
              f"Zones-to-GSP file first.")
        return 1

    generated = {}
    with open(CSV_PATH, newline="") as f:
        for row in csv.DictReader(f):
            generated[str(row["gsp_group"]).strip()] = int(float(row["tnuos_zone"]))

    problems = []
    for gsp, expected in sorted(REFERENCE_GSP_ZONE.items()):
        got = generated.get(gsp)
        if got is None:
            problems.append(f"  {gsp}: MISSING from tnuos_gsp_zone.csv")
        elif got != expected:
            problems.append(f"  {gsp}: got zone {got}, expected {expected}")

    # also flag any extra GSP groups not in the reference
    for gsp in sorted(generated):
        if gsp not in REFERENCE_GSP_ZONE:
            problems.append(f"  {gsp}: present in CSV but not in reference table")

    if problems:
        print("✗ TNUoS GSP->zone map does NOT match the known-good reference:")
        print("\n".join(problems))
        print("\nInvestigate before trusting locational TNUoS charges.")
        return 1

    print(f"✓ TNUoS GSP->zone map verified — all {len(REFERENCE_GSP_ZONE)} "
          f"groups match the known-good reference.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
