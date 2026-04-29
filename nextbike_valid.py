import json
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from time import localtime, strftime

from jinja2 import Environment, PackageLoader
from starsep_utils import Element, GeoPoint, OverpassResult, Way, haversine

from common import MapFeatureTags
from geodesk_source import geodesk_bicycle_rentals
from nextbike_parser import NextbikeParser, NextbikePlace
from overpass_parser import fetch_overpass_data

__VERSION__ = "3.0.0"

DISTANCE_THRESHOLD_MISMATCH = 100
MAX_DISTANCE = 1000000


@dataclass
class NextbikeMatch:
    distance: float
    nextbike: NextbikePlace
    osm: Element
    osm_type: str
    matched_by: str
    ratio: float = 0.0


@dataclass
class NextbikeMapFeatureTags(MapFeatureTags):
    ref: str
    capacity: str

    def _to_tags_dict(self) -> dict[str, str]:
        result = super()._to_tags_dict()
        result["ref"] = self.ref
        result["capacity"] = self.capacity
        return result


@dataclass(frozen=True)
class MapFeature(GeoPoint):
    tags: NextbikeMapFeatureTags

    @staticmethod
    def from_match(extra_tags: dict[str, str]):
        def foo(match: NextbikeMatch) -> MapFeature:
            return MapFeature(
                lat=match.nextbike.lat,
                lon=match.nextbike.lon,
                tags=NextbikeMapFeatureTags(
                    name=match.nextbike.name,
                    ref=match.nextbike.num,
                    capacity=match.nextbike.stands,
                    extra_tags=extra_tags,
                ),
            )

        return foo

    def to_csv(self) -> str:
        return f"{self.lat},{self.lon},addNode " + self.tags.to_csv()

    def to_json(self) -> dict:
        return {
            "lat": self.lat,
            "lon": self.lon,
            "tags": self.tags._to_tags_dict(),
        }


class NextbikeValidator:
    def __init__(self, nextbike_data, overpass_result: OverpassResult, html=None):
        self.nextbikeData = nextbike_data
        self.overpassResult = overpass_result
        self.matches: list[NextbikeMatch] = []
        self.html = html
        self.envir = Environment(loader=PackageLoader("nextbike_valid", "templates"))
        self.refMatches = dict()

    def match_via_ref(self, place: NextbikePlace) -> tuple[Element | None, float]:
        nextbike_ref = place.num
        if nextbike_ref not in self.refMatches:
            self.refMatches[nextbike_ref] = list()
        result = None
        best_distance = MAX_DISTANCE
        for element in self.overpassResult.allElements():
            if "ref" in element.tags and element.tags["ref"] == nextbike_ref:
                self.refMatches[nextbike_ref].append(
                    [element, "way" if type(element) is Way else "node"]
                )
                point = element.center(self.overpassResult)
                dist = haversine(place, point)
                if dist < best_distance:
                    best_distance = dist
                    result = element
        return result, best_distance

    def match_via_distance(self, place: NextbikePlace) -> tuple[Element | None, float]:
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

    def pair(self, next_places: list[NextbikePlace]):
        data = []
        for next_place in next_places:
            matched_element, dist = self.match_via_ref(next_place)
            matched_by = "id"
            if matched_element is None:
                matched_element, dist = self.match_via_distance(next_place)
                matched_by = "di"
            data.append(
                NextbikeMatch(
                    distance=dist,
                    nextbike=next_place,
                    osm=matched_element,
                    osm_type="way" if type(matched_element) is Way else "node",
                    matched_by=matched_by,
                )
            )
        self.matches = data

    def generate_html(self, output_path: Path, map_path: Path, city_name: str):
        timestamp = strftime("%a, %d %b @ %H:%M:%S", localtime())
        template = self.envir.get_template("nextbike.html.j2")
        matches = []
        for match in self.matches:
            match.ratio = (
                SequenceMatcher(
                    None, match.nextbike.name, match.osm.tags.get("name")
                ).ratio()
                if match.osm.tags.get("name") is not None
                else 0
            )
            matches.append(match)
        csv_path = output_path.with_suffix(".csv")
        kml_path = output_path.with_suffix(".kml")
        network_tag = dict(
            amenity="bicycle_rental",
            operator="Nextbike Polska",
        )
        if "warszawa" in output_path.name:  # TODO: move logic
            network_tag["bicycle_rental"] = "dropoff_point"
            network_tag["brand"] = "Veturilo"
            network_tag["brand:wikidata"] = "Q3847868"
            network_tag["network"] = "Veturilo"
            network_tag["network:wikidata"] = "Q3847868"
        mismatches = list(
            filter(lambda m: m.distance > DISTANCE_THRESHOLD_MISMATCH, matches)
        )
        map_features = list(map(MapFeature.from_match(network_tag), mismatches))
        with output_path.open("w", encoding="utf-8") as f:
            context = {
                "matches": matches,
                "timestamp": timestamp,
                "count_mismatches": len(map_features),
                "app_version": __VERSION__,
                "distance_threshold": DISTANCE_THRESHOLD_MISMATCH,
                "city_name": city_name,
                "map_link": str(map_path.name),
                "csv_link": str(csv_path.name),
                "kml_link": str(kml_path.name),
                "ref_duplicates": {
                    ref: duplicates
                    for ref, duplicates in self.refMatches.items()
                    if len(duplicates) > 1
                },
            }
            f.write(template.render(context))
        self.generate_map(map_path, map_features, city_name)
        self.generate_csv(csv_path, map_features)
        self.generate_kml(kml_path, map_features)

    def generate_map(
        self, map_path: Path, map_features: list[MapFeature], city_name: str
    ):
        map_features_dict = list(map(lambda q: q.to_json(), map_features))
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


def _calculate_bbox(data: list[NextbikePlace]) -> tuple[float, float, float, float]:
    lat_lon_epsilon = 0.002
    return (
        min(place.lat for place in data) - lat_lon_epsilon,
        min(place.lon for place in data) - lat_lon_epsilon,
        max(place.lat for place in data) + lat_lon_epsilon,
        max(place.lon for place in data) + lat_lon_epsilon,
    )


def nextbike_run(
    update: bool,
    network: str,
    city_name: str,
    output_path: Path,
    nextbike_parser: NextbikeParser,
    map_path: Path | None = None,
):
    if update:
        NextbikeParser.update()
        nextbike_parser.get_uids()
    if network.isnumeric():
        nextbike_data = nextbike_parser.find_city(network)
    else:
        nextbike_data = nextbike_parser.find_network(network)
    geodesk_bicycle_rentals(
        place_name=city_name, bbox=_calculate_bbox(nextbike_data), admin_level=8
    )  # TODO: use geodesk result
    overpass_result = fetch_overpass_data(
        place_name=city_name, bbox=_calculate_bbox(nextbike_data), admin_level=8
    )
    validator = NextbikeValidator(nextbike_parser, overpass_result)
    if validator.contains_data(output_path):
        validator.pair(nextbike_data)
        validator.generate_html(output_path, map_path, city_name)
