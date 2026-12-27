import os
import unittest

from prereqflow.critical_path import critical_path
from prereqflow.graph import PrereqGraph
from prereqflow.models import Course
from prereqflow.visualization import (
    SLACK_COLORS,
    build_pyvis_network,
    critical_chain_mermaid,
    render_graph,
    slack_level,
    slack_text,
)


def _graph():
    graph = PrereqGraph()
    for code in "ABCD":
        graph.add_course(Course(code=code, name=f"Curso {code}", credits=3))
    graph.add_prerequisite("B", "A")
    graph.add_prerequisite("C", "B")
    graph.add_co_requisite("B", "D")
    return graph


class TestSlackLevels(unittest.TestCase):
    def test_levels_and_text(self):
        self.assertEqual(
            [slack_level(v) for v in (None, -1, 0, 1, 2, 5)],
            ["none", "critical", "critical", "tight", "loose", "loose"],
        )
        self.assertEqual([slack_text(v) for v in (None, 0, 3)], ["fuera del plan", "crítica", "holgura 3"])


class TestPyvisNetwork(unittest.TestCase):
    def test_slack_colours_nodes_and_repeats_level_in_label(self):
        net = build_pyvis_network(_graph(), slack={"A": 0, "B": 1, "C": 2})
        nodes = {node["id"]: node for node in net.nodes}
        self.assertEqual(nodes["A"]["color"]["background"], SLACK_COLORS["critical"])
        self.assertEqual(nodes["A"]["borderWidth"], 3)
        self.assertIn("crítica", nodes["A"]["label"])
        self.assertEqual(nodes["B"]["color"]["background"], SLACK_COLORS["tight"])
        self.assertEqual(nodes["D"]["color"]["background"], SLACK_COLORS["none"])

    def test_levels_enable_hierarchical_layout(self):
        net = build_pyvis_network(_graph(), levels={"A": 1, "B": 2})
        nodes = {node["id"]: node for node in net.nodes}
        self.assertEqual((nodes["A"]["level"], nodes["D"]["level"]), (1, 0))
        self.assertEqual(nodes["A"]["label"], "A")
        self.assertTrue(net.options["layout"]["hierarchical"]["enabled"])
        self.assertFalse(net.options["physics"]["enabled"])

    def test_without_slack_keeps_area_colours(self):
        net = build_pyvis_network(_graph())
        self.assertTrue(all(isinstance(node["color"], str) for node in net.nodes))
        self.assertTrue(net.options["physics"]["enabled"])

    def test_render_graph_is_self_contained_and_writes_nothing(self):
        before = set(os.listdir("."))
        page = render_graph(_graph(), slack={"A": 0}, dark=True)
        self.assertEqual(set(os.listdir(".")), before)
        self.assertNotIn('src="lib/', page)
        self.assertIn("vis.Network", page)
        self.assertIn("background:#0e1a22", page)


class TestCriticalChainMermaid(unittest.TestCase):
    def test_chain_edges_and_co_requisites(self):
        graph = _graph()
        report = critical_path(graph, total_semesters=3)
        text = critical_chain_mermaid(graph, report)
        self.assertTrue(text.startswith("flowchart LR"))
        self.assertIn('A["A Curso A<br/>S1"]', text)
        self.assertIn("A --> B", text)
        self.assertIn("B --> C", text)
        self.assertIn("B -.- D", text)
        self.assertIn("class A,B,D,C critical", text)

    def test_custom_semesters_in_labels(self):
        graph = _graph()
        report = critical_path(graph, total_semesters=3)
        self.assertIn('C["C Curso C<br/>S9"]', critical_chain_mermaid(graph, report, {"C": 9}))

    def test_no_chains_gives_empty_flowchart(self):
        graph = _graph()
        report = critical_path(graph, total_semesters=6)
        self.assertEqual(critical_chain_mermaid(graph, report), "flowchart LR")
