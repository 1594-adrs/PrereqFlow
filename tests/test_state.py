import json
import threading
import time
from types import SimpleNamespace

import pytest

from prereqflow import state
from prereqflow.graph import PrereqGraph
from prereqflow.routes import compute_routes
from prereqflow.style import md


def _course(code, **extra):
    return {"code": code, "name": f"Materia {code}", "credits": 3, "semester": 1, **extra}


@pytest.fixture()
def graph():
    return PrereqGraph.from_dict({
        "program": "Prueba",
        "credit_cap": 9,
        "elective_groups": [{"name": "Libre", "required": 1, "assumed": True}],
        "courses": [
            _course("A"), _course("B"), _course("C", co_requisites=["B"]),
            _course("E1", required=False, elective_group="Libre", credits=2),
            _course("E2", required=False, elective_group="Libre", credits=4),
        ],
        "prerequisites": [{"course": "B", "prereq": "A"}, {"course": "C", "prereq": "A", "assumed": True}],
    })


def test_choices_survive_the_url(graph):
    choices = state.Choices(
        credit_cap=12, completed=("A",), electives=("E1",), route="safe", default_failure=20,
        failure=(("B", 45), ("Libre#1", 5)), weeks=18, starts_odd=False,
        comfortable_credits=9, load_effect=0,
    )
    assert state.read_choices(graph, state.write_choices(graph, choices)) == choices


def test_default_choices_leave_the_url_clean(graph):
    assert state.write_choices(graph, state.read_choices(graph, {})) == {}


def test_url_is_not_trusted(graph):
    choices = state.read_choices(graph, {
        "a": ["A", "A", "NOPE", "<script>"], "e": ["A", "E1", "NOPE"], "t": ["-5"], "r": ["root"],
        "p": ["9999999999999999999999"], "f": ["B:200", "B", "X:10", ":", "C:abc", "Libre#9:50"], "w": ["1"], "n": ["7"],
        "c": ["0"], "i": ["101"],
    })
    assert choices == state.Choices(
        credit_cap=9, completed=("A",), electives=("E1",), failure=(("B", 95),), weeks=12, comfortable_credits=1, load_effect=100,
    )
    assert state.read_choices(graph, {"t": ["999"], "p": ["²"]}).credit_cap == 40


def test_default_cap_admits_what_is_taken_together(graph):
    graph.credit_cap = 2
    assert state.default_cap(graph) == sum(graph.courses[code].credits for code in ("B", "C"))


def test_progress_file_round_trip(graph):
    choices = state.Choices(credit_cap=12, completed=("A",), electives=("E2",))
    assert state.parse_progress(graph, state.dump_progress(graph, choices).encode()) == (choices, 0)


@pytest.mark.parametrize("raw", [
    b"\xff\xfe", b"[]", b"{", b"null", b'{"format": "otro"}', b'{"format": "prereqflow-avance", "choices": {"a": "A"}}',
    b'{"format": "prereqflow-avance", "choices": {"a": [1]}}', b"[" * 100_000,
])
def test_progress_file_rejects_anything_else(graph, raw):
    with pytest.raises(ValueError):
        state.parse_progress(graph, raw)


def test_progress_file_reports_unknown_courses(graph):
    raw = json.dumps({"format": state.PROGRESS_FORMAT, "choices": {"a": ["A", "Z1", "Z2"]}}).encode()
    choices, unknown = state.parse_progress(graph, raw)
    assert (choices.completed, unknown) == (("A",), 2)


@pytest.mark.parametrize("raw", [b"{", b"[]", b'{"courses": []}', b'{"courses": [{"code": "A"}]}', b"[" * 100_000])
def test_plan_file_rejects_what_cannot_be_planned(raw):
    with pytest.raises(ValueError):
        state.parse_plan(raw)


def test_marking_uses_the_current_progress_not_the_drawn_one(graph, monkeypatch):
    session = SimpleNamespace(choices=state.Choices(9, completed=("A",), electives=("E1",)))
    monkeypatch.setattr(state.st, "session_state", session)
    state.mark(["B"], True)
    state.mark(["E1"], True)
    assert (session.choices.completed, session.choices.electives) == (("A", "B", "E1"), ())
    state.mark(["A"], False)
    assert session.choices.completed == ("B", "E1")


def test_editing_a_course_keeps_its_dependents_and_marks_assumptions(graph):
    entry = {**graph.courses["B"].to_dict(), "name": "Otra"}
    edited = PrereqGraph.from_dict(state.with_course(graph, entry, ["E1"], [], confirmed=False))
    assert list(edited.courses) == list(graph.courses)
    assert edited.courses["B"].name == "Otra"
    assert edited.get_prerequisites("B") == {"E1"}
    assert ("B", "E1") in edited.assumed_prerequisites
    assert edited.get_co_requisites("B") == edited.get_co_requisites("C") == set()
    kept = PrereqGraph.from_dict(state.with_course(graph, graph.courses["B"].to_dict(), ["A", "E1"], [], False))
    assert {pair for pair in kept.assumed_prerequisites if pair[0] == "B"} == {("B", "E1")}
    sure = PrereqGraph.from_dict(state.with_course(graph, graph.courses["C"].to_dict(), ["A"], [], True))
    assert not sure.assumed_prerequisites
    entry = {**graph.courses["A"].to_dict(), "credits": 4}
    assert PrereqGraph.from_dict(state.with_course(graph, entry, [], [], True)).get_dependents("A") == {"B", "C"}
    assert graph.courses["A"].credits == 3


def test_removing_a_course_removes_its_relations(graph):
    edited = PrereqGraph.from_dict(state.without_course(graph, "A"))
    assert "A" not in edited.courses
    assert edited.get_prerequisites("B") == edited.get_prerequisites("C") == set()
    assert edited.get_co_requisites("B") == {"C"}


def test_elective_rule_can_be_confirmed(graph):
    rule = PrereqGraph.from_dict(state.with_rule(graph, "Libre", 2, False)).elective_groups["Libre"]
    assert (rule.required, rule.assumed) == (2, False)


def test_every_distributed_plan_has_routes_with_its_default_cap():
    for plan_id, path in state.PLAN_FILES.items():
        plan = PrereqGraph.from_dict(json.loads(path.read_text(encoding="utf-8")))
        routes = compute_routes(plan, credit_cap=state.default_cap(plan), runs=50)
        assert len(routes) == 3 and routes[0].semesters, plan_id


def test_plan_file_limits_size_metadata_and_broken_text():
    course = {"code": "A", "name": "Uno", "credits": 3, "metadata": {"requisite_status": "x", "relleno": [1]}}
    assert state.parse_plan(json.dumps({"courses": [course]}).encode())["courses"][0]["metadata"] == {"requisite_status": "x"}
    with pytest.raises(ValueError, match="256 KB"):
        state.parse_plan(b" " * (256 * 1024 + 1))
    with pytest.raises(ValueError, match="caracteres dañados"):
        state.parse_plan(json.dumps({"courses": [{**course, "name": chr(0xD800)}]}).encode())


def test_shared_plans_drop_the_least_used_and_respect_other_owners():
    plans = state.SharedPlans()
    for number in range(state.SHARED_PLANS):
        plans.add(f"p{number}", "texto", "ana")
    assert plans.get("p0") == "texto"
    plans.add("nuevo", "texto", "ana")
    assert plans.get("p0") and plans.get("p1") is None
    plans.add("nuevo", "texto", "luis")
    plans.release("nuevo", "ana")
    assert plans.get("nuevo") == "texto"
    plans.release("nuevo", "luis")
    assert plans.get("nuevo") is None


def test_cap_admits_courses_taken_together(graph):
    assert state.cap_bounds(graph)[0] == sum(graph.courses[code].credits for code in ("B", "C"))


def test_load_reaches_the_engine_and_is_explained_with_an_example():
    choices = state.Choices(credit_cap=21)
    assumptions = choices.assumptions()
    assert (assumptions.comfortable_credits, assumptions.load_effect) == (15, 0.05)
    # 0,1 / 0,9 · 1,05⁶ = 0,1489 y 0,1489 / 1,1489 = 0,1296.
    assert "En uno de 21, una materia con 10 % de probabilidad de reprobar pasa a 13 %." in state.load_rule(choices)
    # 0,5 / 0,5 · 2 = 2 y 2 / 3 = 0,667.
    doubled = state.Choices(credit_cap=16, default_failure=50, load_effect=100)
    assert "una materia con 50 % de probabilidad de reprobar pasa a 66,7 %." in state.load_rule(doubled)
    assert "10 % de probabilidad de reprobar pasa a 13 %" in state.load_rule(state.Choices(21, default_failure=0))
    assert "no influye en la probabilidad" in state.load_rule(state.Choices(21, load_effect=0))
    assert "no cambia tu riesgo" in state.load_rule(state.Choices(15))


def test_cap_says_where_it_comes_from(graph):
    graph.credit_cap = 10
    assert state.cap_origin(graph) == "10 es el que trae el plan; confirma en tu programa si es el oficial"
    graph.credit_cap = None
    assert state.cap_origin(graph) == "18 es un supuesto: el plan no dice cuántos se pueden matricular"
    assert state.cap_origin(state.load_plan(state.UTP)) == (
        "21 es lo que suma el semestre más cargado del plan, no un límite oficial de matrícula"
    )


def test_a_session_keeps_the_active_plan_and_the_last_three_without_touching_others(monkeypatch):
    shared = state.SharedPlans()
    shared.add("ajeno", "texto", "otra sesión")
    session = SimpleNamespace(own_plans={}, saved={}, owner=object(), plan_id=state.UTP, choices=state.Choices(21))
    monkeypatch.setattr(state, "_shared_plans", lambda: shared)
    monkeypatch.setattr(state.st, "session_state", session)
    opened = []
    for number in range(state.SHARED_PLANS + 6):
        state.add_plan({"courses": [_course(f"X{number}")]}, f"Archivo mi-nombre-{number}.json")
        opened.append(session.plan_id)
    assert list(session.own_plans) == opened[-4:] and session.plan_id == opened[-1]
    assert set(session.saved) <= {state.UTP, *opened[-4:]}
    assert [plan_id for plan_id in opened if shared.get(plan_id)] == opened[-4:]
    assert shared.get("ajeno") == "texto"
    assert "mi-nombre" not in repr(shared._plans)


def test_only_two_calculations_run_at_once(graph, monkeypatch):
    running, peaks, lock = [], [], threading.Lock()

    def slow(*_):
        with lock:
            running.append(1)
            peaks.append(len(running))
        time.sleep(0.05)
        with lock:
            running.pop()
        return ()

    monkeypatch.setattr(state, "compute_routes", slow)
    monkeypatch.setattr(state, "simulate_repeat", slow)
    calls = [threading.Thread(target=state._routes, args=("semáforo", state.Choices(n), graph)) for n in range(4)]
    calls += [threading.Thread(target=state._repeat, args=("semáforo", state.Choices(n), "A", graph, None)) for n in range(4)]
    for call in calls:
        call.start()
    for call in calls:
        call.join()
    assert len(peaks) == 8 and max(peaks) == 2


def test_foreign_text_never_becomes_a_link():
    joiner = "\N{WORD JOINER}"
    text = md("http://a.co HTTPS://b.co www.c.co yo@d.co [x](http://e.co)")
    assert text.count(joiner) == 5
    assert all(f"{start}{joiner}" in text.replace("\\", "") for start in ("http:", "HTTPS:", "www", "@"))
    assert "\\[x\\]\\(" in text


def test_a_failed_calculation_is_not_repeated(graph, monkeypatch):
    calls = []

    def fail(*_):
        calls.append(1)
        raise ValueError("sin ruta")

    monkeypatch.setattr(state, "compute_routes", fail)
    monkeypatch.setattr(state, "graph", lambda: graph)
    monkeypatch.setattr(state.st, "session_state", SimpleNamespace(plan_id="fallido", choices=state.Choices(9)))
    for _ in range(2):
        with pytest.raises(ValueError, match="sin ruta"):
            state.routes()
    assert len(calls) == 1


def test_an_uploaded_source_keeps_only_text():
    source = {"plan_page": "https://a.co", "notes": ["una", "dos"], "x": [{}, {}], "y": {"z": 1}}
    plan = state.parse_plan(json.dumps({"courses": [_course("A")], "source": source}).encode())
    assert plan["source"] == {"plan_page": "https://a.co", "notes": ["una", "dos"]}


def test_cap_origin_explains_a_cap_too_low_for_courses_taken_together(graph):
    graph.credit_cap = 2
    assert state.cap_origin(graph) == "El plan trae 2, pero hay materias que van juntas y suman 6"
