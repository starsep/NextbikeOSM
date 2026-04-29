import dataclasses
import json
import urllib.parse
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from time import localtime, strftime

from jinja2 import Environment, PackageLoader
from starsep_utils import Element, GeoPoint, OverpassResult, Way, haversine

from common import MapFeatureTags
from mevo_parser import MevoParser, Station
from overpass_parser import fetch_overpass_data

DISTANCE_THRESHOLD_MISMATCH = 100
MAX_DISTANCE = 1000000
OSM_URL = "https://osm.org"
JOSM_URL = "http://localhost:8111"


def mevo_network_tags():
    # Should match https://nsi.guide/index.html?t=brands&k=amenity&v=bicycle_rental&tt=mevo
    network_tags = dict(
        amenity="bicycle_rental",
        brand="MEVO",
        network="MEVO",
        operator="CityBike Global",
        opening_hours="24/7",
    )
    network_tags["brand:wikidata"] = "Q60860236"
    network_tags["network:wikidata"] = "Q60860236"
    return network_tags


@dataclass
class MevoMatch:
    distance: float
    place: Station
    osm: Element
    osm_type: str
    ratio: float = 0.0

    @property
    def osm_mark_link(self):
        return f"{OSM_URL}?mlat={self.place.lat}&mlon={self.place.lon}#map=19/{self.place.lat}/{self.place.lon}"

    @property
    def josm_area_link(self):
        return f"{JOSM_URL}/load_and_zoom?top={self.place.lat}&bottom={self.place.lat}&left={self.place.lon}&right={self.place.lon}"

    @property
    def osm_link(self):
        return f"{OSM_URL}/{self.osm_type}/{self.osm.id}"

    @property
    def josm_link(self):
        return f"{JOSM_URL}/load_object?objects={self.osm_type[0]}{self.osm.id}"

    @property
    def tags(self) -> dict[str, str]:
        result = mevo_network_tags()
        result["ref:mevo"] = self.place.ref
        result["ref"] = ""
        result["name"] = "MEVO " + self.place.name
        result["capacity"] = str(self.place.capacity)
        return result

    @property
    def josm_tags(self):
        return urllib.parse.quote_plus(
            "|".join([f"{key}={value}" for key, value in self.tags.items()])
        )

    @property
    def add_josm_link(self):
        return f"{JOSM_URL}/add_node?lon={self.place.lon}&lat={self.place.lat}&addtags={self.josm_tags}"

    @property
    def update_josm_link(self):
        result = f"{JOSM_URL}/load_object?objects={self.osm_type[0]}{self.osm.id}&lon={self.place.lon}&lat={self.place.lat}&addtags={self.josm_tags}"
        if "disused:amenity" in self.osm.tags:
            result += "%7Cdisused:amenity="
        return result


@dataclass
class MevoMapFeatureTags(MapFeatureTags):
    pass


@dataclass(frozen=True)
class MapFeature(GeoPoint):
    tags: MevoMapFeatureTags

    @staticmethod
    def from_match(extra_tags: dict[str, str]):
        def foo(match: MevoMatch) -> MapFeature:
            return MapFeature(
                lat=match.place.lat,
                lon=match.place.lon,
                tags=MevoMapFeatureTags(
                    name=match.place.name,
                    extra_tags=extra_tags,
                ),
            )

        return foo

    def to_csv(self) -> str:
        return f"{self.lat},{self.lon},addNode " + self.tags.to_csv()


class MevoComparator:
    def __init__(self, data, overpass_result: OverpassResult, html=None):
        self.data = data
        self.overpassResult = overpass_result
        self.matches: list[MevoMatch] = []
        self.html = html
        self.envir = Environment(loader=PackageLoader("mevo_comparator", "templates"))

    def match_via_distance(self, place: Station) -> tuple[Element | None, float]:
        best_distance = MAX_DISTANCE
        best: Element | None = None

        for element in self.overpassResult.allElements():
            if "amenity" not in element.tags:
                continue
            if element.tags["amenity"] not in ["bicycle_rental", "bicycle_parking"]:
                continue
            if element.tags["amenity"] == "bicycle_parking" and (
                "disused:amenity" not in element.tags
                or element.tags["disused:amenity"] != "bicycle_rental"
            ):
                continue
            point = element.center(self.overpassResult)
            dist = haversine(place, point)
            if dist < best_distance:
                best_distance = dist
                best = element
        return best, best_distance

    def pair(self, places: list[Station]):
        data = []
        for place in places:
            matched_element, dist = self.match_via_distance(place)
            data.append(
                MevoMatch(
                    distance=dist,
                    place=place,
                    osm=matched_element,
                    osm_type="way" if type(matched_element) is Way else "node",
                )
            )
        self.matches = data

    def generate_html(self, output_path: Path, map_path: Path, city_name: str):
        timestamp = strftime("%a, %d %b @ %H:%M:%S", localtime())
        template = self.envir.get_template("mevo.html.j2")
        matches = []
        for match in self.matches:
            match.ratio = (
                SequenceMatcher(
                    None,
                    match.place.name,
                    match.osm.tags.get("name").replace("MEVO ", ""),
                ).ratio()
                if match.osm.tags.get("name") is not None
                else 0
            )
            matches.append(match)
        csv_path = output_path.with_suffix(".csv")
        kml_path = output_path.with_suffix(".kml")
        mismatches = list(
            filter(lambda m: m.distance > DISTANCE_THRESHOLD_MISMATCH, matches)
        )
        map_features = list(map(MapFeature.from_match(mevo_network_tags()), mismatches))
        with output_path.open("w", encoding="utf-8") as f:
            context = {
                "matches": matches,
                "timestamp": timestamp,
                "count_mismatches": len(map_features),
                "distance_threshold": DISTANCE_THRESHOLD_MISMATCH,
                "city_name": city_name,
                "map_link": str(map_path.name),
                "csv_link": str(csv_path.name),
                "kml_link": str(kml_path.name),
            }
            f.write(template.render(context))
        self.generate_map(map_path, map_features, city_name)
        self.generate_csv(csv_path, map_features)
        self.generate_kml(kml_path, map_features)

    def generate_map(
        self, map_path: Path, map_features: list[MapFeature], city_name: str
    ):
        map_features_dict = list(map(dataclasses.asdict, map_features))
        map_template = self.envir.get_template("map.html.j2")
        with map_path.open("w", encoding="utf-8") as f:
            context = {
                "features_json": json.dumps(map_features_dict),
                "city_name": city_name,
            }
            f.write(map_template.render(context))

    @staticmethod
    def generate_csv(csv_path: Path, map_features: list[MapFeature]):
        with csv_path.open("w") as f:
            for feature in map_features:
                f.write(feature.to_csv() + "\n")

    def generate_kml(self, kml_path: Path, map_features: list[MapFeature]):
        kml_template = self.envir.get_template("station.kml.j2")
        with kml_path.open("w", encoding="utf-8") as f:
            context = {"features": map_features}
            f.write(kml_template.render(context))

    def contains_data(self, path: Path):
        timek = strftime("%a, %d %b @ %H:%M:%S", localtime())
        if len(self.overpassResult.nodes) == 0 and len(self.overpassResult.ways) == 0:
            template = self.envir.get_template("empty.html.j2")
            fill_template = template.render({"last": timek})
            with path.open("w", encoding="utf-8") as f:
                f.write(fill_template)
            print(f"{path}: OSM Data not found!")
            return False
        return True


def _calculate_bbox(data: list[Station]) -> tuple[float, float, float, float]:
    if len(data) == 0:
        return 0, 0, 0, 0
    lat_lon_epsilon = 0.002
    return (
        min(place.lat for place in data) - lat_lon_epsilon,
        min(place.lon for place in data) - lat_lon_epsilon,
        max(place.lat for place in data) + lat_lon_epsilon,
        max(place.lon for place in data) + lat_lon_epsilon,
    )


def mevo_run(
    output_path: Path,
    mevo_parser: MevoParser,
    map_path: Path | None = None,
):
    mevo_data = mevo_parser.download_network()
    name = "województwo pomorskie"
    overpass_result = fetch_overpass_data(
        place_name=name, bbox=_calculate_bbox(mevo_data), admin_level=4
    )
    validator = MevoComparator(mevo_parser, overpass_result)
    if validator.contains_data(output_path):
        validator.pair(mevo_data)
        validator.generate_html(output_path, map_path, name)
