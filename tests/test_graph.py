import random
import unittest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course, ElectiveRule


def _graph(codes, prerequisites=(), co_requisites=()):
    graph = PrereqGraph()
    for code in codes:
        graph.add_course(Course(code=code, name=code))
    for course, prereq in prerequisites:
        graph.add_prerequisite(course, prereq)
    for course, co_req in co_requisites:
        graph.add_co_requisite(course, co_req)
    return graph


class TestDeclaredCoRequisites(unittest.TestCase):
    def test_declared_co_requisite_is_symmetric_in_any_order(self):
        for first, second in (("A", "B"), ("B", "A")):
            graph = PrereqGraph()
            courses = {
                "A": Course(code="A", name="A", co_requisites={"B"}),
                "B": Course(code="B", name="B"),
            }
            graph.add_course(courses[first])
            graph.add_course(courses[second])
            self.assertEqual(graph.get_co_requisites("A"), {"B"})
            self.assertEqual(graph.get_co_requisites("B"), {"A"})

    def test_unknown_declared_co_requisite_is_not_linked(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A", co_requisites={"GHOST"}))
        self.assertEqual(graph.get_co_requisites("A"), set())


class TestPrereqGraph(unittest.TestCase):
    def test_prerequisite_closure_and_dependents(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="Course A"))
        graph.add_course(Course(code="B", name="Course B"))
        graph.add_course(Course(code="C", name="Course C"))
        graph.add_prerequisite("B", "A")
        graph.add_prerequisite("C", "B")
        closure = graph.get_prerequisite_closure("C")
        self.assertEqual(closure, {"A", "B"})
        self.assertEqual(graph.get_dependents("A"), {"B"})


class TestLargeGraphs(unittest.TestCase):
    def test_chain_of_5000_courses_in_any_insertion_order(self):
        size = 5000
        codes = [f"C{i:04d}" for i in range(size)]
        shuffled = random.Random(7).sample(codes, size)
        for order in (codes, codes[::-1], shuffled):
            graph = _graph(order, zip(codes[1:], codes))
            self.assertEqual(graph.get_prerequisite_closure(codes[-1]), set(codes[:-1]))


class TestPersistence(unittest.TestCase):
    def test_unknown_co_requisite_is_not_written(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A", co_requisites={"GHOST"}))
        data = graph.to_dict()
        self.assertEqual(data["courses"][0]["co_requisites"], [])
        self.assertEqual(data["co_requisites"], [])

    def test_program_data_survives_and_output_is_stable(self):
        prereqs = [f"P{i}" for i in range(12)]
        graph = _graph(["Z", *prereqs], [("Z", p) for p in reversed(prereqs)], [("P3", "P1"), ("P1", "P2")])
        graph.add_prerequisite("P5", "P4", assumed=True)
        graph.program, graph.credit_cap = "Biología", 21
        graph.elective_groups = {"G": ElectiveRule(required=2, assumed=True), "H": ElectiveRule(required=1)}
        data = graph.to_dict()
        loaded = PrereqGraph.from_dict(data)
        self.assertEqual(loaded.to_dict(), data)
        self.assertEqual(loaded.program, "Biología")
        self.assertEqual(loaded.credit_cap, 21)
        self.assertEqual(loaded.elective_groups, graph.elective_groups)
        self.assertEqual(loaded.assumed_prerequisites, {("P5", "P4")})
        self.assertEqual([e["prereq"] for e in data["prerequisites"] if e["course"] == "Z"], sorted(prereqs))
        self.assertEqual(
            data["co_requisites"], [{"course": "P1", "co_req": "P2"}, {"course": "P1", "co_req": "P3"}]
        )

    def test_program_falls_back_to_source(self):
        self.assertEqual(PrereqGraph.from_dict({"source": {"program": "Derecho"}}).program, "Derecho")
        self.assertEqual(PrereqGraph.from_dict({}).program, "")

    def test_source_survives_and_is_omitted_when_empty(self):
        source = {"plan_page": "https://example.edu"}
        self.assertEqual(PrereqGraph.from_dict({"source": source}).to_dict()["source"], source)
        self.assertNotIn("source", PrereqGraph().to_dict())
