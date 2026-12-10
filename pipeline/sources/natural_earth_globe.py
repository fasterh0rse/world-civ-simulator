"""Natural Earth 1:50m countries, lakes and rivers for the whole Earth.

The US map's `natural_earth` source clips these same files to a box around the
lower 48. This source keeps the world, so the globe builder can draw every
country. Files are pinned to the same release tag.
"""

from ..core.geo import geojson_lines, geojson_rings, load_geojson
from ..core.source import Source, SourceInfo

TAG = "v5.1.2"
BASE = f"https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{TAG}/geojson"


class NaturalEarthGlobe(Source):
    info = SourceInfo(
        id="natural_earth_globe",
        title="Natural Earth 1:50m (world countries, lakes, rivers)",
        publisher="Natural Earth",
        homepage="https://www.naturalearthdata.com/",
        license="Public domain",
        description="Every country, plus large lakes and major rivers, for the world map. "
        f"Files are pinned to the natural-earth-vector release {TAG}. "
        "The contiguous-US map uses a separate clip of the same publisher.",
        used_for=["World-map countries", "World-map lakes", "World-map rivers"],
    )

    FILES = ["ne_50m_admin_0_countries", "ne_50m_lakes", "ne_50m_rivers_lake_centerlines"]

    def _path(self, name):
        return f"{TAG}/{name}.geojson"

    def fetch(self, force=False):
        for name in self.FILES:
            self.download(f"{BASE}/{name}.geojson", self._path(name), force=force)

    def _features(self, name):
        return load_geojson(self.raw_dir / self._path(name))

    def process(self):
        # One record per ADM0_A3. Natural Earth sometimes splits a country (the
        # antimeridian, or a dependency) into features that share a code.
        merged: dict[str, dict] = {}
        order: list[str] = []
        for f in self._features("ne_50m_admin_0_countries"):
            geom = f.get("geometry")
            if not geom:
                continue
            rings = geojson_rings(geom)
            if not rings:
                continue
            p = f["properties"]
            iso = str(p.get("ADM0_A3") or p.get("ISO_A3") or "").strip()
            name = str(p.get("NAME") or p.get("ADMIN") or iso or "Unknown").strip()
            key = iso if iso and iso != "-99" else name
            if key in merged:
                merged[key]["rings"].extend(rings)
                continue
            merged[key] = {"iso": iso or key, "name": name, "rings": rings}
            order.append(key)
        countries = [merged[k] for k in order]
        countries.sort(key=lambda c: c["name"])

        lakes = []
        for f in self._features("ne_50m_lakes"):
            geom = f.get("geometry")
            if not geom:
                continue
            rings = geojson_rings(geom)
            if rings:
                p = f["properties"]
                lakes.append({"name": p.get("name") or None, "scalerank": p.get("scalerank"), "rings": rings})

        rivers = []
        for f in self._features("ne_50m_rivers_lake_centerlines"):
            p = f["properties"]
            geom = f.get("geometry")
            if not geom:
                continue
            for line in geojson_lines(geom):
                if len(line) >= 2:
                    rivers.append({
                        "name": p.get("name") or None,
                        "rank": p.get("scalerank", 10),
                        "featurecla": p.get("featurecla"),
                        "line": line,
                    })
        print(f"    {len(countries)} countries, {len(lakes)} lakes, {len(rivers)} river lines")
        return {
            "vintage": f"Natural Earth {TAG} (1:50m)",
            "_files": [self._path(n) for n in self.FILES],
            "countries": countries,
            "lakes": lakes,
            "rivers": rivers,
        }
