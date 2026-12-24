"""
Builds exoplanet_mass_types.csv: how the masses in exoplanets.csv were found.

Uses the free NASA Exoplanet Archive (no account). exoplanets.csv is only read.
A planet whose mass in the archive has changed since exoplanets.csv was made
gets the type "unknown", because the archive's label describes its new mass.
"""
import csv
import io
import os
import sys

import requests

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

URL = "https://exoplanetarchive.ipac.caltech.edu/TAP/sync"
QUERY = "select pl_name,pl_bmassj,pl_bmassprov,pl_bmassjlim from pscomppars"
TARGET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exoplanet_mass_types.csv")
TOLERANCE = 0.01        # relative; the archive's values are rounded


def mass_type(listed, archive):
    """Type of the mass `listed` (Jupiter masses), from the archive's row for the same planet, or None."""
    if not archive or not archive["pl_bmassj"] or abs(float(archive["pl_bmassj"]) / listed - 1) > TOLERANCE:
        return "unknown"
    if archive["pl_bmassjlim"] == "1":
        return "upper limit"
    if archive["pl_bmassjlim"] == "-1" or archive["pl_bmassprov"] == "Msini":
        return "minimum"
    return "from radius" if archive["pl_bmassprov"] == "M-R relationship" else "mass"


def main():
    import catalog
    reply = requests.get(URL, params={"query": QUERY, "format": "csv"}, timeout=120)
    reply.raise_for_status()
    archive = {row["pl_name"]: row for row in csv.DictReader(io.StringIO(reply.text))}
    if len(archive) < 5000:
        raise SystemExit(f"Unexpected answer from the archive ({len(archive)} planets). Nothing was changed.")
    with open(TARGET, "w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["pl_name", "mass_type"])
        for row in catalog.exoplanets():
            mass = catalog.number(row, "pl_bmassj")
            if mass:
                out.writerow([row["pl_name"], mass_type(mass, archive.get(row["pl_name"]))])
    print(f"Written: {TARGET}")


if __name__ == "__main__":
    main()
