"""ETOPO1 relief for the whole Earth, sampled every 15 arc-minutes (~28 km).

The US map's `etopo` source only covers the lower 48. This one is a separate
source so that download stays small. Four latitude bands stay under ERDDAP's
comfort zone and still tile the globe exactly (the shared edge is not repeated).
"""

import csv

from ..core.source import Source, SourceInfo

# 15 arc-minutes. ETOPO1 is 1 arc-minute and grid-registered on whole minutes,
# and 15 divides the grid, so every sample sits on a real cell.
STRIDE = 15
DLON = STRIDE / 60
# Longitude stops at 179.75 so the antimeridian is stored once (as -180).
LON0, LON1 = -180.0, 179.75
# Latitude bands meet but do not share a row: -45.25 then -45, and so on.
BANDS = ((-90.0, -45.25), (-45.0, -0.25), (0.0, 44.75), (45.0, 90.0))
BASE = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/etopo180.csv?altitude"


def _url(lat0: float, lat1: float) -> str:
    return (
        f"{BASE}%5B({_n(lat0)}):{STRIDE}:({_n(lat1)})%5D"
        f"%5B({_n(LON0)}):{STRIDE}:({_n(LON1)})%5D"
    )


def _n(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _file(lat0: float, lat1: float) -> str:
    return f"etopo_globe_lat{_n(lat0)}_{_n(lat1)}_stride{STRIDE}.csv"


class EtopoGlobe(Source):
    info = SourceInfo(
        id="etopo_globe",
        title="ETOPO1 global relief model (world)",
        publisher="NOAA National Centers for Environmental Information (via ERDDAP)",
        homepage="https://www.ncei.noaa.gov/products/etopo-global-relief-model",
        license="Public domain (U.S. Government work)",
        description="Land elevation and ocean depth for the whole Earth, sampled every ~28 km "
        "(ETOPO1 ice-surface, every 15th 1-arc-minute cell). Used for the world map's relief, "
        "hill-shading and ocean depth. The contiguous-US map keeps its own finer sample.",
        used_for=["World-map relief", "World-map ocean depth"],
    )

    def fetch(self, force=False):
        for lat0, lat1 in BANDS:
            self.download(_url(lat0, lat1), _file(lat0, lat1), force=force)

    def process(self):
        ncols = int(round((LON1 - LON0) / DLON)) + 1
        nrows = int(round(180 / DLON)) + 1
        alt = [None] * (ncols * nrows)
        filled = 0
        for lat0, lat1 in BANDS:
            with open(self.raw_dir / _file(lat0, lat1), newline="") as f:
                rows = csv.reader(f)
                next(rows), next(rows)  # header + units
                for la, lo, al in rows:
                    if al == "NaN":
                        continue
                    lat, lon = float(la), float(lo)
                    c = int(round((lon - LON0) / DLON))
                    r = int(round((90.0 - lat) / DLON))
                    if 0 <= c < ncols and 0 <= r < nrows:
                        alt[r * ncols + c] = int(float(al))
                        filled += 1
        missing = sum(v is None for v in alt)
        if missing:
            print(f"    ! {missing} elevation cells missing ({filled} filled)")
        # JSON nulls for the gaps. The builder skips them.
        return {
            "vintage": "ETOPO1 ice surface, 1 arc-minute, sampled every 15′ (~28 km)",
            "_files": [_file(a, b) for a, b in BANDS],
            "west": LON0,
            "north": 90.0,
            "dlon": DLON,
            "cols": ncols,
            "rows": nrows,
            "alt": alt,
        }
