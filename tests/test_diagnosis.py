from pathlib import Path

import pytest

from prereqflow.diagnosis import diagnose
from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.models import Course, ElectiveRule

ROOT = Path(__file__).resolve().parent.parent


def plan(*courses, prerequisites=(), cap=None):
    graph = PrereqGraph()
    for code, credits, semester, *extra in courses:
        graph.add_course(Course(code=code, name=f"Materia {code}", credits=credits, semester=semester, **(extra[0] if extra else {})))
    for course, prereq in prerequisites:
        graph.add_prerequisite(course, prereq)
    graph.credit_cap = cap
    return graph


def messages(graph, kind):
    return [finding.message for finding in diagnose(graph) if finding.kind == kind]


def test_utp_findings_carry_figures():
    findings = diagnose(load_graph_from_json(ROOT / "data" / "utp_sistemas.json"))
    text = {kind: [f.message for f in findings if f.kind == kind] for kind in {f.kind for f in findings}}
    assert text["bottleneck"][0] == "Programación I (IS105) abre 16 materias que suman 55 créditos, el 30 % del plan."
    assert text["overload"] == ["El semestre 5 suma 21 créditos, 2,6 más que el promedio del plan (18,4)."]
    assert "como mínimo 9 semestres. Los 184 créditos, a 21 por semestre, piden 9." in text["duration"][0]
    assert "ocupa 8 semestres: Programación I (IS105) → " in text["duration"][0]
    assert text["duration"][0].endswith("el cupo de créditos, no los requisitos.")
    assert "29 de 81 materias no tienen una fuente oficial de requisitos." in text["unsourced"]
    assert "Es un supuesto que de «Electiva A1 (Base)» se elijan 2 de 6 materias." in text["assumed"]
    assert any("Proyecto de Grado II (IS066) exija Proyecto de Grado I (IS962)" in m for m in text["assumed"])
    assert [f.courses for f in findings if f.kind == "order"] == [("IS962", "IS873")]


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.json")), ids=lambda p: p.stem)
def test_every_example_can_be_diagnosed(path):
    findings = diagnose(load_graph_from_json(path))
    ranks = [("error", "warning", "info").index(finding.severity) for finding in findings]
    assert ranks == sorted(ranks)
    assert len([f for f in findings if f.kind == "duration"]) == 1


def test_order_reports_each_broken_rule():
    graph = plan(
        ("A", 3, 2), ("B", 3, 2), ("C", 3, 2, {"semester_offered": "odd"}), ("D", 3, 1, {"min_completed_credits": 5}),
        ("E", 3, 3), prerequisites=[("B", "A")],
    )
    graph.add_co_requisite("C", "E")
    assert sorted(messages(graph, "order")) == sorted([
        "Materia D (D) exige 5 créditos aprobados, pero quien sigue el plan llega al semestre 1 con 0.",
        "Materia B (B) está en el semestre 2, pero exige aprobar antes Materia A (A), que el plan pone en el 2.",
        "Materia C (C) está en el semestre 2, pero solo se ofrece en los impares.",
        "Materia C (C) y Materia E (E) deben cursarse juntas, pero el plan las pone en los semestres 2 y 3.",
    ])


def test_overload_distinguishes_the_cap_from_the_average():
    graph = plan(("A", 9, 1), ("B", 3, 2), ("C", 6, 3), cap=9)
    assert messages(graph, "overload") == ["El semestre 1 suma 9 créditos, 3 más que el promedio del plan (6)."]
    graph = plan(("A", 5, 1), ("B", 5, 1), ("C", 6, 2), cap=8)
    (finding,) = [f for f in diagnose(graph) if f.kind == "overload"]
    assert finding.severity == "error" and "suma 10 créditos y el tope del plan es 8" in finding.message


def test_duration_says_what_limits_the_degree():
    chain = plan(("A", 3, 1), ("B", 3, 2), ("C", 3, 3), prerequisites=[("B", "A"), ("C", "B")], cap=9)
    assert messages(chain, "duration")[0].endswith("son los requisitos, no el cupo de créditos.")
    tight = plan(("A", 3, 1), ("B", 3, 2), cap=3)
    assert messages(tight, "duration")[0].endswith("el cupo de créditos, no los requisitos.")


def test_impossible_plan_is_a_finding_and_not_a_crash():
    graph = plan(("A", 9, 1), cap=6)
    assert [(f.kind, f.severity) for f in diagnose(graph)][0] == ("infeasible", "error")
    assert diagnose(PrereqGraph()) == []


def test_only_optional_courses_leave_source_findings():
    graph = plan(("A", 3, 1, {"required": False}))
    assert {f.kind for f in diagnose(graph)} == {"unsourced"}


def test_mandatory_course_inside_a_group_is_not_an_option():
    elective = {"required": False, "elective_group": "Libre"}
    graph = plan(("A", 3, 1, {"elective_group": "Libre"}), ("E", 3, 1, elective), ("F", 3, 1, elective))
    graph.elective_groups = {"Libre": ElectiveRule(1, assumed=True)}
    (finding,) = [f for f in diagnose(graph) if f.kind == "assumed"]
    assert finding.courses == ("E", "F")
    assert finding.message == "Es un supuesto que de «Libre» se elijan 1 de 2 materias."


def test_official_elective_rule_is_not_reported_as_assumed():
    graph = plan(("A", 3, 1), ("E", 3, 1, {"required": False, "elective_group": "Libre"}))
    graph.elective_groups = {"Libre": ElectiveRule(1)}
    assert messages(graph, "assumed") == []


def test_a_plan_past_the_horizon_is_described_and_not_computed():
    graph = plan(*[(f"C{i}", 1, None) for i in range(101)], cap=1)
    assert "Terminar toma más de 100 semestres." in messages(graph, "duration")[0]
