#!/usr/bin/env -S uv run python
import logging
import shutil
from pathlib import Path

from jinja2 import Environment, PackageLoader
from slugify import slugify
from starsep_utils import healthchecks
from tqdm import tqdm

from mevo_comparator import mevo_run
from mevo_parser import MevoParser
from nextbike_parser import NextbikeParser
from nextbike_valid import nextbike_run
from roovee_comparator import roovee_run
from roovee_parser import RooveeNetwork, RooveeParser

templates_directory = Path("templates")
libs_directory = Path("libs")
static_directory = Path("static")
output_directory = Path("output")


def nextbike_main():
    nextbike_parser = NextbikeParser()
    networks_poland = []
    for country in nextbike_parser.countries:
        if country.country_code == "PL":
            for city in country.cities:
                if len(city.places) > 0:
                    networks_poland.append((city.uid, city.name.removesuffix(" (RL)")))
    for network_id, city_name in tqdm(networks_poland, desc="Processing Nextbike"):
        slug = slugify(city_name)
        nextbike_run(
            update=False,
            network=str(network_id),
            city_name=city_name,
            output_path=output_directory / f"{slug}.html",
            map_path=output_directory / f"map-{slug}.html",
            nextbike_parser=nextbike_parser,
        )

    environment = Environment(loader=PackageLoader("nextbike_valid", "templates"))
    template = environment.get_template("index.html.j2")
    cities = sorted(
        [(cityName, slugify(cityName)) for (_, cityName) in networks_poland],
        key=lambda x: x[0],
    )
    with (output_directory / "index.html").open("w", encoding="utf-8") as f:
        f.write(template.render(dict(cities=cities)))


def mevo_main():
    mevo_parser = MevoParser()
    mevo_run(
        output_path=output_directory / "mevo.html",
        map_path=output_directory / "map-mevo.html",
        mevo_parser=mevo_parser,
    )

    _environment = Environment(loader=PackageLoader("main", "templates"))


# TODO: GeoJSON output
def roovee_main():
    roovee_networks = [
        RooveeNetwork(tenant="bikes", name="Szczecin"),
        RooveeNetwork(tenant="brom", name="Bolesławiec"),
        RooveeNetwork(tenant="chromek", name="Chodzież"),
        RooveeNetwork(tenant="czeladz", name="Czeladź"),
        RooveeNetwork(tenant="duszniki", name="Duszniki-Zdrój"),
        RooveeNetwork(tenant="gliwice", name="Gliwice"),
        RooveeNetwork(tenant="gniezno", name="Gniezno"),
        # RooveeNetwork(tenant="grom", name="Giżycko"),
        RooveeNetwork(tenant="kielce", name="Kielce"),
        RooveeNetwork(tenant="krotower", name="Krotoszyn"),
        RooveeNetwork(tenant="naklo", name="Nakło nad Notecią"),
        RooveeNetwork(tenant="ndm", name="Nowy Dwór Mazowiecki"),
        RooveeNetwork(tenant="olesnica", name="Oleśnica"),
        RooveeNetwork(tenant="ostro", name="Ostrołęka"),
        # RooveeNetwork(tenant="polkowice", name="Polkowice"),
        RooveeNetwork(tenant="rawicz", name="Rawicz"),
        RooveeNetwork(tenant="skarzysko", name="Skarżysko-Kamienna"),
        RooveeNetwork(tenant="srm", name="Ścinawa"),
        RooveeNetwork(tenant="suwalki", name="Suwałki"),
        RooveeNetwork(tenant="swmr", name="Stalowa Wola"),
        RooveeNetwork(tenant="suchylas", name="Suchy Las"),
        RooveeNetwork(tenant="srem", name="Śrem"),
        RooveeNetwork(tenant="wagrowiec", name="Wągrowiec"),
        RooveeNetwork(tenant="zabrze", name="Zabrze"),
        RooveeNetwork(tenant="zary", name="Żary"),
        RooveeNetwork(tenant="zmigrod", name="Żmigród"),
    ]
    roovee_parser = RooveeParser()
    for network in tqdm(roovee_networks, desc="Processing Roovee"):
        slug = slugify(network.name)
        roovee_run(
            network=network,
            output_path=output_directory / f"{slug}.html",
            map_path=output_directory / f"map-{slug}.html",
            roovee_parser=roovee_parser,
        )

    environment = Environment(loader=PackageLoader("main", "templates"))
    template = environment.get_template("index.html.j2")
    cities = sorted(
        [(network.name, slugify(network.name)) for network in roovee_networks],
        key=lambda x: x[0],
    )
    with (output_directory / "index.html").open("w", encoding="utf-8") as f:
        f.write(template.render(dict(cities=cities)))


if __name__ == "__main__":
    healthchecks("/start")  # TODO: multiple healthchecks?
    output_directory.mkdir(exist_ok=True)
    shutil.copy(templates_directory / "index.js", output_directory / "index.js")
    shutil.copy(libs_directory / "sorttable.js", output_directory / "sorttable.js")
    shutil.copy(static_directory / "josm.svg", output_directory / "josm.svg")
    try:
        nextbike_main()
    except Exception:
        logging.exception("Nextbike failed")
    try:
        mevo_main()
    except Exception:
        logging.exception("Mevo failed")
    try:
        roovee_main()
    except Exception:
        logging.exception("Roovee failed")
    healthchecks()
