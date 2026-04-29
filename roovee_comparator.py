import dataclasses
import json
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from time import localtime, strftime

from jinja2 import Environment, PackageLoader
from starsep_utils import Element, GeoPoint, OverpassResult, Way, haversine

from common import MapFeatureTags
from overpass_parser import fetch_overpass_data
from roovee_parser import Place, RooveeNetwork, RooveeParser

DISTANCE_THRESHOLD_MISMATCH = 100
MAX_DISTANCE = 1000000


@dataclass
class RooveeMatch:
    distance: float
    place: Place
    osm: Element
    osm_type: str
    ratio: float = 0.0


@dataclass
class RooveeMapFeatureTags(MapFeatureTags):
    pass


@dataclass(frozen=True)
class MapFeature(GeoPoint):
    tags: RooveeMapFeatureTags

    @staticmethod
    def from_match(extra_tags: dict[str, str]):
        def foo(match: RooveeMatch) -> MapFeature:
            return MapFeature(
                lat=match.place.lat,
                lon=match.place.lon,
                tags=RooveeMapFeatureTags(
                    name=match.place.name,
                    extra_tags=extra_tags,
                ),
            )

        return foo

    def to_csv(self) -> str:
        return f"{self.lat},{self.lon},addNode " + self.tags.to_csv()


class RooveeComparator:
    def __init__(self, data, overpass_result: OverpassResult, html=None):
        self.data = data
        self.overpassResult = overpass_result
        self.matches: list[RooveeMatch] = []
        self.html = html
        self.envir = Environment(loader=PackageLoader("roovee_comparator", "templates"))

    def match_via_distance(self, place: Place) -> tuple[Element | None, float]:
        best_distance = MAX_DISTANCE
        best: Element | None = None

        for element in self.overpassResult.allElements():
            if (
                "amenity" not in element.tags
                or element.tags["amenity"] != "bicycle_rental"
            ):
                continue
            point = element.center(self.overpassResult)
            dist = haversine(place, point)
            if dist < best_distance:
                best_distance = dist
                best = element
        return best, best_distance

    def pair(self, places: list[Place]):
        data = []
        for place in places:
            matched_element, dist = self.match_via_distance(place)
            data.append(
                RooveeMatch(
                    distance=dist,
                    place=place,
                    osm=matched_element,
                    osm_type="way" if type(matched_element) is Way else "node",
                )
            )
        self.matches = data

    def generate_html(self, output_path: Path, map_path: Path, city_name: str):
        timestamp = strftime("%a, %d %b @ %H:%M:%S", localtime())
        template = self.envir.get_template("roovee.html.j2")
        matches = []
        for match in self.matches:
            match.ratio = (
                SequenceMatcher(
                    None, match.place.name, match.osm.tags.get("name")
                ).ratio()
                if match.osm.tags.get("name") is not None
                else 0
            )
            matches.append(match)
        csv_path = output_path.with_suffix(".csv")
        kml_path = output_path.with_suffix(".kml")
        network_tags = dict(
            amenity="bicycle_rental",
            operator="Roovee",
        )
        network_tags["operator:wikidata"] = "Q60860205"
        mismatches = list(
            filter(lambda m: m.distance > DISTANCE_THRESHOLD_MISMATCH, matches)
        )
        map_features = list(map(MapFeature.from_match(network_tags), mismatches))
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


def _calculate_bbox(data: list[Place]) -> tuple[float, float, float, float]:
    if len(data) == 0:
        return 0, 0, 0, 0
    lat_lon_epsilon = 0.002
    return (
        min(place.lat for place in data) - lat_lon_epsilon,
        min(place.lon for place in data) - lat_lon_epsilon,
        max(place.lat for place in data) + lat_lon_epsilon,
        max(place.lon for place in data) + lat_lon_epsilon,
    )


def roovee_run(
    network: RooveeNetwork,
    output_path: Path,
    roovee_parser: RooveeParser,
    map_path: Path | None = None,
):
    roovee_data = roovee_parser.download_network(network)
    overpass_result = fetch_overpass_data(
        place_name=network.name, bbox=_calculate_bbox(roovee_data), admin_level=8
    )
    validator = RooveeComparator(roovee_parser, overpass_result)
    if validator.contains_data(output_path):
        validator.pair(roovee_data)
        validator.generate_html(output_path, map_path, network.name)
