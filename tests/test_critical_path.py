import unittest

from prereqflow.critical_path import (
    FailureImpact,
    critical_path,
    earliest_semesters,
    plan_slack,
    shifted_loads,
    simulate_failure,
)
from prereqflow.graph import PrereqGraph
from prereqflow.models import Course


def _graph(courses, prereqs=()):
    graph = PrereqGraph()
    for course in courses:
        graph.add_course(course)
    for course, prereq in prereqs:
        graph.add_prerequisite(course, prereq)
    return graph


def _c(code, **kwargs):
    return Course(code=code, name=code, **kwargs)


class TestCriticalPath(unittest.TestCase):
    def test_chain_slack_and_critical_chain(self):
        graph = _graph([_c("A"), _c("B"), _c("C"), _c("D")], [("B", "A"), ("C", "B")])
        report = critical_path(graph, total_semesters=3)
        self.assertEqual(report.earliest, {"A": 1, "B": 2, "C": 3, "D": 1})
        self.assertEqual(report.latest, {"A": 1, "B": 2, "C": 3, "D": 3})
        self.assertEqual(report.slack, {"A": 0, "B": 0, "C": 0, "D": 2})
        self.assertEqual(report.chains, [["A", "B", "C"]])

    def test_extra_semester_gives_slack_everywhere(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        report = critical_path(graph, total_semesters=4)
        self.assertEqual(report.slack, {"A": 1, "B": 1, "C": 1})
        self.assertEqual(report.chains, [])

    def test_too_few_semesters_gives_negative_slack(self):
        graph = _graph([_c("A"), _c("B")], [("B", "A")])
        self.assertEqual(critical_path(graph, total_semesters=1).slack, {"A": -1, "B": -1})

    def test_diamond_has_two_critical_chains(self):
        graph = _graph(
            [_c("A"), _c("B"), _c("C"), _c("D"), _c("E")],
            [("B", "A"), ("C", "A"), ("D", "B"), ("D", "C"), ("E", "A")],
        )
        report = critical_path(graph, total_semesters=3)
        self.assertEqual(report.slack["E"], 1)
        self.assertEqual(report.chains, [["A", "B", "D"], ["A", "C", "D"]])

    def test_total_defaults_to_last_planned_semester(self):
        graph = _graph([_c("A", semester=1), _c("B", semester=4)], [("B", "A")])
        report = critical_path(graph)
        self.assertEqual(report.total_semesters, 4)
        self.assertEqual(report.slack, {"A": 2, "B": 2})

    def test_offering_parity_shifts_earliest_and_latest(self):
        graph = _graph(
            [_c("A", semester_offered="even"), _c("B"), _c("C", semester_offered="odd")],
            [("B", "A"), ("C", "B")],
        )
        report = critical_path(graph, total_semesters=6)
        self.assertEqual(report.earliest, {"A": 2, "B": 3, "C": 5})
        self.assertEqual(report.latest, {"A": 2, "B": 4, "C": 5})
        self.assertEqual(report.chains, [["A"], ["C"]])

    def test_co_requisite_pulls_partner_to_same_semester(self):
        graph = _graph([_c("A"), _c("B", co_requisites={"L"}), _c("L")], [("B", "A")])
        report = critical_path(graph, total_semesters=2)
        self.assertEqual(report.earliest, {"A": 1, "B": 2, "L": 2})
        self.assertEqual(report.slack, {"A": 0, "B": 0, "L": 0})

    def test_completed_courses_are_excluded(self):
        graph = _graph([_c("A"), _c("B")], [("B", "A")])
        self.assertEqual(earliest_semesters(graph, completed=["a"]), {"B": 1})

    def test_co_requisites_never_offered_together_raise(self):
        graph = _graph([_c("A", semester_offered="odd", co_requisites={"B"}), _c("B", semester_offered="even")])
        with self.assertRaises(ValueError):
            earliest_semesters(graph)


class TestSimulateFailure(unittest.TestCase):
    def test_failing_odd_only_course_costs_two_semesters(self):
        graph = _graph([_c("A", semester_offered="odd"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        impact = simulate_failure(graph, "A", 1, plan={"A": 1, "B": 2, "C": 3})
        self.assertEqual((impact.original_graduation, impact.graduation), (3, 5))
        self.assertEqual(impact.delayed, {"A": (1, 3), "B": (2, 4), "C": (3, 5)})

    def test_failing_course_offered_every_semester_costs_one(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        impact = simulate_failure(graph, "A", 1, plan={"A": 1, "B": 2, "C": 3})
        self.assertEqual(impact.graduation, 4)

    def test_slack_absorbs_the_failure(self):
        graph = _graph([_c("A", semester=1), _c("B", semester=3), _c("D", semester=3)], [("B", "A")])
        impact = simulate_failure(graph, "A", 1)
        self.assertEqual((impact.original_graduation, impact.graduation), (3, 3))
        self.assertEqual(impact.delayed, {"A": (1, 2)})

    def test_pending_co_requisite_moves_with_its_partner(self):
        graph = _graph([_c("A", semester=1), _c("B", semester=2, co_requisites={"L"}), _c("L", semester=2)], [("B", "A")])
        impact = simulate_failure(graph, "A", 1)
        self.assertEqual(impact.delayed, {"A": (1, 2), "B": (2, 3), "L": (2, 3)})

    def test_passed_co_requisite_stays(self):
        graph = _graph([_c("A", semester=1), _c("B", semester=2, co_requisites={"L"}), _c("L", semester=2)], [("B", "A")])
        impact = simulate_failure(graph, "B", 2)
        self.assertEqual(impact.delayed, {"B": (2, 3)})
        self.assertEqual(impact.graduation, 3)


class TestPlanSlack(unittest.TestCase):
    def test_chain_in_its_minimum_length_is_all_critical(self):
        graph = _graph([_c("A"), _c("B"), _c("C"), _c("D")], [("B", "A"), ("C", "B")])
        a, b, c, d = (graph.courses[k] for k in "ABCD")
        self.assertEqual(plan_slack(graph, [[a, d], [b], [c]]), {"A": 0, "B": 0, "C": 0, "D": 2})

    def test_slack_is_measured_from_planned_semester_not_earliest(self):
        graph = _graph([_c("A"), _c("B")], [("B", "A")])
        a, b = graph.courses["A"], graph.courses["B"]
        self.assertEqual(plan_slack(graph, [[], [a], [], [b]]), {"A": 1, "B": 0})

    def test_courses_outside_the_plan_count_as_completed(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        b, c = graph.courses["B"], graph.courses["C"]
        self.assertEqual(plan_slack(graph, [[b], [c], []]), {"B": 1, "C": 1})

    def test_offering_parity_caps_latest_semester(self):
        graph = _graph([_c("A", semester_offered="odd"), _c("B")], [("B", "A")])
        a, b = graph.courses["A"], graph.courses["B"]
        self.assertEqual(plan_slack(graph, [[a], [], [], [b]]), {"A": 2, "B": 0})

    def test_co_requisites_share_the_tighter_latest_semester(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("C", "B")])
        graph.add_co_requisite("A", "B")
        a, b, c = (graph.courses[k] for k in "ABC")
        self.assertEqual(plan_slack(graph, [[a, b], [c], []]), {"A": 1, "B": 1, "C": 1})

    def test_failing_a_zero_slack_course_delays_graduation(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A")])
        a, b, c = (graph.courses[k] for k in "ABC")
        plan = [[a, c], [b]]
        slack = plan_slack(graph, plan)
        placement = {"A": 1, "B": 2, "C": 1}
        self.assertEqual(slack["A"], 0)
        self.assertEqual(simulate_failure(graph, "A", 1, placement).graduation, 3)
        self.assertEqual(slack["C"], 1)
        self.assertEqual(simulate_failure(graph, "C", 1, placement).graduation, 2)


class TestShiftedLoads(unittest.TestCase):
    def test_moves_delayed_credits_and_adds_new_semesters(self):
        graph = _graph([_c("A", credits=4), _c("B", credits=3), _c("C", credits=2)], [("B", "A")])
        a, b, c = (graph.courses[k] for k in "ABC")
        plan = [[a, c], [b]]
        impact = simulate_failure(graph, "A", 1, {"A": 1, "B": 2, "C": 1})
        self.assertEqual(shifted_loads(plan, impact), {1: 2, 2: 4, 3: 3})

    def test_no_delay_keeps_loads(self):
        graph = _graph([_c("A", credits=4), _c("B", credits=3)])
        a, b = graph.courses["A"], graph.courses["B"]
        impact = FailureImpact(original_graduation=2, graduation=2, delayed={})
        self.assertEqual(shifted_loads([[a], [b]], impact), {1: 4, 2: 3})
