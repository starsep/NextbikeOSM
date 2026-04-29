import asyncio
import time

from diskcache import Cache
from starsep_utils import OverpassResult, downloadOverpassData

from configuration import OVERPASS_URL, cache_directory

cache_overpass = Cache(str(cache_directory / "overpass"))


@cache_overpass.memoize()
def fetch_overpass_data(
    place_name: str,
    bbox: tuple[float, float, float, float],
    admin_level: int,
) -> OverpassResult:
    (min_lat, min_lon, max_lat, max_lon) = bbox
    query = f"""
    area[admin_level={admin_level}][name="{place_name}"]->.searchArea;
    (
        nwr[amenity=bicycle_rental](area.searchArea);
        nwr[amenity=bicycle_rental]({min_lat}, {min_lon}, {max_lat}, {max_lon});
        nwr[amenity=bicycle_parking]["disused:amenity"=bicycle_rental](area.searchArea);
        nwr[amenity=bicycle_parking]["disused:amenity"=bicycle_rental]({min_lat}, {min_lon}, {max_lat}, {max_lon});
    );
    (._;>;);
    out body;
    """
    result = asyncio.run(
        downloadOverpassData(
            query=query, overpassUrl=OVERPASS_URL, userAgent="starsep/NextbikeOSM"
        ),
    )
    # Overpass return 429 when requesting too often
    time.sleep(10)
    return result
