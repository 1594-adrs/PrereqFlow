import itertools
import os
import random
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.models import Course, ElectiveRule
from prereqflow.routes import (
    Assumptions, _balanced, _Candidate, _fast, _safe, compute_routes, finish_probability, simulate_repeat, unit_label,
)

ROOT = Path(__file__).resolve().parent.parent
UTP_JSON = ROOT / "data" / "utp_sistemas.json"


def make_graph(courses, prerequisites=(), groups=None):
    graph = PrereqGraph()
    for code, credits, *extra in courses:
        graph.add_course(Course(code=code, name=f"Materia {code}", credits=credits, **(extra[0] if extra else {})))
    for course, prereq in prerequisites:
        graph.add_prerequisite(course, prereq)
    graph.elective_groups = {name: ElectiveRule(required) for name, required in (groups or {}).items()}
    return graph


def random_graph(seed):
    rng = random.Random(seed)
    size = rng.randint(4, 7)
    codes = [f"M{i}" for i in range(size)]
    courses = []
    for i, code in enumerate(codes):
        extra = {"semester_offered": rng.choice([None, None, None, "odd", "even"])}
        if i and rng.random() < 0.15:
            extra["min_completed_credits"] = rng.randint(1, 6)
        courses.append((code, rng.randint(1, 4), extra))
    links = [(b, a) for a, b in itertools.combinations(codes, 2) if rng.random() < 0.3]
    groups = {}
    if rng.random() < 0.6:
        options = [f"E{i}" for i in range(rng.randint(2, 3))]
        groups["Libre"] = rng.randint(1, len(options) - 1)
        for option in options:
            extra = {"required": False, "elective_group": "Libre", "semester_offered": rng.choice([None, None, "odd"])}
            courses.append((option, rng.randint(1, 4), extra))
            if rng.random() < 0.4:
                links.append((option, rng.choice(codes)))
    graph = make_graph(courses, links, groups)
    if groups and seed % 5 == 0:
        graph.courses[codes[0]].elective_group = "Libre"
    if rng.random() < 0.4:
        a, b = rng.sample(codes, 2)
        if a not in graph.get_prerequisite_closure(b) and b not in graph.get_prerequisite_closure(a):
            graph.add_co_requisite(a, b)
    completed = [code for code in codes if not graph.prerequisites[code] and rng.random() < 0.2]
    return graph, completed, rng.randint(4, 8), rng.random() < 0.5


def options(graph, name):
    return [c for c in sorted(graph.courses) if graph.courses[c].elective_group == name and not graph.courses[c].required]


def offered(course, number, next_term_is_odd):
    parity = 1 if (number % 2 == 1) == next_term_is_odd else 2
    return course.semester_offered is None or parity in course.semester_offered


def fewest_semesters(graph, completed, cap, next_term_is_odd):
    """Mínimo por fuerza bruta entre todas las electivas y todos los repartos."""
    mandatory = {code for code, course in graph.courses.items() if course.required}
    electives = sorted(set(graph.courses) - mandatory)
    best = None
    for size in range(len(electives) + 1):
        for chosen in itertools.combinations(electives, size):
            if any(
                sum(graph.courses[c].elective_group == name for c in chosen) != rule.required
                for name, rule in graph.elective_groups.items()
            ):
                continue
            found = _fewest_for(graph, frozenset(completed), mandatory | set(chosen), cap, next_term_is_odd)
            best = min((n for n in (best, found) if n is not None), default=None)
    return best


def _fewest_for(graph, start, goal, cap, next_term_is_odd):
    reached, idle = {start}, 0
    for number in itertools.count(1):
        if any(goal <= done for done in reached):
            return number - 1
        following = set(reached)
        for done in reached:
            earned = sum(graph.courses[c].credits for c in done)
            open_ = [
                c for c in goal - done
                if graph.prerequisites[c] <= done
                and offered(graph.courses[c], number, next_term_is_odd)
                and earned >= (graph.courses[c].min_completed_credits or 0)
            ]
            for size in range(1, len(open_) + 1):
                for taken in itertools.combinations(sorted(open_), size):
                    together = all(graph.co_requisites[c] <= done | set(taken) for c in taken)
                    if together and sum(graph.courses[c].credits for c in taken) <= cap:
                        following.add(done | set(taken))
        idle = idle + 1 if following == reached else 0
        if idle == 2:
            return None
        reached = following


def assert_valid(graph, route, completed, cap, next_term_is_odd):
    """Verificador independiente: cada cupo debe poder cumplirse con una electiva real."""
    slots = [(s.number, c) for s in route.semesters for c in s.courses if c not in graph.courses]
    planned = {c: s.number for s in route.semesters for c in s.courses if c in graph.courses}
    pools = [
        [c for c in options(graph, slot.split("#")[0]) if c not in planned]
        for _, slot in slots
    ]
    problems = []
    for choice in itertools.product(*pools):
        if len(set(choice)) == len(choice):
            when = {**planned, **{code: number for code, (number, _) in zip(choice, slots)}}
            problems.append(_broken_rule(graph, route, when, set(completed), cap, next_term_is_odd))
    assert None in problems, problems[:3]


def _broken_rule(graph, route, when, completed, cap, next_term_is_odd):
    needed = {code for code, course in graph.courses.items() if course.required} - completed
    if not needed <= set(when):
        return "faltan materias"
    for name, rule in graph.elective_groups.items():
        if len(set(options(graph, name)) & (set(when) | completed)) < rule.required:
            return f"faltan electivas de {name}"
    earned = sum(graph.courses[c].credits for c in completed)
    for semester in route.semesters:
        codes = [c for c, number in when.items() if number == semester.number]
        credits = sum(graph.courses[c].credits for c in codes)
        if len(codes) != len(semester.courses) or credits != semester.credits or credits > cap:
            return f"carga del semestre {semester.number}"
        for code in codes:
            course = graph.courses[code]
            if not offered(course, semester.number, next_term_is_odd):
                return f"{code} no se ofrece"
            if earned < (course.min_completed_credits or 0):
                return f"{code} sin créditos mínimos"
            if any(when.get(p, 99) >= semester.number for p in graph.prerequisites[code] - completed):
                return f"{code} antes de su prerrequisito"
            if any(when.get(k) != semester.number for k in graph.co_requisites[code] - completed):
                return f"{code} sin su correquisito"
        earned += credits
    return None


@lru_cache(maxsize=None)
def utp_routes(cap):
    graph = load_graph_from_json(UTP_JSON)
    return graph, compute_routes(graph, credit_cap=cap)


def elective_choices(graph):
    pools = [
        itertools.combinations(options(graph, name), rule.required)
        for name, rule in sorted(graph.elective_groups.items())
    ]
    return [sum(choice, ()) for choice in itertools.product(*pools)]


@pytest.mark.parametrize("block", range(10))
def test_routes_match_brute_force(block):
    solved = 0
    for seed in range(block * 25, block * 25 + 25):
        graph, completed, cap, odd = random_graph(seed)
        fewest = fewest_semesters(graph, completed, cap, odd)
        if fewest is None:
            with pytest.raises(ValueError):
                compute_routes(graph, completed, credit_cap=cap, next_term_is_odd=odd, runs=1)
            continue
        solved += 1
        fast, balanced, safe = compute_routes(graph, completed, credit_cap=cap, next_term_is_odd=odd, runs=16)
        for route in (fast, balanced, safe):
            assert_valid(graph, route, completed, cap, odd)
            assert route.minimum_semesters <= fewest <= len(route.semesters), seed
            assert route.proven_minimum == (len(route.semesters) == route.minimum_semesters)
        assert len(safe.semesters) <= len(fast.semesters) + 2
        reached = []
        for chosen in elective_choices(graph):
            try:
                reached.append(len(compute_routes(graph, completed, chosen, cap, next_term_is_odd=odd, runs=1)[0].semesters))
            except ValueError:
                pass
        assert min(reached) == fewest, seed
    assert solved >= 15


@pytest.mark.parametrize("cap, lengths", [(18, (11, 12, 13)), (21, (9, 10, 11))])
def test_utp_routes_are_three_real_options(cap, lengths):
    graph, routes = utp_routes(cap)
    fast, balanced, safe = routes
    assert [route.id for route in routes] == ["fast", "balanced", "safe"]
    assert tuple(len(route.semesters) for route in routes) == lengths
    assert fast.proven_minimum and not safe.proven_minimum
    assert fast.peak_weekly_hours > balanced.peak_weekly_hours > safe.peak_weekly_hours
    assert fast.expected_repeated_credits > balanced.expected_repeated_credits > safe.expected_repeated_credits
    assert fast.median_semesters <= balanced.median_semesters <= safe.median_semesters
    for route in routes:
        assert route.credit_cap == max(s.credits for s in route.semesters) <= cap
        assert sum(s.credits for s in route.semesters) == 184
        assert sum(route.graduation.values()) == pytest.approx(1)
        assert min(route.graduation) >= len(route.semesters)
        planned = {c: s.number for s in route.semesters for c in s.courses}
        for code, number in planned.items():
            for prereq in graph.prerequisites.get(code, ()):
                assert planned[prereq] < number


@pytest.mark.parametrize("cap", [18, 21])
def test_longer_routes_do_not_end_in_an_almost_empty_semester(cap):
    graph = load_graph_from_json(UTP_JSON)
    completed = [code for code, course in graph.courses.items() if course.required and course.semester <= 4]
    fast, balanced, safe = compute_routes(graph, completed, credit_cap=cap, runs=800)
    assert len(fast.semesters) < len(balanced.semesters) <= len(safe.semesters)
    for route in (balanced, safe):
        assert route.semesters[-1].credits * 4 >= max(s.credits for s in route.semesters)


def test_semester_figures_follow_the_assumptions():
    graph = make_graph([("A", 4), ("B", 2)])
    assumptions = Assumptions(failure={"A": 0.5}, default_failure=0.1, weekly_hours_per_credit=3)
    (semester,) = compute_routes(graph, credit_cap=6, assumptions=assumptions)[0].semesters
    assert semester.credits == 6
    assert semester.weekly_hours == 18
    assert semester.expected_repeated_credits == pytest.approx(4 * 0.5 + 2 * 0.1)
    assert semester.clean_probability == pytest.approx(0.5 * 0.9)


def test_semester_figures_grow_with_the_load():
    graph = make_graph([("A", 3), ("B", 3)])
    assumptions = Assumptions(default_failure=0.1, comfortable_credits=4, load_effect=0.5)
    (semester,) = compute_routes(graph, credit_cap=6, assumptions=assumptions)[0].semesters
    # odds 1/9 · 1,5² = 0,25, es decir, p = 0,2
    assert semester.expected_repeated_credits == pytest.approx(6 * 0.2)
    assert semester.clean_probability == pytest.approx(0.8 ** 2)


def test_route_figures_of_a_single_course():
    route = compute_routes(make_graph([("A", 4)]), assumptions=Assumptions(default_failure=0.2))[0]
    # P(T <= t) = 1 - 0,2^t: 0,80 y 0,96; repite 4 · 0,2 / 0,8 = 1 crédito
    assert (route.median_semesters, route.likely_semesters) == (1, 2)
    assert [finish_probability(route, t) for t in (0, 1, 2)] == pytest.approx([0, 0.8, 0.96], abs=0.03)
    assert route.on_plan_probability == finish_probability(route, 1)
    assert route.expected_repeated_credits == pytest.approx(1, abs=0.2)


def candidate(name, semesters=10, peak=15, danger=2.0, finish=11.0, repeated=10.0, on_time=0.5):
    return _Candidate((name,), semesters, peak, danger, finish, repeated, on_time)


def test_fast_ignores_differences_under_a_tenth_of_a_semester():
    options = [
        candidate(1, finish=11.0, danger=3), candidate(2, finish=11.08, danger=2),
        candidate(3, finish=11.2, danger=1), candidate(4, semesters=11, finish=10, danger=0),
    ]
    assert _fast(options).planned == (2,)


def test_safe_repeats_less_and_only_then_looks_at_the_deadline():
    options = [
        candidate(1, repeated=10.0, on_time=0.2), candidate(2, repeated=10.15, on_time=0.5),
        candidate(3, repeated=10.3, on_time=0.9),
    ]
    assert _safe(options).planned == (2,)


def test_balanced_takes_the_least_danger_among_almost_equal_distances():
    # Distancias al ideal: 1; 1; 0,559; 0,595; 0,682
    options = [
        candidate(1, finish=10, peak=18, danger=3.0), candidate(2, finish=12, peak=14, danger=1.0),
        candidate(3, finish=11, peak=15, danger=1.5), candidate(4, finish=11.1, peak=15, danger=1.4),
        candidate(5, finish=11.3, peak=15, danger=1.3),
    ]
    assert _balanced(options).planned == (4,)


@pytest.mark.parametrize("effect", [0, 0.01, 0.05, 0.3])
@pytest.mark.parametrize("name", ["data/utp_sistemas", "examples/ingenieria_electronica", "examples/biologia"])
def test_safe_is_the_safest_of_the_three_at_a_common_deadline(name, effect):
    routes = compute_routes(load_graph_from_json(ROOT / f"{name}.json"), assumptions=Assumptions(load_effect=effect))
    safe, deadline = routes[2], max(len(route.semesters) for route in routes)
    limit = 1.02 * min(route.expected_repeated_credits for route in routes) + 1e-6
    assert safe.expected_repeated_credits <= limit
    for route in routes:
        if route.expected_repeated_credits <= limit:
            assert finish_probability(route, deadline) <= finish_probability(safe, deadline)


def test_the_fast_route_can_also_be_the_safest():
    graph = load_graph_from_json(UTP_JSON)
    fast, _, safe = compute_routes(graph, credit_cap=21, assumptions=Assumptions(load_effect=0))
    assert safe.id == "safe" and safe.semesters == fast.semesters


def test_without_failures_every_route_keeps_its_promise():
    graph = load_graph_from_json(UTP_JSON)
    for route in compute_routes(graph, assumptions=Assumptions(default_failure=0), runs=8):
        assert route.graduation == {len(route.semesters): 1.0}
        assert route.on_plan_probability == 1


def test_danger_is_spread_when_risky_courses_need_not_meet():
    courses = [(f"R{i}", 3) for i in range(3)] + [(f"S{i}", 3) for i in range(6)]
    risky = {f"R{i}": 0.4 for i in range(3)}
    fast = compute_routes(make_graph(courses), credit_cap=9, assumptions=Assumptions(failure=risky))[0]
    assert len(fast.semesters) == 3
    assert [sum(c in risky for c in s.courses) for s in fast.semesters] == [1, 1, 1]


def test_identical_routes_are_returned_and_recognizable():
    routes = compute_routes(make_graph([("A", 3), ("B", 3)], [("B", "A")]))
    assert [route.id for route in routes] == ["fast", "balanced", "safe"]
    assert routes[0].semesters == routes[1].semesters == routes[2].semesters


def test_finished_degree_has_empty_routes():
    for route in compute_routes(make_graph([("A", 3)]), completed=["a"]):
        assert route.semesters == ()
        assert route.graduation == {0: 1.0}
        assert route.on_plan_probability == 1


def test_key_courses_name_what_they_open_and_what_they_delay():
    graph, routes = utp_routes(18)
    first = routes[0].semesters[0]
    (key,) = first.key_courses
    assert key.code == "IS105"
    assert (key.opens_courses, key.opens_credits) == (16, 55)
    assert key.reasons[0] == "Abre 16 materias, empezando por Programación II."
    assert key.failure == pytest.approx(0.114, abs=0.0005)
    for route in routes:
        for semester in route.semesters:
            assert len(semester.key_courses) <= 3
            for item in semester.key_courses:
                assert item.code in graph.courses and item.code in semester.courses
                assert item.reasons


@pytest.mark.parametrize("offer, delay, text", [(None, 1, "1 semestre."), ("odd", 2, "2 semestres.")])
def test_key_course_says_the_delay_that_repeating_it_guarantees(offer, delay, text):
    for first, other in (("A", "Z"), ("Z", "A")):
        graph = make_graph([(first, 3, {"semester_offered": offer}), (other, 3), ("M", 3)], [("M", first)])
        semester = compute_routes(graph, credit_cap=6)[0].semesters[0]
        (key,) = semester.key_courses
        assert (key.code, key.delay) == (first, delay)
        assert key.reasons[:2] == ("Abre Materia M.", f"Si la repites, tu grado se corre al menos {text}")


def test_flat_semester_has_no_key_courses_until_a_risk_is_raised():
    graph = make_graph([(code, 3) for code in "ABCDEF"])
    calm = compute_routes(graph, credit_cap=18)[0].semesters[0]
    assert calm.key_courses == ()
    raised = compute_routes(graph, credit_cap=18, assumptions=Assumptions(failure={"C": 0.4}))[0].semesters[0]
    assert [key.code for key in raised.key_courses] == ["C"]
    assert "Le pusiste 40 % de probabilidad de reprobarla." in raised.key_courses[0].reasons


def test_an_open_elective_slot_is_never_a_key_course():
    elective = {"required": False, "elective_group": "Libre"}
    graph = make_graph([("A", 3), ("B", 3), ("C", 3), ("E", 3, elective)], groups={"Libre": 1})
    assumptions = Assumptions(failure={"Libre#1": 0.5})
    assert compute_routes(graph, assumptions=assumptions)[0].semesters[0].key_courses == ()


def test_repeating_a_course_replans_within_the_cap():
    graph = make_graph([("A", 3), ("B", 3), ("C", 3), ("X", 3), ("Y", 3)], [("B", "A"), ("C", "B")])
    route = compute_routes(graph, credit_cap=6)[0]
    repeated = simulate_repeat(graph, route, "A", credit_cap=6)
    assert [("A" in s.courses) for s in repeated.semesters] == [True, True, False, False]
    assert len(repeated.semesters) == 4
    assert all(s.credits <= 6 for s in repeated.semesters)
    assert min(repeated.graduation) == 4
    spare = simulate_repeat(graph, route, "X", credit_cap=6)
    assert len(spare.semesters) == len(route.semesters) == 3


def test_repeating_keeps_the_announced_load():
    graph, routes = utp_routes(21)
    safe = routes[2]
    assert safe.credit_cap < 21
    repeated = simulate_repeat(graph, safe, "IS105", credit_cap=21)
    assert max(s.credits for s in repeated.semesters) <= safe.credit_cap == repeated.credit_cap
    assert repeated.expected_repeated_credits > safe.expected_repeated_credits


def test_repeat_rejects_foreign_courses_and_routes():
    graph = make_graph([("A", 3), ("B", 3)])
    route = compute_routes(graph)[0]
    with pytest.raises(ValueError, match="no está en esta ruta"):
        simulate_repeat(graph, route, "Z")
    with pytest.raises(ValueError, match="Vuelve a calcularla"):
        simulate_repeat(graph, route, "A", completed=["B"])


def test_chosen_elective_takes_the_slot_and_brings_its_requisites():
    electives = {"required": False, "elective_group": "Libre"}
    graph = make_graph([("A", 3), ("P", 3, {"required": False}), ("E", 3, electives), ("F", 3, electives)], [("E", "P")], {"Libre": 1})
    open_route = compute_routes(graph)[0]
    assert {c for s in open_route.semesters for c in s.courses} == {"A", "Libre#1"}
    chosen = compute_routes(graph, chosen_electives=["e"])[0]
    assert [set(s.courses) for s in chosen.semesters] == [{"A", "P"}, {"E"}]
    done = compute_routes(graph, completed=["F"])[0]
    assert {c for s in done.semesters for c in s.courses} == {"A"}


def test_mandatory_course_inside_a_group_is_taken_and_does_not_fill_the_slot():
    elective = {"required": False, "elective_group": "Libre"}
    graph = make_graph(
        [("A", 1, {"elective_group": "Libre"}), ("E", 3, elective), ("F", 4, elective)], groups={"Libre": 1}
    )
    for completed, expected in (([], {"A", "Libre#1"}), (["A"], {"Libre#1"}), (["E"], {"A"})):
        for route in compute_routes(graph, completed):
            assert {c for s in route.semesters for c in s.courses} == expected
    assert compute_routes(graph, credit_cap=4)[0].minimum_semesters == 1
    with pytest.raises(ValueError, match="«Libre» pide 1 materias"):
        compute_routes(make_graph([("A", 1, {"elective_group": "Libre"})], groups={"Libre": 1}))


def test_electives_that_depend_on_another_group_are_resolved_in_any_order():
    basic = {"required": False, "elective_group": "Básica"}
    for name in ("Avanzada", "Zeta"):
        advanced = {"required": False, "elective_group": name}
        graph = make_graph(
            [("A1", 1, basic), ("R3", 3, basic), ("H3", 3, basic), ("R4", 3, advanced), ("H4", 3, advanced)],
            [("R4", "R3"), ("H4", "H3")], {"Básica": 1, name: 1},
        )
        fast = compute_routes(graph)[0]
        assert [s.courses for s in fast.semesters] == [("Básica#1",), (f"{name}#1",)]
        assert fast.semesters[0].credits == 3


def test_unit_label_reads_courses_and_slots():
    graph = make_graph([("A", 3)], groups={"Libre": 2, "Deporte": 1})
    assert unit_label(graph, "A") == "Materia A"
    assert unit_label(graph, "Libre#2") == "Libre, cupo 2"
    assert unit_label(graph, "Deporte#1") == "Deporte"


def test_approved_co_requisite_does_not_block():
    graph = make_graph([("A", 3), ("B", 3), ("C", 3)], [("B", "C")])
    graph.add_co_requisite("A", "B")
    assert [set(s.courses) for s in compute_routes(graph)[0].semesters] == [{"C"}, {"A", "B"}]
    assert [set(s.courses) for s in compute_routes(graph, completed=["B", "C"])[0].semesters] == [{"A"}]


@pytest.mark.parametrize("build, message", [
    (lambda: (make_graph([("A", 7)]), 6), r"Materia A \(A\) vale 7 créditos y tu tope es 6\. Sube el tope a 7 o más"),
    (lambda: (_linked(make_graph([("A", 4), ("B", 4)])), 6), r"suman 8 créditos y tu tope es 6\. Sube el tope a 8"),
    (lambda: (_linked(make_graph([("A", 2, {"semester_offered": "odd"}), ("B", 2, {"semester_offered": "even"})])), 6), "no se ofrecen en un mismo semestre"),
    (lambda: (make_graph([("A", 3), ("B", 3, {"min_completed_credits": 9})]), 6), "pide 9 créditos aprobados, pero antes de cursarla solo puedes reunir 3"),
    (lambda: (make_graph([("A", 3, {"min_completed_credits": 3}), ("B", 3, {"min_completed_credits": 3})]), 6), "No hay forma de llegar a A, B"),
    (lambda: (make_graph([("A", 3), ("B", 3)], [("A", "B"), ("B", "A")]), 6), "se contradicen"),
    (lambda: (make_graph([("A", 3)], groups={"Libre": 1}), 6), "«Libre» pide 1 materias"),
])
def test_impossible_plans_say_what_to_change(build, message):
    graph, cap = build()
    with pytest.raises(ValueError, match=message):
        compute_routes(graph, credit_cap=cap)


def test_credit_shortage_caused_by_a_light_elective_suggests_choosing_another():
    elective = {"required": False, "elective_group": "Libre"}
    graph = make_graph(
        [("A", 3), ("B", 3, {"min_completed_credits": 6}), ("E", 1, elective), ("F", 3, elective)], groups={"Libre": 1}
    )
    with pytest.raises(ValueError, match="solo puedes reunir 4. Elige tú las electivas"):
        compute_routes(graph)
    assert len(compute_routes(graph, chosen_electives=["F"])[0].semesters) == 2


def _linked(graph):
    graph.add_co_requisite("A", "B")
    return graph


def test_unknown_codes_and_impossible_rates_are_rejected():
    graph = make_graph([("A", 3)])
    with pytest.raises(ValueError, match="No encuentro estas materias"):
        compute_routes(graph, completed=["ZZ"])
    with pytest.raises(ValueError, match="debe estar entre 0 % y 95 %"):
        compute_routes(graph, assumptions=Assumptions(failure={"A": 1.0}))
    with pytest.raises(ValueError, match="El efecto de la carga debe estar entre 0 % y 100 %"):
        compute_routes(graph, assumptions=Assumptions(load_effect=-0.1))


@pytest.mark.parametrize("size, cap, failure", [(500, 1, 0.95), (500, 1, 0.1), (500, 40, 0.95), (101, 1, 0.0)])
def test_too_many_credits_are_rejected_before_simulating(size, cap, failure, monkeypatch):
    monkeypatch.setattr("prereqflow.routes.simulate", None)
    graph = make_graph([(f"C{i}", 1) for i in range(size)])
    with pytest.raises(ValueError, match="puede pasar de 100 semestres"):
        compute_routes(graph, credit_cap=cap, assumptions=Assumptions(default_failure=failure))


def test_an_endless_chain_is_rejected_before_simulating(monkeypatch):
    monkeypatch.setattr("prereqflow.routes.simulate", None)
    codes = [f"C{i}" for i in range(101)]
    graph = make_graph([(code, 1) for code in codes], zip(codes[1:], codes))
    with pytest.raises(ValueError, match="puede pasar de 100 semestres"):
        compute_routes(graph, credit_cap=40, assumptions=Assumptions(default_failure=0))


def test_same_result_with_any_hash_seed():
    script = (
        "from tests.test_routes import *;"
        "g = load_graph_from_json(UTP_JSON); r = compute_routes(g, runs=160);"
        "print(r, simulate_repeat(g, r[1], 'IS284', runs=160))"
    )
    runs = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", script], cwd=ROOT, stdout=subprocess.PIPE,
            env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONIOENCODING": "utf-8"},
        )
        for seed in ("0", "1", "2")
    ]
    outputs = {process.communicate()[0] for process in runs}
    assert all(process.returncode == 0 for process in runs)
    assert len(outputs) == 1 and len(outputs.pop()) > 1000


def test_one_feared_course_keeps_its_routes_and_its_company():
    graph = load_graph_from_json(UTP_JSON)
    feared = Assumptions(failure={"IS105": 0.95})
    for route in compute_routes(graph, credit_cap=21, assumptions=feared):
        assert simulate_repeat(graph, route, "IS105", credit_cap=21, assumptions=feared).median_semesters <= 100
    balanced = compute_routes(graph, credit_cap=21, assumptions=Assumptions(failure={"IS105": 0.5}))[1]
    semester = next(s for s in balanced.semesters if "IS105" in s.courses)
    assert semester.credits > balanced.credit_cap / 2
