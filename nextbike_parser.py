from dataclasses import dataclass
from xml.etree import ElementTree

import httpx
from starsep_utils import GeoPoint

from configuration import cache_directory


@dataclass(frozen=True)
class NextbikePlace(GeoPoint):
    uid: str
    name: str
    num: str
    stands: str


@dataclass
class City:
    uid: str
    name: str
    places: list[NextbikePlace]


@dataclass
class Network:
    name: str
    country_code: str
    cities: list[City]


nextbike_file_path = cache_directory / "nextbike.xml"


class NextbikeParser:
    def __init__(self):
        url = "https://maps2.nextbike.net/maps/nextbike-official.xml"
        if not nextbike_file_path.exists():
            response = httpx.get(url)
            response.raise_for_status()
            nextbike_file_path.write_bytes(response.content)

        file = ElementTree.parse(nextbike_file_path)
        root = file.getroot()

        country_list = []

        single_bike_place_types = ["12", "20", "22", "24"]

        for network in root:
            cities_list = []

            network_name = network.attrib["name"]
            country_code = network.attrib["country"]

            for city in network:
                place_list = []

                city_id = city.attrib["uid"]
                city_name = city.attrib["name"]

                for place in city:
                    place_attrib = place.attrib
                    uid = place_attrib["uid"]
                    lat = float(place_attrib["lat"])
                    lon = float(place_attrib["lng"])
                    name = place_attrib["name"]
                    place_type = place_attrib["place_type"]
                    if name.startswith("BIKE") or place_type in single_bike_place_types:
                        continue
                    num = place_attrib["number"] if "number" in place_attrib else 0
                    stands = (
                        int(place_attrib["bike_racks"])
                        if "bike_racks" in place_attrib
                        else "None"
                    )
                    if "terminal_type" in place_attrib:
                        terminal_type = place_attrib["terminal_type"]
                        if (
                            terminal_type == "sign"
                            and isinstance(stands, int)
                            and city_name == "Warszawa"
                        ):
                            # TODO: move logic somewhere else?
                            stands = stands * 2
                    stands = str(stands)
                    place_list.append(
                        NextbikePlace(
                            uid=uid, lat=lat, lon=lon, name=name, num=num, stands=stands
                        )
                    )
                # if country_code == "PL" and len(place_list) > 0:
                #     print(network_name, country_code, city_id, city_name)
                cities_list.append(City(city_id, city_name, place_list))
            country_list.append(Network(network_name, country_code, cities_list))
        self.countries = country_list

    def __str__(self):
        for i in self.countries:
            return i.name

    def find_network(self, name):
        """Returns data for whole network"""
        db = []
        for i in self.countries:
            if i.name == name:
                for city in i.cities:
                    e = city.places
                    db += e
        return db

    def find_city(self, city_id: str):
        """Returns data for city only"""
        for i in self.countries:
            for city in i.cities:
                if city.uid == city_id:
                    e = city.places
                    return e

    def check_uids(self, new_uids):
        old_uids = []
        with open("uids.set") as f:
            for line in f.readlines():
                line = line.rstrip()
                old_uids.append(line)

        def diff(a, b):
            b = set(b)
            difr = [aa for aa in a if aa not in b]
            return difr

        removed = diff(old_uids, new_uids)
        new = diff(new_uids, old_uids)

        if len(removed) > 0:
            print(f"REMOVED UIDS FOUND! {str(removed)}")
        if len(new) > 0:
            print(f"NEW UIDS FOUND! {str(new)}")

    def get_uids(self, cons="n"):
        """Makes file with all uids from xml-file. If cons='y' it's print it to console too."""
        temp = []
        uids = []
        for c in self.countries:
            p = c.name
            temp.append("_______________")
            temp.append(p)
            for ci in c.cities:
                a = ci.uid
                b = str(ci.name)
                c = a + " " + b
                temp.append(c)
                uids.append(a)
        with open("nextbike_uids.txt", "w", encoding="utf-8") as f:
            f.write("Network\nuid<<>>city name\n")
            for i in temp:
                if cons == "y":
                    print(str(i))
                f.write(str(i) + "\n")

        self.check_uids(uids)

        with open("uids.set", "w") as f:
            for i in uids:
                f.write(f"{i}\n")

    @staticmethod
    def update():
        url = "https://maps2.nextbike.net/maps/nextbike-live.xml"
        response = httpx.get(url)
        response.raise_for_status()
        nextbike_file_path.write_bytes(response.content)
