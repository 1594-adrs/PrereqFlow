import unittest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course, ElectiveRule
from prereqflow.utils import required_only


class TestRequiredOnly(unittest.TestCase):
    def test_drops_electives_and_their_edges_without_touching_original(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A"))
        graph.add_course(Course(code="B", name="B"))
        graph.add_course(Course(code="E", name="E", required=False, elective_group="G"))
        graph.add_prerequisite("B", "A")
        graph.add_prerequisite("E", "B")
        graph.add_co_requisite("A", "E")
        graph.elective_groups["G"] = ElectiveRule(required=1)
        copy = required_only(graph)
        self.assertEqual(copy.elective_groups, {})
        self.assertIn("G", graph.elective_groups)
        self.assertEqual(set(copy.courses), {"A", "B"})
        self.assertEqual(copy.get_dependents("B"), set())
        self.assertEqual(copy.get_co_requisites("A"), set())
        self.assertEqual(copy.get_prerequisites("B"), {"A"})
        self.assertIn("E", graph.courses)
        self.assertEqual(graph.get_co_requisites("A"), {"E"})
