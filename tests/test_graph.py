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


def _reload(graph):
    return PrereqGraph.from_dict(graph.to_dict())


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

    def test_unknown_declared_co_requisite_does_not_block_course(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A", co_requisites={"GHOST"}))
        self.assertEqual(graph.get_co_requisites("A"), set())
        self.assertEqual([c.code for c in graph.eligible_courses()], ["A"])


class TestPrereqGraph(unittest.TestCase):
    def test_graph_cycle_detection(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="Course A"))
        graph.add_course(Course(code="B", name="Course B"))
        graph.add_prerequisite("B", "A")
        graph.add_prerequisite("A", "B")
        self.assertTrue(graph.detect_cycle())

    def test_topological_sort_simple(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="Course A"))
        graph.add_course(Course(code="B", name="Course B"))
        graph.add_prerequisite("B", "A")
        sorted_courses = graph.topological_sort()
        self.assertEqual([course.code for course in sorted_courses], ["A", "B"])

    def test_prerequisite_closure_and_depth(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="Course A"))
        graph.add_course(Course(code="B", name="Course B"))
        graph.add_course(Course(code="C", name="Course C"))
        graph.add_prerequisite("B", "A")
        graph.add_prerequisite("C", "B")
        closure = graph.get_prerequisite_closure("C")
        self.assertEqual(closure, {"A", "B"})
        self.assertEqual(graph.course_dependency_depth("C"), 2)

    def test_cycle_cannot_be_sorted(self):
        with self.assertRaises(ValueError):
            _graph("AB", [("A", "B"), ("B", "A")]).topological_sort()

    def test_eligible_courses_follow_co_requisite_chains(self):
        graph = _graph("ABCP", [("C", "P")], [("A", "B"), ("B", "C")])
        self.assertEqual([c.code for c in graph.eligible_courses()], ["P"])
        self.assertEqual([c.code for c in graph.eligible_courses({"P"})], ["A", "B", "C"])
        self.assertEqual([c.code for c in graph.eligible_courses({"B"})], ["A", "P"])

    def test_eligible_courses_respect_minimum_credits_and_offering(self):
        graph = _graph("A")
        graph.add_course(Course(code="M", name="M", min_completed_credits=3))
        graph.add_course(Course(code="E", name="E", semester_offered="even"))
        self.assertEqual([c.code for c in graph.eligible_courses(semester=1)], ["A"])
        self.assertEqual([c.code for c in graph.eligible_courses({"A"}, semester=2)], ["E", "M"])


class TestLargeGraphs(unittest.TestCase):
    def test_chain_of_5000_courses_in_any_insertion_order(self):
        size = 5000
        codes = [f"C{i:04d}" for i in range(size)]
        shuffled = random.Random(7).sample(codes, size)
        for order in (codes, codes[::-1], shuffled):
            graph = _graph(order, zip(codes[1:], codes))
            self.assertFalse(graph.detect_cycle())
            self.assertEqual([c.code for c in graph.topological_sort()], codes)
            self.assertEqual(graph.get_prerequisite_closure(codes[-1]), set(codes[:-1]))
            self.assertEqual(graph.course_dependency_depth(codes[-1]), size - 1)
            self.assertEqual([c.code for c in graph.eligible_courses()], codes[:1])
            graph.add_prerequisite(codes[0], codes[-1])
            self.assertTrue(graph.detect_cycle())

    def test_depth_of_a_ladder_is_not_exponential(self):
        levels = 200
        edges = [
            (f"L{level}{a}", f"L{level - 1}{b}")
            for level in range(1, levels) for a in "XY" for b in "XY"
        ]
        graph = _graph([f"L{level}{side}" for level in range(levels) for side in "XY"], edges)
        self.assertEqual(graph.course_dependency_depth(f"L{levels - 1}X"), levels - 1)


class TestPersistence(unittest.TestCase):
    def test_removed_co_requisite_stays_removed(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A", co_requisites={"B"}))
        graph.add_course(Course(code="B", name="B"))
        graph.remove_co_requisite("B", "A")
        loaded = _reload(graph)
        self.assertEqual(loaded.get_co_requisites("A"), set())
        self.assertEqual(loaded.courses["A"].co_requisites, set())

    def test_removed_course_leaves_no_references(self):
        graph = PrereqGraph()
        for code in "ABC":
            graph.add_course(Course(code=code, name=code, co_requisites={"B"} - {code}))
        graph.add_prerequisite("C", "A", assumed=True)
        graph.remove_course("B")
        graph.remove_course("A")
        data = graph.to_dict()
        self.assertEqual([c["code"] for c in data["courses"]], ["C"])
        self.assertEqual(data["courses"][0]["co_requisites"], [])
        self.assertEqual((data["prerequisites"], data["co_requisites"]), ([], []))
        self.assertEqual(graph.assumed_prerequisites, set())
        graph.add_course(Course(code="B", name="B"))
        self.assertEqual(_reload(graph).get_co_requisites("B"), set())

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

    def test_removing_a_prerequisite_updates_both_directions(self):
        graph = PrereqGraph.from_dict({
            "courses": [{"code": "A", "name": "A"}, {"code": "B", "name": "B"}],
            "prerequisites": [{"course": "B", "prereq": "A", "assumed": True}],
        })
        graph.remove_prerequisite("B", "A")
        self.assertEqual(graph.get_dependents("A"), set())
        self.assertEqual(graph.to_dict()["prerequisites"], [])
        self.assertEqual(graph.assumed_prerequisites, set())
