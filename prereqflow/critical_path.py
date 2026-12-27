"""Ruta crítica, holgura y simulación de reprobación del plan de estudios.

Calcula, sin límite de créditos, el semestre más temprano (ES) y más
tardío (LS) de cada curso respetando prerrequisitos, corequisitos (mismo
semestre) y la paridad de oferta (``Course.is_offered_in_semester``).
La holgura LS − ES = 0 marca las cadenas críticas.
"""

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .graph import PrereqGraph
from .models import Course

_NO_SEMESTER = (
    "No hay semestre compatible para {code}: algún corequisito es también "
    "prerrequisito (directo o indirecto) o los corequisitos no se ofrecen en "
    "un mismo semestre"
)


@dataclass
class CriticalPathReport:
    """Resultado del análisis de ruta crítica.

    Attributes:
        total_semesters: Semestres del plan usados para calcular LS.
        earliest: Semestre más temprano (ES) por curso.
        latest: Semestre más tardío (LS) que aún permite graduarse a tiempo.
        slack: Holgura LS − ES por curso (negativa = imposible a tiempo).
        chains: Cadenas críticas (holgura 0) en orden de prerrequisito.
    """
    total_semesters: int
    earliest: Dict[str, int]
    latest: Dict[str, int]
    slack: Dict[str, int]
    chains: List[List[str]]


@dataclass
class FailureImpact:
    """Efecto de reprobar un curso en un semestre dado.

    Attributes:
        original_graduation: Último semestre del plan original.
        graduation: Nuevo semestre de graduación más temprano.
        delayed: Curso → (semestre planeado, nuevo semestre) de los
            cursos que se desplazan, incluido el reprobado.
    """
    original_graduation: int
    graduation: int
    delayed: Dict[str, Tuple[int, int]]


def _offered(course: Course, semester: int, step: int, limit: int) -> int:
    for _ in range(limit):
        if course.is_offered_in_semester(semester):
            return semester
        semester += step
    raise ValueError(f"{course.code} no se ofrece en ningún semestre alcanzable")


def earliest_semesters(
    graph: PrereqGraph,
    completed: Iterable[str] = (),
    floors: Optional[Dict[str, int]] = None,
) -> Dict[str, int]:
    """Semestre más temprano de cada curso pendiente (ES).

    Relaja hasta un punto fijo: ES(c) ≥ ES(p) + 1 por cada prerrequisito
    pendiente p, ES(c) = ES(d) para cada corequisito pendiente d, y ES(c)
    se desplaza al siguiente semestre en que se ofrece. Los créditos
    mínimos y el tope de créditos no se consideran (cota inferior).

    Args:
        graph: Grafo acíclico de prerrequisitos.
        completed: Cursos ya aprobados (no se planifican).
        floors: Semestre mínimo por curso (por defecto 1).

    Returns:
        Mapeo curso pendiente → ES.

    Raises:
        ValueError: Si hay ciclos o corequisitos sin semestre común.

    Complejidad: O(V · (V + E)) en el peor caso.
    """
    if graph.detect_cycle():
        raise ValueError("The course graph contains a cycle")
    done = {code.strip().upper() for code in completed}
    floors = floors or {}
    order = [course.code for course in graph.topological_sort() if course.code not in done]
    es = {code: max(1, floors.get(code, 1)) for code in order}
    horizon = max(es.values(), default=1) + 2 * len(order) + 2
    changed = True
    while changed:
        changed = False
        for code in order:
            low = max(
                [es[code]]
                + [es[p] + 1 for p in graph.get_prerequisites(code) if p in es]
                + [es[d] for d in graph.get_co_requisites(code) if d in es]
            )
            low = _offered(graph.courses[code], low, 1, horizon)
            if low > horizon:
                raise ValueError(_NO_SEMESTER.format(code=code))
            if low != es[code]:
                es[code] = low
                changed = True
    return es


def _latest_semesters(graph: PrereqGraph, pending: List[str], total: int) -> Dict[str, int]:
    ls = {code: total for code in pending}
    floor = total - 2 * len(pending) - 2
    changed = True
    while changed:
        changed = False
        for code in reversed(pending):
            high = min(
                [ls[code]]
                + [ls[d] - 1 for d in graph.get_dependents(code) if d in ls]
                + [ls[k] for k in graph.get_co_requisites(code) if k in ls]
            )
            high = _offered(graph.courses[code], high, -1, total - floor)
            if high < floor:
                raise ValueError(_NO_SEMESTER.format(code=code))
            if high != ls[code]:
                ls[code] = high
                changed = True
    return ls


def _critical_chains(
    graph: PrereqGraph, earliest: Dict[str, int], slack: Dict[str, int]
) -> List[List[str]]:
    critical = {code for code, value in slack.items() if value == 0}

    def tight(prereq: str, course: str) -> bool:
        offering = graph.courses[course].is_offered_in_semester
        return not any(offering(s) for s in range(earliest[prereq] + 1, earliest[course]))

    successors = {
        code: sorted(d for d in graph.get_dependents(code) if d in critical and tight(code, d))
        for code in critical
    }
    has_predecessor = {d for nexts in successors.values() for d in nexts}
    chains: List[List[str]] = []

    def walk(path: List[str]) -> None:
        nexts = successors[path[-1]]
        if not nexts:
            chains.append(path)
        for nxt in nexts:
            walk(path + [nxt])

    for start in sorted(critical - has_predecessor, key=lambda c: (earliest[c], c)):
        walk([start])
    return chains


def critical_path(
    graph: PrereqGraph,
    total_semesters: Optional[int] = None,
    completed: Iterable[str] = (),
) -> CriticalPathReport:
    """Calcula ES, LS, holgura y cadenas críticas del plan.

    Args:
        graph: Grafo acíclico de prerrequisitos.
        total_semesters: Semestres disponibles para graduarse; por
            defecto el mayor ``Course.semester`` del plan (o el mayor ES
            si ningún curso tiene semestre asignado).
        completed: Cursos ya aprobados.

    Returns:
        CriticalPathReport con los valores por curso pendiente.
    """
    earliest = earliest_semesters(graph, completed)
    if total_semesters is None:
        planned = [c.semester for c in graph.courses.values() if c.semester]
        total_semesters = max(planned or list(earliest.values()) or [0])
    pending = sorted(earliest, key=lambda c: (earliest[c], c))
    latest = _latest_semesters(graph, pending, total_semesters)
    slack = {code: latest[code] - earliest[code] for code in pending}
    return CriticalPathReport(
        total_semesters=total_semesters,
        earliest=earliest,
        latest=latest,
        slack=slack,
        chains=_critical_chains(graph, earliest, slack),
    )


def simulate_failure(
    graph: PrereqGraph,
    course_code: str,
    semester: int,
    plan: Optional[Dict[str, int]] = None,
) -> FailureImpact:
    """Simula reprobar ``course_code`` en ``semester`` y propaga el retraso.

    Todo lo planeado hasta ``semester`` se considera aprobado salvo el
    curso reprobado y lo que depende de él. Ningún curso se adelanta: cada
    curso pendiente queda en max(semestre planeado, ES con el retraso),
    respetando oferta y corequisitos. No se aplica tope de créditos.

    Args:
        graph: Grafo acíclico de prerrequisitos.
        course_code: Curso reprobado.
        semester: Semestre en que se reprueba.
        plan: Curso → semestre planeado; por defecto ``Course.semester``
            (los cursos sin semestre toman su ES).

    Returns:
        FailureImpact con la nueva graduación y los cursos desplazados.
    """
    code = course_code.strip().upper()
    if code not in graph.courses:
        raise KeyError(f"Unknown course {course_code}")
    baseline = earliest_semesters(graph)
    baseline.update(plan or {c.code: c.semester for c in graph.courses.values() if c.semester})
    blocked = {code} | {c for c in graph.courses if code in graph.get_prerequisite_closure(c)}
    completed = {c for c, s in baseline.items() if s <= semester and c not in blocked}
    floors = {c: baseline[c] for c in graph.courses if c not in completed}
    floors[code] = max(floors[code], semester + 1)
    shifted = earliest_semesters(graph, completed, floors)
    delayed = {c: (baseline[c], s) for c, s in shifted.items() if s > baseline[c]}
    return FailureImpact(
        original_graduation=max(baseline.values()),
        graduation=max([baseline[c] for c in completed] + list(shifted.values())),
        delayed=delayed,
    )


def plan_slack(graph: PrereqGraph, plan: List[List[Course]]) -> Dict[str, int]:
    """Holgura de cada curso respecto a un plan concreto.

    Holgura = LS − semestre planeado, con LS calculado para graduarse en
    ``len(plan)`` semestres. Holgura 0 significa que reprobar el curso
    en su semestre planeado retrasa la graduación aun sin tope de
    créditos; con tope el retraso real puede ser mayor.

    Args:
        graph: Grafo acíclico de prerrequisitos.
        plan: Cursos por semestre (índice 0 = semestre 1); los cursos
            fuera del plan se consideran aprobados.

    Returns:
        Mapeo curso planeado → holgura (≥ 0 si el plan es válido).
    """
    planned = {course.code: index for index, semester in enumerate(plan, start=1) for course in semester}
    pending = sorted(planned, key=lambda code: (planned[code], code))
    latest = _latest_semesters(graph, pending, len(plan))
    return {code: latest[code] - planned[code] for code in pending}


def shifted_loads(plan: List[List[Course]], impact: FailureImpact) -> Dict[int, int]:
    """Créditos por semestre del plan tras mover los cursos de ``impact``.

    ``simulate_failure`` no aplica tope de créditos; comparar estas
    cargas con el tope muestra en qué semestres el retraso real podría
    ser mayor.

    Args:
        plan: Cursos por semestre (índice 0 = semestre 1).
        impact: Resultado de ``simulate_failure`` sobre ese plan.

    Returns:
        Semestre → créditos, incluidos los semestres nuevos al final.
    """
    loads = {index: sum(c.credits for c in semester) for index, semester in enumerate(plan, start=1)}
    credits = {course.code: course.credits for semester in plan for course in semester}
    for code, (old, new) in impact.delayed.items():
        moved = credits.get(code, 0)
        loads[old] = loads.get(old, 0) - moved
        loads[new] = loads.get(new, 0) + moved
    return loads
