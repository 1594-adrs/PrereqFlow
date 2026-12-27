import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.models import Course, ElectiveRule
from prereqflow.route_graph import (
    ASSUMED,
    CO_REQUISITE,
    PALETTES,
    PREREQUISITE,
    REPEATED,
    route_graph_html,
)
from prereqflow.routes import KeyCourse, Route, SemesterPlan, compute_routes

ROOT = Path(__file__).resolve().parent.parent
UTP_JSON = ROOT / "data" / "utp_sistemas.json"


def make_route(*semesters, keys=()):
    plans = tuple(
        SemesterPlan(
            number=number, courses=tuple(codes), credits=0, weekly_hours=0.0,
            expected_repeated_credits=0.0, clean_probability=1.0,
            key_courses=tuple(key for key in keys if key.code in codes),
        )
        for number, codes in enumerate(semesters, start=1)
    )
    return Route(
        id="fast", semesters=plans, minimum_semesters=1, proven_minimum=True, graduation={1: 1.0},
        median_semesters=1, likely_semesters=1, on_plan_probability=1.0, peak_weekly_hours=0.0, credit_cap=18,
    )


def make_graph(names, prerequisites=(), co_requisites=()):
    graph = PrereqGraph()
    for code, name in names.items():
        graph.add_course(Course(code=code, name=name))
    for course, prereq, *assumed in prerequisites:
        graph.add_prerequisite(course, prereq, *assumed)
    for pair in co_requisites:
        graph.add_co_requisite(*pair)
    return graph


class Page(HTMLParser):
    """Lee el documento como el navegador: etiquetas, atributos, tarjetas y datos."""

    def __init__(self, html):
        super().__init__()
        self.tags, self.attributes, self.semesters, self.scripts, self.stack = [], [], [], [], []
        self.feed(html)
        self.close()
        self.data = json.loads(self.scripts[0])
        self.cards = [card for semester in self.semesters for card in semester]

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attributes += attrs
        self.stack.append(tag)
        if tag == "section":
            self.semesters.append([])
        elif tag == "button":
            self.semesters[-1].append({"i": "", "small": "", "b": ""})
        elif tag == "script":
            self.scripts.append("")

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop() != tag:
            pass

    def handle_data(self, text):
        if self.stack and self.stack[-1] == "script":
            self.scripts[-1] += text
        elif self.stack and self.stack[-1] in ("i", "small", "b") and "button" in self.stack:
            self.semesters[-1][-1][self.stack[-1]] += text

    def edges(self):
        return {(self.cards[a]["b"], self.cards[b]["b"], kind) for a, b, kind in self.data["edges"]}


def test_every_course_appears_in_its_semester_with_code_and_name():
    graph = load_graph_from_json(str(UTP_JSON))
    route = compute_routes(graph)[1]
    page = Page(route_graph_html(graph, route))
    assert len(page.semesters) == len(route.semesters)
    for cards, semester in zip(page.semesters, route.semesters):
        expected = sorted(graph.courses[c].name if c in graph.courses else "" for c in semester.courses)
        assert sorted(card["b"] if card["small"] != "Electiva" else "" for card in cards) == expected
        assert {c["small"] for c in cards} - {"Electiva"} == {c for c in semester.courses if c in graph.courses}
        assert {c["small"] for c in cards if c["i"] == "Clave"} == {key.code for key in semester.key_courses}


def test_relations_are_told_apart():
    graph = make_graph(
        {"A": "Uno", "B": "Dos", "C": "Tres", "L": "Lab"},
        [("B", "A"), ("C", "B", True)], [("B", "L")],
    )
    page = Page(route_graph_html(graph, make_route(["A"], ["L", "B"], ["C"])))
    assert page.edges() == {("Uno", "Dos", PREREQUISITE), ("Dos", "Tres", ASSUMED), ("Dos", "Lab", CO_REQUISITE)}


def test_legend_only_explains_what_is_drawn():
    graph = make_graph({"A": "Uno", "B": "Dos"}, [("B", "A")])
    plain = route_graph_html(graph, make_route(["A"], ["B"]))
    assert "Prerrequisito:" in plain
    assert "Requisito supuesto:" not in plain and "Correquisito:" not in plain and ">Clave<" not in plain
    graph.add_prerequisite("B", "A", assumed=True)
    assert "Requisito supuesto:" in route_graph_html(graph, make_route(["A"], ["B"]))


def test_repeated_course_links_its_last_attempt():
    graph = make_graph({"A": "Uno", "B": "Dos", "C": "Tres"}, [("B", "A"), ("C", "B")])
    page = Page(route_graph_html(graph, make_route(["A"], ["B"], ["B"], ["C"])))
    assert sorted(page.data["edges"]) == [[0, 1, PREREQUISITE], [1, 2, REPEATED], [2, 3, PREREQUISITE]]
    assert [card["i"] for card in page.cards] == ["", "", "La repites", ""]


def test_elective_slots_show_their_name_and_not_their_id():
    graph = make_graph({"A": "Uno"})
    graph.elective_groups = {"Libre": ElectiveRule(2)}
    html = route_graph_html(graph, make_route(["A", "Libre#1"], ["Libre#2"]))
    slots = [card["b"] for card in Page(html).cards if card["small"] == "Electiva"]
    assert slots == ["Libre, cupo 1", "Libre, cupo 2"]
    assert "Libre#" not in html


def test_completed_courses_are_named_but_not_drawn():
    before = [f"A{i}" for i in range(9)]
    graph = make_graph({"B": "Dos", **{code: f"Uno {code}" for code in before}}, [("B", code) for code in before])
    page = Page(route_graph_html(graph, make_route(["B"]), completed=[f" {code.lower()} " for code in before]))
    assert [card["b"] for card in page.cards] == ["Dos"]
    assert page.data["approved"] == {"0": [f"Uno {code}" for code in before]}
    assert page.data["edges"] == []


def test_selected_course_and_unknown_selection():
    graph = make_graph({"A": "Uno", "B": "Dos"}, [("B", "A")])
    route = make_route(["A"], ["B"], ["B"])
    assert Page(route_graph_html(graph, route, selected="B")).data["selected"] == 1
    assert Page(route_graph_html(graph, route, selected="X")).data["selected"] == -1
    assert Page(route_graph_html(graph, route)).data["selected"] == -1


def test_empty_route_and_empty_semester():
    graph = make_graph({"A": "Uno"})
    assert Page(route_graph_html(graph, make_route())).cards == []
    assert "Sin materias" in route_graph_html(graph, make_route([], ["A"]))


@pytest.mark.parametrize("evil", [
    "</script><script>alert(1)</script>",
    "<!--<script>",
    '<img src=x onerror="alert(1)"> href',
    "\"><svg onload=alert(1)>",
    "' onfocus='alert(1)",
    "&lt;b&gt; & {_SCRIPT}",
])
def test_text_from_a_file_stays_text(evil):
    last = f"C{evil}".upper()
    names = {f"A{evil}": evil, "B": f"Dos {evil}", last: f"Tres {evil}"}
    graph = make_graph(names, [("B", f"A{evil}"), (last, "B")])
    graph.elective_groups = {evil: ElectiveRule(1)}
    key = KeyCourse(code="B", reasons=(f"Destaca {evil}",), opens_courses=1, opens_credits=3, delay=0.0, failure=0.1)
    route = make_route(["B"], [last, f"{evil}#1"], keys=[key])
    page = Page(route_graph_html(graph, route, completed=[f"A{evil}"], selected=evil))
    assert sorted(card["b"] for card in page.cards) == sorted([names["B"], names[last], evil])
    assert {card["small"] for card in page.cards} == {"B", last, "Electiva"}
    assert page.data["approved"] == {"0": [evil]}
    assert page.data["reasons"] == {"0": [f"Destaca {evil}"]}
    assert page.tags.count("script") == 2
    assert "img" not in page.tags
    assert not [name for name, _ in page.attributes if name.startswith("on")]


def test_document_needs_no_network():
    graph = load_graph_from_json(str(UTP_JSON))
    html = route_graph_html(graph, compute_routes(graph)[0])
    assert "default-src 'none'" in html
    assert set(re.findall(r"https?://[^\"' ]+", html)) == {"http://www.w3.org/2000/svg"}
    assert not re.search(r"@import|url\(|src=", html)
    assert len(html.encode()) < 25_000


def crossings(page):
    """Cruces entre prerrequisitos trazados como rectas entre semestres."""
    place = []
    for number, cards in enumerate(page.semesters):
        place += [(number, (i + 0.5) / len(cards)) for i in range(len(cards))]
    lines = [(place[a], place[b]) for a, b, kind in page.data["edges"] if kind in (PREREQUISITE, ASSUMED)]

    def height(line, x):
        (x0, y0), (x1, y1) = line
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)

    total = 0
    for i, one in enumerate(lines):
        for other in lines[i + 1:]:
            start, end = max(one[0][0], other[0][0]), min(one[1][0], other[1][0])
            if start < end:
                total += (height(one, start) - height(other, start)) * (height(one, end) - height(other, end)) < 0
    return total


def test_order_reduces_crossings_and_keeps_co_requisites_together(monkeypatch):
    graph = load_graph_from_json(str(UTP_JSON))
    for route in compute_routes(graph):
        page = Page(route_graph_html(graph, route))
        with monkeypatch.context() as patch:
            patch.setattr("prereqflow.route_graph.SWEEPS", 0)
            unsorted = Page(route_graph_html(graph, route))
        assert crossings(page) <= 0.65 * crossings(unsorted)
    lab = make_graph(dict.fromkeys("ABCDXY", "x"), [("X", "A"), ("Y", "D"), ("B", "A"), ("C", "D")], [("X", "Y")])
    cards = [card["small"] for card in Page(route_graph_html(lab, make_route("ABCD", "XBCY"))).semesters[1]]
    assert abs(cards.index("X") - cards.index("Y")) == 1


def test_same_document_with_any_hash_seed():
    code = (
        "import hashlib;from prereqflow.io import load_graph_from_json as l;from prereqflow.routes import compute_routes as c;"
        "from prereqflow.route_graph import route_graph_html as h;g=l('data/utp_sistemas.json');"
        "print(hashlib.sha256(''.join(h(g,r,completed=['CB1B3','IS105']) for r in c(g,runs=101)).encode()).hexdigest())"
    )
    seen = {
        subprocess.run(
            [sys.executable, "-B", "-c", code], cwd=ROOT, env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True, text=True, check=True,
        ).stdout
        for seed in ("0", "1", "2")
    }
    assert len(seen) == 1


def contrast(one, other):
    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("dark", [False, True])
def test_palette_meets_aa(dark):
    p = PALETTES[dark]
    text = [("text", "bg"), ("text", "card"), ("muted", "card"), ("muted", "bg"), ("text", "chain"), ("on-strong", "strong")]
    graphics = [("line", "bg"), ("strong", "bg"), ("text", "card")]
    assert min(contrast(p[a], p[b]) for a, b in text) >= 4.5
    assert min(contrast(p[a], p[b]) for a, b in graphics) >= 3
    assert f"--bg:{p['bg']};" in route_graph_html(make_graph({"A": "Uno"}), make_route(["A"]), dark=dark)
