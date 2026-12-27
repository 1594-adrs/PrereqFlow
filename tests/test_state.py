import json
from types import SimpleNamespace

import pytest

from prereqflow import state
from prereqflow.graph import PrereqGraph
from prereqflow.routes import compute_routes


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
    )
    assert state.read_choices(graph, state.write_choices(graph, choices)) == choices


def test_default_choices_leave_the_url_clean(graph):
    assert state.write_choices(graph, state.read_choices(graph, {})) == {}


def test_url_is_not_trusted(graph):
    choices = state.read_choices(graph, {
        "a": ["A", "A", "NOPE", "<script>"], "e": ["A", "E1", "NOPE"], "t": ["-5"], "r": ["root"],
        "p": ["9999999999999999999999"], "f": ["B:200", "B", "X:10", ":", "C:abc", "Libre#9:50"], "w": ["1"], "n": ["7"],
    })
    assert choices == state.Choices(
        credit_cap=9, completed=("A",), electives=("E1",), failure=(("B", 95),), weeks=12,
    )
    assert state.read_choices(graph, {"t": ["999"], "p": ["²"]}).credit_cap == 40


def test_default_cap_admits_the_largest_course(graph):
    graph.credit_cap = 2
    assert state.default_cap(graph) == 4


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
