"""Build a MuJoCo flight course from the First Footing map-pack geometry."""
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from course_maker.build_pack import CATALOG, build_map


def numbers(values):
    return " ".join(str(value) for value in values)


def build_flight_scene():
    """Return the exact MJCF and the course/gate mapping authored alongside it."""
    spec = next(spec for spec in json.loads(CATALOG.read_text()) if spec["id"] == "first_footing")
    course, metadata = build_map(spec)
    model = ET.Element("mujoco", model=course.id)
    ET.SubElement(model, "option", timestep="0.01")
    world = ET.SubElement(model, "worldbody")
    ET.SubElement(world, "light", pos="5 0 10")
    for platform in course.platforms:
        ET.SubElement(world, "geom", name=platform.id, type="box", pos=numbers(platform.center),
                      size=numbers(length / 2 for length in platform.size),
                      euler=numbers((platform.roll_degrees, platform.pitch_degrees, platform.yaw_degrees)),
                      rgba=numbers((*platform.color, 1)))
    ET.SubElement(model, "compiler", eulerseq="XYZ")
    graph = metadata["route_graph"]
    flight_gates = []
    for node, choice in zip(graph["nodes"][1:], ("right", "left", "right"), strict=True):
        lane = next(route for route in graph["routes"] if route["to"] == node["id"] and route["choice"] == choice)
        midpoint = ((lane["entry"][0] + lane["exit"][0]) / 2, lane["entry"][1], 1.65)
        for kind, center in (("lane", midpoint), ("exit", (*node["center"][:2], 1.45))):
            flight_gates.append(dict(site=f"gate_{len(flight_gates) + 1:02}", kind=kind, center_m=center,
                                     lane_id=lane["id"], downstream_node=node["id"]))
    for index, gate in enumerate(flight_gates, 1):
        east, north, height = gate["center_m"]
        ET.SubElement(world, "site", name=gate["site"], pos=numbers(gate["center_m"]),
                      size=".02", rgba="0 0 0 0")
        for side in (-1, 1):
            ET.SubElement(world, "geom", type="box", size=".05 .05 .8",
                          pos=numbers((east, north + side * .85, height)), rgba=".98 .5 .03 1")
        ET.SubElement(world, "geom", type="box", size=".05 .90 .05",
                      pos=numbers((east, north, height + .8)), rgba=".98 .5 .03 1")
        ET.SubElement(world, "site", name=f"wp_{index:02}", pos=numbers((east + .5, north, height)),
                      size=".04", rgba="0 0 0 0")
    maps = Path(__file__).with_name("maps")
    world.append(ET.parse(maps / "airframe.xml").getroot().find("body"))
    model.extend(ET.parse(maps / "propulsion.xml").getroot())
    # The flight scene includes platform boxes. The ground course's balls, wind
    # zones and per-platform contact material overrides are not installed here.
    for lane in graph["routes"]:
        del lane["balls"], lane["wind_zones"]
    platforms = metadata["geometry"]["platforms"]
    for platform in platforms:
        del platform["friction"]
    flight_course = dict(course_id=course.id, title=metadata["title"], route_graph=graph,
                         geometry={"platforms": platforms}, flight_gates=flight_gates,
                         friction_profile=None, surface_friction=None)
    return ET.tostring(model, encoding="unicode"), flight_course


def scene():
    return build_flight_scene()[0]
