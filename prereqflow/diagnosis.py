"""Diagnóstico de un plan de estudios para la institución que lo publica."""

import math
from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from .graph import PrereqGraph
from .routes import minimum_semesters, unit_label
from .simulation import MAX_SEMESTERS, Problem, build_problem, group_options

BOTTLENECK_SHARE = 0.10
MAX_BOTTLENECKS = 5
OVERLOAD_MARGIN = 1.10
SOURCED_STATUS = "syllabus_requisites"
STATUS_TEXT = {
    "no_official_requisite_source": "no tienen una fuente oficial de requisitos",
    "syllabus_requisite_unmappable": "tienen un requisito en su programa que no corresponde a ninguna materia del plan",
    "syllabus_without_requisites_field": "tienen un programa que no dice si exigen requisitos",
}


@dataclass(frozen=True)
class Finding:
    """Un hallazgo del plan de estudios.

    Attributes:
        kind: ``infeasible``, ``order``, ``overload``, ``bottleneck``,
            ``duration``, ``assumed`` o ``unsourced``.
        severity: ``error`` si el plan incumple sus propias reglas,
            ``warning`` si conviene revisarlo e ``info`` si solo informa.
        courses: Códigos implicados.
        message: Explicación con cifras.
    """
    kind: str
    severity: str
    courses: Tuple[str, ...]
    message: str


def diagnose(graph: PrereqGraph) -> List[Finding]:
    """Revisa el plan oficial completo, de lo más grave a lo informativo."""
    if not graph.courses:
        return []
    sources = _assumed(graph) + _unsourced(graph)
    cap = graph.credit_cap or sum(course.credits for course in graph.courses.values())
    try:
        problem = build_problem(graph, (), (), cap, {}, 0.0, True)
    except ValueError as error:
        return [Finding("infeasible", "error", (), str(error))] + sources
    if not problem.codes:
        return sources
    findings = _order(graph, problem) + _overload(graph, problem) + _bottlenecks(graph, problem)
    findings += _duration(graph, problem)
    rank = {"error": 0, "warning": 1, "info": 2}
    return sorted(findings + sources, key=lambda finding: rank[finding.severity])


def _name(graph: PrereqGraph, code: str) -> str:
    return f"{unit_label(graph, code)} ({code})" if code in graph.courses else unit_label(graph, code)


def _decimal(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0").replace(".", ",")


def _loads(problem: Problem) -> Dict[int, int]:
    loads: Counter = Counter()
    for semester, credits in zip(problem.suggested, problem.credits):
        if semester:
            loads[semester] += credits
    return dict(sorted(loads.items()))


def _order(graph: PrereqGraph, problem: Problem) -> List[Finding]:
    findings = []
    loads = _loads(problem)

    def add(units: Iterable[int], message: str) -> None:
        findings.append(Finding("order", "error", tuple(problem.codes[c] for c in units), message))

    for unit, semester in enumerate(problem.suggested):
        if not semester:
            continue
        name = _name(graph, problem.codes[unit])
        for p in problem.prerequisites[unit]:
            if problem.suggested[p] >= semester:
                add((unit, p), (
                    f"{name} está en el semestre {semester}, pero exige aprobar antes "
                    f"{_name(graph, problem.codes[p])}, que el plan pone en el {problem.suggested[p]}."
                ))
        if not problem.offered[unit][semester % 2]:
            add((unit,), (
                f"{name} está en el semestre {semester}, pero solo se ofrece en los "
                f"{'pares' if semester % 2 else 'impares'}."
            ))
        before = sum(credits for number, credits in loads.items() if number < semester)
        if before < problem.minimum_credits[unit]:
            add((unit,), (
                f"{name} exige {problem.minimum_credits[unit]} créditos aprobados, pero quien sigue el plan "
                f"llega al semestre {semester} con {before}."
            ))
    for group in problem.groups:
        placed = sorted({problem.suggested[c] for c in group if problem.suggested[c]})
        if len(placed) > 1:
            names = " y ".join(_name(graph, problem.codes[c]) for c in group)
            add(group, f"{names} deben cursarse juntas, pero el plan las pone en los semestres {' y '.join(map(str, placed))}.")
    return findings


def _overload(graph: PrereqGraph, problem: Problem) -> List[Finding]:
    loads = _loads(problem)
    findings = []
    average = sum(loads.values()) / len(loads) if loads else 0
    for semester, credits in loads.items():
        codes = tuple(problem.codes[c] for c, number in enumerate(problem.suggested) if number == semester)
        if graph.credit_cap and credits > graph.credit_cap:
            findings.append(Finding("overload", "error", codes, (
                f"El semestre {semester} suma {credits} créditos y el tope del plan es {graph.credit_cap}: "
                "nadie puede cursarlo completo."
            )))
        elif credits > OVERLOAD_MARGIN * average:
            findings.append(Finding("overload", "warning", codes, (
                f"El semestre {semester} suma {credits} créditos, {_decimal(credits - average)} más que el "
                f"promedio del plan ({_decimal(average)})."
            )))
    return findings


def _bottlenecks(graph: PrereqGraph, problem: Problem) -> List[Finding]:
    total = sum(problem.credits)
    opened = [sum(problem.credits[j] for j in items) for items in problem.opens]
    ranked = sorted(range(len(opened)), key=lambda c: (-opened[c], problem.codes[c]))
    return [
        Finding("bottleneck", "warning", (problem.codes[c],), (
            f"{_name(graph, problem.codes[c])} abre {len(problem.opens[c])} materias que suman {opened[c]} "
            f"créditos, el {opened[c] / total:.0%} del plan."
        ).replace("%", " %"))
        for c in ranked[:MAX_BOTTLENECKS] if opened[c] >= BOTTLENECK_SHARE * total and len(problem.opens[c]) > 1
    ]


def _duration(graph: PrereqGraph, problem: Problem) -> List[Finding]:
    chain: List[int] = []
    options = list(range(len(problem.codes)))
    while options:
        chain.append(max(options, key=lambda c: (problem.tail[c], -c)))
        # Un correquisito alarga la cadena sin ser requisito: se sigue por cualquiera del mismo grupo.
        together = next(group for group in problem.groups if chain[-1] in group)
        options = [
            j for j in range(len(problem.codes))
            if any(c in problem.prerequisites[j] for c in together)
        ]
    codes = tuple(problem.codes[c] for c in chain)
    path = " → ".join(_name(graph, code) for code in codes)
    message = f"La cadena de requisitos más larga ocupa {len(chain)} semestres: {path}."
    cap = graph.credit_cap or max(_loads(problem).values(), default=0)
    if cap >= max(sum(problem.credits[c] for c in group) for group in problem.groups):
        total = sum(problem.credits)
        by_credits = math.ceil(total / cap)
        if by_credits > len(chain):
            limit = "Lo que alarga la carrera es el cupo de créditos, no los requisitos."
        elif by_credits < len(chain):
            limit = "Lo que alarga la carrera son los requisitos, no el cupo de créditos."
        else:
            limit = "Los requisitos y el cupo de créditos pesan igual."
        try:
            shortest = f"como mínimo {minimum_semesters(problem, cap)} semestres"
        except ValueError:
            shortest = f"más de {MAX_SEMESTERS} semestres"
        message = (
            f"Terminar toma {shortest}. Los {total} créditos, a "
            f"{cap} por semestre, piden {by_credits}. {message} {limit}"
        )
    return [Finding("duration", "info", codes, message)]


def _assumed(graph: PrereqGraph) -> List[Finding]:
    findings = [
        Finding("assumed", "info", (course, prereq), (
            f"Es un supuesto, no un dato oficial, que {_name(graph, course)} exija {_name(graph, prereq)}."
        ))
        for course, prereq in sorted(graph.assumed_prerequisites)
    ]
    for name, rule in sorted(graph.elective_groups.items()):
        if rule.assumed:
            members = tuple(group_options(graph, name))
            findings.append(Finding("assumed", "info", members, (
                f"Es un supuesto que de «{name}» se elijan {rule.required} de {len(members)} materias."
            )))
    return findings


def _unsourced(graph: PrereqGraph) -> List[Finding]:
    status = {code: graph.courses[code].metadata.get("requisite_status") for code in sorted(graph.courses)}
    if not any(status.values()):
        return [Finding("unsourced", "warning", tuple(status), (
            f"Ninguna de las {len(status)} materias indica de qué documento salen sus requisitos."
        ))]
    findings = []
    for value in sorted({str(v) for v in status.values() if v != SOURCED_STATUS}):
        codes = tuple(code for code, v in status.items() if str(v) == value)
        text = STATUS_TEXT.get(value, "no indican de qué documento salen sus requisitos")
        findings.append(Finding("unsourced", "warning", codes, f"{len(codes)} de {len(status)} materias {text}."))
    return findings
