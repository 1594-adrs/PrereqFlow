import unittest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course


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
