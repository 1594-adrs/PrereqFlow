import math
import random
import unittest
from pathlib import Path
from unittest import mock

from prereqflow.critical_path import earliest_semesters
from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.models import Course
from prereqflow.optimizer import compare_plans, credit_variance, optimal_study_plan
from prereqflow.planner import generate_study_plan

UTP_JSON = Path(__file__).resolve().parent.parent / "data" / "utp_sistemas.json"


def _graph(courses, prereqs=()):
    graph = PrereqGraph()
    for course in courses:
        graph.add_course(course)
    for course, prereq in prereqs:
        graph.add_prerequisite(course, prereq)
    return graph


def _c(code, credits=3, **kwargs):
    return Course(code=code, name=code, credits=credits, **kwargs)


def _lower_bound(graph, max_credits, completed=()):
    earliest = earliest_semesters(graph, completed)
    credits = sum(graph.courses[c].credits for c in earliest)
    return max(max(earliest.values(), default=0), math.ceil(credits / max_credits))


class PlanAssertions(unittest.TestCase):
    def assertValidPlan(self, graph, plan, max_credits, completed=()):
        done = {c.upper() for c in completed}
        when = {c.code: i for i, semester in enumerate(plan, start=1) for c in semester}
        self.assertEqual(set(when), set(graph.courses) - done)
        self.assertEqual(sum(len(s) for s in plan), len(when))
        earned = graph.completed_credits(done)
        for t, semester in enumerate(plan, start=1):
            self.assertLessEqual(sum(c.credits for c in semester), max_credits)
            for course in semester:
                self.assertTrue(course.is_offered_in_semester(t), course.code)
                for prereq in graph.get_prerequisites(course.code) - done:
                    self.assertLess(when[prereq], t, f"{prereq} before {course.code}")
                for partner in graph.get_co_requisites(course.code) - done:
                    self.assertEqual(when[partner], t, f"{partner} with {course.code}")
                if course.min_completed_credits:
                    self.assertGreaterEqual(earned, course.min_completed_credits)
            earned += sum(c.credits for c in semester)


class TestOptimalPlanner(PlanAssertions):
    def _trap(self):
        return _graph(
            [_c("X1"), _c("X2"), _c("ZA", difficulty=2.0), _c("ZB"), _c("ZC")],
            [("ZB", "ZA"), ("ZC", "ZB")],
        )

    def test_beats_every_heuristic_on_known_instance(self):
        graph = self._trap()
        stats = compare_plans(graph, max_credits=6, max_semesters=6)
        self.assertEqual({m: stats[m]["semesters"] for m in ("balanced", "fast", "low_risk")},
                         {"balanced": 4, "fast": 4, "low_risk": 4})
        self.assertEqual(stats["optimal"]["semesters"], 3)
        self.assertTrue(stats["optimal"]["optimal"])
        self.assertIsNone(stats["optimal"]["fallback"])

    def test_known_optimum_is_balanced(self):
        graph = _graph([_c(code) for code in ("A", "B", "C", "D")])
        result = optimal_study_plan(graph, max_credits=9)
        self.assertEqual(len(result.semesters), 2)
        self.assertEqual(credit_variance(result.semesters), 0)
        self.assertTrue(result.optimal)

    def test_offering_parity(self):
        graph = _graph([_c("A", semester_offered="odd"), _c("B", semester_offered="odd"), _c("C")], [("B", "A")])
        result = optimal_study_plan(graph, max_credits=3, max_semesters=5)
        self.assertEqual([[c.code for c in s] for s in result.semesters], [["A"], ["C"], ["B"]])

    def test_parity_can_force_an_empty_semester(self):
        graph = _graph([_c("A", semester_offered="odd"), _c("B", semester_offered="odd")], [("B", "A")])
        result = optimal_study_plan(graph, max_credits=6, max_semesters=5)
        self.assertEqual([[c.code for c in s] for s in result.semesters], [["A"], [], ["B"]])
        self.assertTrue(result.optimal)

    def test_co_requisites_min_credits_and_completed(self):
        graph = _graph(
            [_c("A"), _c("B", co_requisites={"L"}), _c("L", credits=1), _c("CAP", min_completed_credits=7), _c("D")],
            [("B", "A")],
        )
        result = optimal_study_plan(graph, max_credits=7, completed=["d"])
        self.assertValidPlan(graph, result.semesters, 7, completed=["D"])
        self.assertEqual(len(result.semesters), 3)

    def test_infeasible_within_semester_limit(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        with self.assertRaises(ValueError):
            optimal_study_plan(graph, max_credits=9, max_semesters=2)

    def test_course_above_credit_limit(self):
        with self.assertRaises(ValueError):
            optimal_study_plan(_graph([_c("A", credits=8)]), max_credits=6)

    def test_falls_back_to_best_heuristic_when_solver_does_not_finish(self):
        graph = self._trap()
        with mock.patch("prereqflow.optimizer._solve", return_value=(None, False)):
            result = optimal_study_plan(graph, max_credits=6, max_semesters=6)
        self.assertFalse(result.optimal)
        self.assertEqual(result.fallback, "balanced")
        self.assertEqual(len(result.semesters), 4)
        self.assertValidPlan(graph, result.semesters, 6)

    def test_generate_study_plan_optimal_mode(self):
        plan = generate_study_plan(self._trap(), max_credits=6, max_semesters=6, plan_type="optimal")
        self.assertEqual(len(plan), 3)

    def test_never_beats_lower_bound_on_random_dags(self):
        rng = random.Random(7)
        for _ in range(15):
            n = rng.randint(4, 9)
            courses = [
                _c(f"C{i}", credits=rng.randint(1, 4), semester_offered=rng.choice([None, None, "odd", "even"]))
                for i in range(n)
            ]
            edges = [(f"C{j}", f"C{i}") for i in range(n) for j in range(i + 1, n) if rng.random() < 0.25]
            graph = _graph(courses, edges)
            result = optimal_study_plan(graph, max_credits=6, max_semesters=30)
            heuristic = min(len(generate_study_plan(graph, 6, 30, mode)) for mode in ("balanced", "fast", "low_risk"))
            self.assertTrue(result.optimal)
            self.assertValidPlan(graph, result.semesters, 6)
            self.assertGreaterEqual(len(result.semesters), _lower_bound(graph, 6))
            self.assertEqual(result.lower_bound, _lower_bound(graph, 6))
            self.assertLessEqual(len(result.semesters), heuristic)


class TestOptimalPlannerUTP(PlanAssertions):
    def test_utp_curriculum_solves_to_proven_optimum(self):
        graph = load_graph_from_json(str(UTP_JSON))
        for max_credits in (18, 20):
            result = optimal_study_plan(graph, max_credits=max_credits, max_semesters=16, time_limit=30)
            self.assertTrue(result.optimal, max_credits)
            self.assertValidPlan(graph, result.semesters, max_credits)
            self.assertGreaterEqual(len(result.semesters), _lower_bound(graph, max_credits))


class TestComparePlans(unittest.TestCase):
    def test_infeasible_modes_report_none(self):
        graph = _graph([_c("A"), _c("B"), _c("C")], [("B", "A"), ("C", "B")])
        stats = compare_plans(graph, max_credits=9, max_semesters=2)
        self.assertTrue(all(entry["semesters"] is None for entry in stats.values()))
        self.assertEqual(set(stats), {"balanced", "fast", "low_risk", "optimal"})
