import itertools
from collections import defaultdict

import numpy as np
import pytest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course
from prereqflow.simulation import build_problem, draw_attempts, simulate

RATES = {"A": 0.3, "B": 0.2, "C": 0.4, "D": 0.1, "E": 0.25, "F": 0.35}


@pytest.fixture
def problem():
    graph = PrereqGraph()
    for code, credits in (("A", 3), ("B", 2), ("C", 3), ("D", 2), ("E", 4), ("F", 1)):
        graph.add_course(Course(code=code, name=code, credits=credits))
    graph.courses["D"].semester_offered = [2]
    graph.courses["E"].min_completed_credits = 5
    graph.add_prerequisite("C", "A")
    graph.add_prerequisite("D", "B")
    graph.add_co_requisite("B", "F")
    return build_problem(graph, (), (), 7, RATES, 0.1, True)


PLAN = {"A": 1, "B": 1, "F": 1, "D": 2, "C": 2, "E": 3}


def exact_distribution(problem, plan, cap, route_cap, horizon):
    """Probabilidad exacta del semestre de grado, enumerando aprobar o no cada materia."""
    rate = dict(zip(problem.codes, problem.failure))
    credits = dict(zip(problem.codes, problem.credits))
    before = {c: {problem.codes[p] for p in ps} for c, ps in zip(problem.codes, problem.prerequisites)}
    groups = [[problem.codes[c] for c in problem.groups[g]] for g in problem.priority]
    states, result = {(frozenset(), False): 1.0}, defaultdict(float)
    for semester in range(1, horizon + 1):
        following = defaultdict(float)
        for (done, late), weight in states.items():
            earned, load, taken = sum(credits[c] for c in done), 0, []
            for group in groups:
                open_ = [c for c in group if c not in done]
                need = sum(credits[c] for c in open_)
                able = open_ and all(
                    before[c] <= done and (c != "D" or semester % 2 == 0) and (c != "E" or earned >= 5) for c in open_
                )
                room = cap if plan[group[0]] <= semester else route_cap if late else -1
                if able and load + need <= room:
                    load += need
                    taken += open_
            for passed in itertools.product((True, False), repeat=len(taken)):
                chance = weight
                for code, ok in zip(taken, passed):
                    chance *= 1 - rate[code] if ok else rate[code]
                now = done | {code for code, ok in zip(taken, passed) if ok}
                if len(now) == len(credits):
                    result[semester] += chance
                else:
                    following[now, late or not all(passed)] += chance
        states = following
    return result


def column(problem, plan):
    return np.array([[plan[code]] for code in problem.codes])


def test_simulation_matches_exact_distribution(problem):
    runs = 40_000
    finish = simulate(problem, column(problem, PLAN), draw_attempts(problem, runs), 7, np.array(6))
    exact = exact_distribution(problem, PLAN, 7, 6, 40)
    assert sum(exact.values()) == pytest.approx(1, abs=1e-6)
    for semester in range(3, 12):
        chance = exact[semester]
        margin = 4 * (chance * (1 - chance) / runs) ** 0.5
        assert np.mean(finish == semester) == pytest.approx(chance, abs=margin + 1e-9), semester


def test_plan_is_followed_when_nothing_fails(problem):
    trace = []
    once = np.ones((6, 1), dtype=np.int8)
    assert simulate(problem, column(problem, PLAN), once, 7, np.array(6), trace)[0] == 3
    assert [{problem.codes[c] for c in taken} for taken in trace] == [{"A", "B", "F"}, {"C", "D"}, {"E"}]


def test_approved_partner_does_not_hold_the_repeated_one(problem):
    attempts = np.array([[2 if code == "F" else 1] for code in problem.codes], dtype=np.int8)
    trace = []
    simulate(problem, column(problem, PLAN), attempts, 7, np.array(6), trace)
    taken = [{problem.codes[c] for c in semester} for semester in trace]
    assert taken[0] == {"A", "B", "F"}
    assert "F" in taken[1] and "B" not in taken[1]


def followed(courses, plan, attempts, prepare=lambda graph: None, cap=9, route_cap=6):
    graph = PrereqGraph()
    for code, extra in courses.items():
        graph.add_course(Course(code=code, name=code, credits=3, **extra))
    prepare(graph)
    problem = build_problem(graph, (), (), cap, {}, 0.1, True)
    times = np.array([[attempts.get(code, 1)] for code in problem.codes], dtype=np.int8)
    trace = []
    simulate(problem, column(problem, plan), times, cap, np.array(route_cap), trace)
    return ["".join(sorted(problem.codes[c] for c in semester)) for semester in trace]


def test_courses_move_ahead_only_after_a_failure_and_within_the_route_load():
    courses, plan = {code: {} for code in "ABCDX"}, {"A": 1, "X": 1, "B": 2, "C": 3, "D": 4}
    assert followed(courses, plan, {}) == ["AX", "B", "C", "D"]
    assert followed(courses, plan, {"A": 2}) == ["AX", "AB", "CD"]


def test_minimum_credits_hold_a_course_that_is_already_due():
    courses = {"A": {}, "M": {"min_completed_credits": 3}}
    assert followed(courses, {"A": 1, "M": 2}, {"A": 2}) == ["A", "A", "M"]


def test_repeated_partner_ignores_the_calendar_of_the_approved_one():
    courses = {"A": {"semester_offered": "odd"}, "B": {}}
    link = lambda graph: graph.add_co_requisite("A", "B")
    assert followed(courses, {"A": 1, "B": 1}, {"B": 2}, link) == ["AB", "B"]


def test_fail_again_equals_simulating_each_scenario(problem):
    attempts = draw_attempts(problem, 500)
    planned = column(problem, PLAN)
    together = simulate(problem, planned, attempts, 7, np.array(6), fail_again=[1, 4, 0])
    assert (together[0] == simulate(problem, planned, attempts, 7, np.array(6))).all()
    for row, unit in enumerate([1, 4, 0], start=1):
        extra = attempts.copy()
        extra[unit] += 1
        assert (together[row] == simulate(problem, planned, extra, 7, np.array(6))).all()


def test_runs_with_different_plans_do_not_mix(problem):
    slower = {**PLAN, "C": 3, "D": 4, "E": 5}
    attempts = draw_attempts(problem, 300)
    plans = np.repeat(np.hstack([column(problem, PLAN), column(problem, slower)]), 300, axis=1)
    both = simulate(problem, plans, np.tile(attempts, 2), 7, np.repeat([7, 6], 300))
    assert (both[:300] == simulate(problem, column(problem, PLAN), attempts, 7, np.array(7))).all()
    assert (both[300:] == simulate(problem, column(problem, slower), attempts, 7, np.array(6))).all()


def test_nobody_graduates_before_the_plan(problem):
    relaxed = {**PLAN, "E": 6}
    finish = simulate(problem, column(problem, relaxed), draw_attempts(problem, 2000), 7, np.array(7))
    assert finish.min() == 6


def test_offer_follows_the_calendar_and_not_the_plan_number():
    graph = PrereqGraph()
    graph.add_course(Course(code="A", name="A", semester_offered="odd"))
    assert build_problem(graph, (), (), 9, {}, 0.1, True).offered == ((False, True),)
    assert build_problem(graph, (), (), 9, {}, 0.1, False).offered == ((True, False),)


def test_attempts_are_geometric_and_repeatable(problem):
    attempts = draw_attempts(problem, 20_000)
    assert (attempts == draw_attempts(problem, 20_000)).all()
    expected = [1 / (1 - rate) for rate in problem.failure]
    assert attempts.mean(axis=1) == pytest.approx(expected, rel=0.03)
