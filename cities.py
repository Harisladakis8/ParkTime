"""City lookup using the bundled GeoNames extract, ordered by population."""
import gzip
import unicodedata
from functools import lru_cache
from pathlib import Path


def normalize(name):
    return "".join(char for char in unicodedata.normalize("NFD", name.strip().casefold())
                   if not unicodedata.combining(char))


@lru_cache(maxsize=1)
def city_index():
    index = {}
    with gzip.open(Path(__file__).parent / "resources/cities.tsv.gz", "rt", encoding="utf-8") as rows:
        for row in rows:
            country, lat, lng, names = row.rstrip("\n").split("\t")
            point = (float(lat), float(lng))
            for name in names.split("|"):
                index.setdefault(name, []).append((country, point))
    return index


def locate(name):
    city, _, country = normalize(name).partition(",")
    if not city:
        return None
    for code, point in city_index().get(city.strip(), []):
        if not country.strip() or code == country.strip().upper():
            return point
    return None
