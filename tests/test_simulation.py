import itertools
from collections import defaultdict

import numpy as np
import pytest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course
from prereqflow.simulation import MAX_SEMESTERS, build_problem, draw_luck, effective_failure, simulate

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
    return build_problem(graph, (), (), 7, RATES, 0.1, True, comfortable_credits=3, load_effect=0.25)


PLAN = {"A": 1, "B": 1, "F": 1, "D": 2, "C": 2, "E": 3}


def exact_distribution(problem, plan, route_cap, horizon):
    """Probabilidad exacta del semestre de grado y créditos repetidos esperados, enumerando aprobar o no cada materia."""
    repeated = 0.0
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
                if able and load + need <= route_cap and (late or plan[group[0]] <= semester):
                    load += need
                    taken += open_
            rate = {}
            for code in taken:
                odds = RATES[code] / (1 - RATES[code]) * 1.25 ** max(0, load - 3)
                rate[code] = odds / (1 + odds)
                repeated += weight * rate[code] * credits[code]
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
    return result, repeated


def luck_for(problem, times):
    """Suerte con la que cada unidad se aprueba justo en el intento pedido, si la carga no influye."""
    return np.array(
        [[(times.get(code, 1) - 0.5) * -np.log(rate)] for code, rate in zip(problem.codes, problem.failure)],
        dtype=np.float32,
    )


def column(problem, plan):
    return np.array([[plan[code]] for code in problem.codes])


def test_simulation_matches_exact_distribution(problem):
    runs = 40_000
    finish, repeated = simulate(problem, column(problem, PLAN), draw_luck(problem, runs), np.array(6))
    exact, expected = exact_distribution(problem, PLAN, 6, 60)
    assert repeated.mean() == pytest.approx(expected, abs=4 * repeated.std() / runs ** 0.5)
    assert sum(exact.values()) == pytest.approx(1, abs=1e-6)
    for semester in range(3, 12):
        chance = exact[semester]
        margin = 4 * (chance * (1 - chance) / runs) ** 0.5
        assert np.mean(finish == semester) == pytest.approx(chance, abs=margin + 1e-9), semester


def test_plan_is_followed_when_nothing_fails(problem):
    trace = []
    finish, repeated = simulate(problem, column(problem, PLAN), np.zeros((6, 1), dtype=np.float32), np.array(6), trace)
    assert (finish[0], repeated[0]) == (3, 0)
    assert [{problem.codes[c] for c in taken} for taken in trace] == [{"A", "B", "F"}, {"C", "D"}, {"E"}]


def test_approved_partner_does_not_hold_the_repeated_one(problem):
    trace = []
    nobody_fails = np.zeros((6, 1), dtype=np.float32)
    simulate(problem, column(problem, PLAN), nobody_fails, np.array(6), trace, problem.codes.index("F"))
    taken = [{problem.codes[c] for c in semester} for semester in trace]
    assert taken[0] == {"A", "B", "F"}
    assert "F" in taken[1] and "B" not in taken[1]


def followed(courses, plan, times, prepare=lambda graph: None, cap=9, route_cap=6):
    graph = PrereqGraph()
    for code, extra in courses.items():
        graph.add_course(Course(code=code, name=code, credits=3, **extra))
    prepare(graph)
    problem = build_problem(graph, (), (), cap, {}, 0.1, True)
    trace = []
    simulate(problem, column(problem, plan), luck_for(problem, times), np.array(route_cap), trace)
    return ["".join(sorted(problem.codes[c] for c in semester)) for semester in trace]


def test_courses_move_ahead_only_after_a_failure_and_within_the_route_load():
    courses, plan = {code: {} for code in "ABCDX"}, {"A": 1, "X": 1, "B": 2, "C": 3, "D": 4}
    assert followed(courses, plan, {}) == ["AX", "B", "C", "D"]
    assert followed(courses, plan, {"A": 2}) == ["AX", "AB", "CD"]


def test_catching_up_never_exceeds_the_route_load():
    courses, plan = {code: {} for code in "ABCD"}, {"A": 1, "B": 1, "C": 2, "D": 2}
    assert followed(courses, plan, {"A": 2, "B": 2}, cap=12) == ["AB", "AB", "CD"]


def test_minimum_credits_hold_a_course_that_is_already_due():
    courses = {"A": {}, "M": {"min_completed_credits": 3}}
    assert followed(courses, {"A": 1, "M": 2}, {"A": 2}) == ["A", "A", "M"]


def test_repeated_partner_ignores_the_calendar_of_the_approved_one():
    courses = {"A": {"semester_offered": "odd"}, "B": {}}
    link = lambda graph: graph.add_co_requisite("A", "B")
    assert followed(courses, {"A": 1, "B": 1}, {"B": 2}, link) == ["AB", "B"]


def test_runs_with_different_plans_do_not_mix(problem):
    slower = {**PLAN, "C": 3, "D": 4, "E": 5}
    luck = draw_luck(problem, 300)
    plans = np.repeat(np.hstack([column(problem, PLAN), column(problem, slower)]), 300, axis=1)
    both = simulate(problem, plans, np.tile(luck, 2), np.repeat([7, 6], 300))
    for result, first, second in zip(
        both,
        simulate(problem, column(problem, PLAN), luck, np.array(7)),
        simulate(problem, column(problem, slower), luck, np.array(6)),
    ):
        assert (result[:300] == first).all()
        assert (result[300:] == second).all()


def test_nobody_graduates_before_the_plan(problem):
    relaxed = {**PLAN, "E": 6}
    finish, _ = simulate(problem, column(problem, relaxed), draw_luck(problem, 2000), np.array(7))
    assert finish.min() == 6


def single(rate, credits=4):
    graph = PrereqGraph()
    graph.add_course(Course(code="A", name="A", credits=credits))
    return build_problem(graph, (), (), 9, {}, rate, True)


def test_a_forced_repeat_adds_one_semester_and_its_credits():
    problem = single(0.4)
    luck, planned = draw_luck(problem, 500), np.array([[1]])
    finish, repeated = simulate(problem, planned, luck, np.array(4))
    later, more = simulate(problem, planned, luck, np.array(4), repeat=0)
    assert (later == finish + 1).all()
    assert (more == repeated + 4).all()
    assert (repeated == 4 * (finish - 1)).all()


def test_luck_covers_every_stratum_so_averages_barely_depend_on_the_seed(problem):
    assert draw_luck(problem, 2401).mean(axis=1) == pytest.approx(np.ones(6), abs=0.003)


def test_attempts_are_geometric_and_repeatable():
    problem = single(0.2)
    luck = draw_luck(problem, 40_000)
    assert (luck == draw_luck(problem, 40_000)).all()
    finish, _ = simulate(problem, np.array([[1]]), luck, np.array(4))
    assert [np.mean(finish == t) for t in (1, 2, 3)] == pytest.approx([0.8, 0.16, 0.032], abs=0.008)


def test_load_raises_the_odds_only_above_the_comfortable_load():
    (half, fifth, never) = effective_failure([0.5, 0.2, 0.0], [10, 15, 17, 40], 15, 1.0)
    assert half.tolist() == pytest.approx([0.5, 0.5, 0.8, 0.95])
    assert fifth.tolist() == pytest.approx([0.2, 0.2, 0.5, 0.95])
    assert never.tolist() == [0, 0, 0, 0]
    assert effective_failure([0.2], [30], 15, 0.0)[0, 0] == pytest.approx(0.2)


def test_simulation_stops_at_the_horizon():
    problem = single(0.5)
    luck = luck_for(problem, {"A": MAX_SEMESTERS})
    assert simulate(problem, np.array([[1]]), luck, np.array(4))[0][0] == MAX_SEMESTERS
    with pytest.raises(ValueError, match="puede pasar de 100 semestres"):
        simulate(problem, np.array([[1]]), luck_for(problem, {"A": MAX_SEMESTERS + 1}), np.array(4))


def test_a_few_endless_runs_count_as_the_horizon_and_many_are_an_error():
    problem = single(0.5)
    luck = np.zeros((1, 100), dtype=np.float32)
    luck[0, :5] = 1e6
    finish, _ = simulate(problem, np.array([[1]]), luck, np.array(4))
    assert finish.tolist() == [MAX_SEMESTERS] * 5 + [1] * 95
    luck[0, 5] = 1e6
    with pytest.raises(ValueError, match="puede pasar de 100 semestres"):
        simulate(problem, np.array([[1]]), luck, np.array(4))


def test_offer_follows_the_calendar_and_not_the_plan_number():
    graph = PrereqGraph()
    graph.add_course(Course(code="A", name="A", semester_offered="odd"))
    assert build_problem(graph, (), (), 9, {}, 0.1, True).offered == ((False, True),)
    assert build_problem(graph, (), (), 9, {}, 0.1, False).offered == ((True, False),)


def test_a_forced_repeat_reaches_those_who_arrive_later():
    graph = PrereqGraph()
    for code in "AB":
        graph.add_course(Course(code=code, name=code, credits=3))
    graph.add_prerequisite("B", "A")
    problem = build_problem(graph, (), (), 9, {}, 0.1, True)
    luck = np.hstack([luck_for(problem, {"A": attempts}) for attempts in (1, 2)])
    finish, _ = simulate(problem, column(problem, {"A": 1, "B": 2}), luck, np.array(4), repeat=problem.codes.index("B"))
    assert finish.tolist() == [3, 4]
