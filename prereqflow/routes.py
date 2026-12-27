"""Tres rutas de carrera comparables: la más rápida, la equilibrada y la más segura.

Se generan muchas rutas válidas, se simula cuándo se gradúa quien las
sigue y se descartan las que otra mejora en todo (frente de Pareto) según
semestres (S), grado medio simulado (G), créditos del semestre más cargado
(C) y peligro del semestre más expuesto (P). El peligro de un semestre son
los créditos que se espera repetir en él: Σ p · créditos.

La carga no altera p: una ruta más ligera no adelanta el grado. Lo que
ofrece es semestres más limpios y un plazo más fácil de cumplir.
"""

import math
import random
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple

import numpy as np

from .graph import PrereqGraph
from .simulation import OTHER_ELECTIVES, Problem, build_problem, draw_attempts, simulate

CREDIT_HOURS = 48
CREDIT_HOURS_SOURCE = (
    "Decreto 1330 de 2019, artículo 2.5.3.2.4.1 del Decreto 1075 de 2015: un crédito equivale a "
    "48 horas de trabajo académico por periodo. "
    "https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=98270"
)
ASSUMED_WEEKS_PER_TERM = 16
MAX_EXTRA_SEMESTERS = 2
MIN_LAST_LOAD = 0.25
RANDOM_ORDERS = 100
SCREENING_SHARE = 16
DELAY_SHARE = 10
FINISH_TOLERANCE = 0.1
DEMAND_TOLERANCE = 0.1
MAX_KEY_COURSES = 3
MIN_DELAY_SHOWN = 0.1


@dataclass(frozen=True)
class Assumptions:
    """Supuestos del plan; ninguno es un dato medido.

    Attributes:
        default_failure: Probabilidad de reprobar si el estudiante no la edita.
        failure: Probabilidad por código, editada por el estudiante.
        weekly_hours_per_credit: Horas semanales de trabajo por crédito:
            las 48 de la norma entre un periodo supuesto de 16 semanas.
    """
    default_failure: float = 0.10
    failure: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    weekly_hours_per_credit: float = CREDIT_HOURS / ASSUMED_WEEKS_PER_TERM


@dataclass(frozen=True)
class KeyCourse:
    code: str
    reasons: Tuple[str, ...]
    opens_courses: int
    opens_credits: int
    delay: float
    failure: float


@dataclass(frozen=True)
class SemesterPlan:
    number: int
    courses: Tuple[str, ...]
    credits: int
    weekly_hours: float
    expected_repeated_credits: float
    clean_probability: float
    key_courses: Tuple[KeyCourse, ...]


@dataclass(frozen=True)
class Route:
    id: str
    semesters: Tuple[SemesterPlan, ...]
    minimum_semesters: int
    proven_minimum: bool
    graduation: Mapping[int, float]
    median_semesters: int
    likely_semesters: int
    on_plan_probability: float
    peak_weekly_hours: float
    credit_cap: int


@dataclass(frozen=True)
class _Candidate:
    planned: Tuple[int, ...]
    semesters: int
    peak_credits: int
    peak_danger: float
    finish: float
    on_plan: float

    def goals(self) -> Tuple[float, ...]:
        return self.semesters, self.finish, self.peak_credits, self.peak_danger


def minimum_semesters(problem: Problem, credit_cap: int) -> int:
    """Cota inferior demostrada de semestres, sin importar qué electivas se elijan.

    Es el menor T en que cada unidad cabe entre su semestre más temprano y
    el más tardío, y en que lo que está obligado a cursarse en cada
    intervalo de semestres (también solo lo impar o solo lo par) no supera
    su cupo de créditos. Los cupos de electiva cuentan con su opción más
    liviana y sin requisitos.
    """
    groups = [[c for c in group if c not in problem.slots] for group in problem.groups]
    groups = [group for group in groups if group]
    owner = {c: g for g, group in enumerate(groups) for c in group}
    before = [sorted({owner[p] for c in group for p in problem.prerequisites[c] if p in owner}) for group in groups]
    terms = [tuple(all(problem.offered[c][t] for c in group) for t in (0, 1)) for group in groups]
    load = [sum(problem.credits[c] for c in group) for group in groups]
    slots = sum(problem.slots.values())
    earliest: List[int] = []
    for g, group in enumerate(groups):
        missing = max(problem.minimum_credits[c] for c in group) - problem.earned
        start = max([1 + math.ceil(max(missing, 0) / credit_cap)] + [earliest[p] + 1 for p in before[g]])
        earliest.append(start if terms[g][start % 2] else start + 1)
    total = max([math.ceil((sum(load) + slots) / credit_cap)] + earliest)
    while True:
        latest = [total] * len(groups)
        for g in reversed(range(len(groups))):
            if not terms[g][latest[g] % 2]:
                latest[g] -= 1
            for p in before[g]:
                latest[p] = min(latest[p], latest[g] - 1)
        if all(a <= b for a, b in zip(earliest, latest)) and _fits(earliest, latest, load, terms, credit_cap, total):
            return total
        total += 1


def _fits(earliest, latest, load, terms, credit_cap: int, total: int) -> bool:
    for kinds, usable in (((0, 1), {0, 1}), ((0,), {0}), ((1,), {1})):
        forced = np.zeros((total + 2, total + 2), dtype=int)
        for start, end, credits, offered in zip(earliest, latest, load, terms):
            if all(offered[t] is (t in usable) for t in (0, 1)) or len(kinds) == 2:
                forced[start, end] += credits
        inside = forced[::-1].cumsum(axis=0)[::-1].cumsum(axis=1)
        for start in range(1, total + 1):
            slots = 0
            for end in range(start, total + 1):
                slots += end % 2 in usable
                if inside[start, end] > credit_cap * slots:
                    return False
    return True


def _schedule(problem: Problem, order: Sequence[int], credit_cap: int, danger_cap: float) -> Tuple[int, ...]:
    """Ubica cada grupo en el primer semestre donde cabe, en el orden dado."""
    planned = [0] * len(problem.codes)
    credits = [sum(problem.credits[c] for c in group) for group in problem.groups]
    danger = [sum(problem.credits[c] * problem.failure[c] for c in group) for group in problem.groups]
    earned, semester, idle = problem.earned, 0, 0
    pending = list(order)
    while pending:
        semester += 1
        load, exposed, waiting = 0, 0.0, []
        for g in pending:
            group = problem.groups[g]
            if (
                load + credits[g] <= credit_cap
                and (load == 0 or exposed + danger[g] <= danger_cap)
                and all(
                    problem.offered[c][semester % 2]
                    and earned >= problem.minimum_credits[c]
                    and all(0 < planned[p] < semester for p in problem.prerequisites[c])
                    for c in group
                )
            ):
                load += credits[g]
                exposed += danger[g]
                for c in group:
                    planned[c] = semester
            else:
                waiting.append(g)
        idle = idle + 1 if len(waiting) == len(pending) else 0
        if idle == 2:
            names = ", ".join(problem.codes[c] for g in waiting[:4] for c in problem.groups[g])
            raise ValueError(
                f"No hay forma de llegar a {names}: exigen más créditos aprobados de los que puedes reunir antes."
                + (OTHER_ELECTIVES if problem.slots else "")
            )
        earned += load
        pending = waiting
    return tuple(planned)


def _orders(problem: Problem) -> List[List[int]]:
    """Prioridades: cadena más larga, más créditos abiertos, plan oficial y materias grandes primero."""
    groups = range(len(problem.groups))
    credits = [sum(problem.credits[c] for c in group) for group in problem.groups]
    opened = [max(sum(problem.credits[j] for j in problem.opens[c]) for c in group) for group in problem.groups]
    suggested = [min(problem.suggested[c] or math.inf for c in group) for group in problem.groups]
    rank = {g: position for position, g in enumerate(problem.priority)}
    return [
        list(problem.priority),
        sorted(groups, key=lambda g: (-opened[g] - credits[g], rank[g])),
        sorted(groups, key=lambda g: (suggested[g], rank[g])),
        sorted(groups, key=lambda g: (-credits[g], rank[g])),
    ]


def _candidates(problem: Problem, credit_cap: int, minimum: int, attempts: np.ndarray) -> List[_Candidate]:
    """Rutas no dominadas.

    Una ruta más larga que la mínima debe llevar en su último semestre al
    menos un cuarto de su carga máxima: alargar la carrera por una materia
    suelta mejora la probabilidad de cumplir, pero no le sirve a nadie.
    """
    credits = np.array(problem.credits)
    danger = credits * np.array(problem.failure)
    orders = _orders(problem)
    found = {_schedule(problem, order, credit_cap, math.inf) for order in orders}
    generator = random.Random(0)
    for _ in range(RANDOM_ORDERS):
        if min(max(planned) for planned in found) == minimum:
            break
        noise = {g: problem.tail[problem.groups[g][0]] + 2 * generator.random() for g in problem.priority}
        order = sorted(problem.priority, key=lambda g: -noise[g] - sum(credits[c] for c in problem.groups[g]) / 6)
        found.add(_schedule(problem, order, credit_cap, math.inf))
    fastest = min(max(planned) for planned in found)
    longest = fastest + min(MAX_EXTRA_SEMESTERS, math.ceil(fastest / 4))
    largest = max(int(credits[list(group)].sum()) for group in problem.groups)
    for cap in range(max(largest, math.ceil(credits.sum() / longest)), credit_cap + 1):
        for semesters in (None, *range(fastest, longest + 1)):
            danger_cap = math.inf if semesters is None else 1.1 * danger.sum() / semesters
            found |= {_schedule(problem, order, cap, danger_cap) for order in orders}
    by_semester = {planned: np.bincount(planned, credits) for planned in sorted(found) if max(planned) <= longest}
    plans = [
        planned for planned, load in by_semester.items()
        if max(planned) == fastest or load[-1] >= MIN_LAST_LOAD * load.max()
    ]
    lengths = [max(planned) for planned in plans]
    loads = [int(by_semester[planned].max()) for planned in plans]
    exposed = [float(np.bincount(planned, danger).max()) for planned in plans]
    runs = attempts.shape[1]
    finish = simulate(
        problem,
        np.repeat(np.array(plans).T, runs, axis=1),
        np.tile(attempts, len(plans)),
        credit_cap,
        np.repeat(loads, runs),
    ).reshape(len(plans), runs)
    on_plan = (finish <= np.array(lengths)[:, None]).mean(axis=1)
    found_goals = zip(plans, lengths, loads, exposed, finish.mean(axis=1).tolist(), on_plan.tolist())
    candidates = [_Candidate(*values) for values in found_goals]
    return [
        candidate for candidate in candidates
        if not any(
            other.goals() != candidate.goals() and all(a <= b for a, b in zip(other.goals(), candidate.goals()))
            for other in candidates
        )
    ]


def _fast(front: List[_Candidate]) -> _Candidate:
    """Menor S; entre las que se gradúan a menos de 0,1 semestres de la mejor G, menor P y luego menor C.

    La tolerancia evita que el ruido de la simulación decida el desempate.
    """
    shortest = min(c.semesters for c in front)
    tied = [c for c in front if c.semesters == shortest]
    soonest = min(c.finish for c in tied)
    return min(
        (c for c in tied if c.finish <= soonest + FINISH_TOLERANCE),
        key=lambda c: (c.peak_danger, c.peak_credits, c.finish, c.planned),
    )


def _safe(front: List[_Candidate], problem: Problem) -> _Candidate:
    """Mayor probabilidad de cumplir el plazo entre las de semestre más exigente casi mínimo.

    Exigencia E = (C / créditos totales + P / peligro total) / 2: la parte
    del plan y del peligro que cae en el peor semestre. Se admiten rutas con
    E ≤ 1,1 · mín E, porque apurar el último crédito de carga deja la ruta
    sin margen para absorber un fallo.
    """
    credits = sum(problem.credits)
    danger = sum(c * p for c, p in zip(problem.credits, problem.failure)) or 1.0

    def demand(c: _Candidate) -> float:
        return (c.peak_credits / credits + c.peak_danger / danger) / 2

    limit = (1 + DEMAND_TOLERANCE) * min(demand(c) for c in front)
    return min(
        (c for c in front if demand(c) <= limit),
        key=lambda c: (-c.on_plan, demand(c), c.finish, c.planned),
    )


def _balanced(front: List[_Candidate]) -> _Candidate:
    """Menor distancia al ideal (la mejor G, C y P del frente a la vez).

    Con cada meta llevada a [0, 1] entre su mejor y su peor valor,
    d² = g² + (c² + p²) / 2: la velocidad pesa la mitad y la otra mitad se
    reparte entre carga y peligro, que suelen moverse juntos. Usa G y no S
    porque mide cuándo se termina de verdad.
    """
    goals = np.array([[c.finish, c.peak_credits, c.peak_danger] for c in front])
    low, spread = goals.min(axis=0), np.ptp(goals, axis=0)
    scaled = (goals - low) / np.where(spread > 0, spread, 1)
    distance = scaled[:, 0] ** 2 + (scaled[:, 1] ** 2 + scaled[:, 2] ** 2) / 2
    return min(zip(distance.round(9).tolist(), front), key=lambda item: (item[0], item[1].planned))[1]


def unit_label(graph: PrereqGraph, code: str) -> str:
    """Nombre legible de una materia o de un cupo de electiva ``GRUPO#n``."""
    if code in graph.courses:
        return graph.courses[code].name
    group, _, number = code.rpartition("#")
    if group not in graph.elective_groups:
        return code
    return group if graph.elective_groups[group].required == 1 else f"{group}, cupo {number}"


def _number(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _key_courses(
    graph: PrereqGraph, problem: Problem, units: Sequence[int], delays: Sequence[float], assumptions: Assumptions
) -> Tuple[KeyCourse, ...]:
    """Materias que destacan dentro de su semestre, de 0 a 3.

    Puntaje = necesidad + peligro. La necesidad es la media de los créditos
    que abre y del retraso esperado del grado si se repite; el peligro es
    p · créditos. Cada parte se mide contra el máximo de toda la carrera
    pendiente. Destaca la que supera la media de su semestre en más de media
    desviación estándar y de una décima, y además abre materias, atrasa el
    grado o tiene un riesgo que el estudiante subió: valer muchos créditos no
    basta. Un cupo sin elegir no destaca porque se puede cambiar por otro.
    """
    if not units:
        return ()
    credits = np.array(problem.credits)
    opened = np.array([sum(problem.credits[j] for j in items) for items in problem.opens])
    parts = np.array([opened, np.maximum(delays, 0), credits * np.array(problem.failure)], dtype=float)
    parts /= np.maximum(parts.max(axis=1, keepdims=True), 1e-9)
    parts = parts[:, list(units)]
    score = (parts[0] + parts[1]) / 2 + parts[2]
    limit = score.mean() + max(score.std() / 2, 0.1)
    stands_out = parts > parts.mean(axis=1, keepdims=True)
    total = int(credits[list(units)].sum())
    result = []
    for position in sorted(range(len(units)), key=lambda i: (-score[i], units[i])):
        unit = units[position]
        if score[position] <= limit or len(result) == MAX_KEY_COURSES:
            break
        rate = problem.failure[unit]
        reasons = []
        if stands_out[0][position]:
            reasons.append(_opens_reason(graph, problem, unit))
        if stands_out[1][position] and delays[unit] >= MIN_DELAY_SHOWN:
            reasons.append(f"Si la repites, tu grado se corre {_number(delays[unit])} semestres en promedio.")
        if stands_out[2][position] and rate > assumptions.default_failure:
            reasons.append(f"Le pusiste {rate:.0%} de probabilidad de reprobarla.".replace("%", " %"))
        if not reasons or unit in problem.slots:
            continue
        if stands_out[2][position]:
            reasons.append(f"Pesa {credits[unit]} de los {total} créditos del semestre.")
        result.append(KeyCourse(
            code=problem.codes[unit],
            reasons=tuple(reasons),
            opens_courses=len(problem.opens[unit]),
            opens_credits=int(opened[unit]),
            delay=max(0.0, float(delays[unit])),
            failure=rate,
        ))
    return tuple(result)


def _opens_reason(graph: PrereqGraph, problem: Problem, unit: int) -> str:
    following = [j for j in problem.opens[unit] if unit in problem.prerequisites[j]]
    following.sort(key=lambda j: (-len(problem.opens[j]), problem.codes[j]))
    names = " y ".join(unit_label(graph, problem.codes[j]) for j in following[:2])
    count = len(problem.opens[unit])
    return f"Abre {names}." if count <= 2 and count == len(following) else f"Abre {count} materias, empezando por {names}."


def _delays(
    problem: Problem, planned: np.ndarray, attempts: np.ndarray, credit_cap: int, route_cap: int
) -> List[float]:
    """Semestres que se corre el grado, en promedio, con un fallo más en cada materia.

    Los cupos sin elegir quedan en 0: no se calculan.
    """
    courses = [unit for unit in range(len(problem.codes)) if unit not in problem.slots]
    delays = [0.0] * len(problem.codes)
    if not courses:
        return delays
    # shortcut: entre materias empatadas en prioridad, la última por código carga con más retraso; repartirlo si D pasa de orientativo a decisivo
    finish = simulate(problem, planned, attempts, credit_cap, np.array(route_cap), fail_again=courses)
    means = finish.mean(axis=1)
    for unit, mean in zip(courses, means[1:]):
        delays[unit] = float(mean - means[0])
    return delays


def _route(
    graph: PrereqGraph,
    problem: Problem,
    route_id: str,
    placement: Sequence[Sequence[int]],
    planned: np.ndarray,
    attempts: np.ndarray,
    credit_cap: int,
    route_cap: int,
    assumptions: Assumptions,
) -> Route:
    finish = simulate(problem, planned, attempts, credit_cap, np.array(route_cap))
    sample = attempts[:, :max(1, attempts.shape[1] // DELAY_SHARE)]
    delays = _delays(problem, planned, sample, credit_cap, route_cap)
    counts = np.bincount(finish)
    reached = counts.cumsum() / len(finish)
    minimum = minimum_semesters(problem, credit_cap)
    semesters = []
    for number, units in enumerate(placement, start=1):
        credits = sum(problem.credits[c] for c in units)
        semesters.append(SemesterPlan(
            number=number,
            courses=tuple(problem.codes[c] for c in units),
            credits=credits,
            weekly_hours=credits * assumptions.weekly_hours_per_credit,
            expected_repeated_credits=sum(problem.credits[c] * problem.failure[c] for c in units),
            clean_probability=math.prod(1 - problem.failure[c] for c in units),
            key_courses=_key_courses(graph, problem, units, delays, assumptions),
        ))
    return Route(
        id=route_id,
        semesters=tuple(semesters),
        minimum_semesters=minimum,
        proven_minimum=len(semesters) == minimum,
        graduation=MappingProxyType({t: float(n / len(finish)) for t, n in enumerate(counts) if n}),
        median_semesters=int(np.searchsorted(reached, 0.5)),
        likely_semesters=int(np.searchsorted(reached, 0.9)),
        on_plan_probability=float(reached[min(len(semesters), len(reached) - 1)]),
        peak_weekly_hours=max((s.weekly_hours for s in semesters), default=0.0),
        credit_cap=route_cap,
    )


def compute_routes(
    graph: PrereqGraph,
    completed: Iterable[str] = (),
    chosen_electives: Iterable[str] = (),
    credit_cap: int = 18,
    assumptions: Assumptions = Assumptions(),
    next_term_is_odd: bool = True,
    runs: int = 2401,
) -> Tuple[Route, ...]:
    """Rutas ``fast``, ``balanced`` y ``safe``, en ese orden.

    Dos rutas coinciden cuando sus ``semesters`` son iguales. Ninguna tarda
    más de 2 semestres sobre la más rápida, ni más de una cuarta parte.

    Args:
        graph: Plan de estudios.
        completed: Materias aprobadas.
        chosen_electives: Electivas ya decididas; el resto son cupos.
        credit_cap: Tope de créditos por semestre del estudiante.
        assumptions: Supuestos de reprobación y de horas por crédito.
        next_term_is_odd: Si el próximo semestre es el primero del año.
        runs: Estudiantes simulados; 2.401 dan ±2 puntos al 95 %.

    Raises:
        ValueError: Si no hay ninguna ruta posible; el mensaje dice qué cambiar.
    """
    problem = build_problem(
        graph, completed, chosen_electives, credit_cap,
        assumptions.failure, assumptions.default_failure, next_term_is_odd,
    )
    attempts = draw_attempts(problem, runs)
    if not problem.codes:
        empty = np.zeros((0, 1), dtype=np.int16)
        return tuple(
            _route(graph, problem, name, (), empty, attempts, credit_cap, 0, assumptions)
            for name in ("fast", "balanced", "safe")
        )
    minimum = minimum_semesters(problem, credit_cap)
    front = _candidates(problem, credit_cap, minimum, attempts[:, :max(1, runs // SCREENING_SHARE)])
    chosen = {"fast": _fast(front), "balanced": _balanced(front), "safe": _safe(front, problem)}
    built: Dict[Tuple[int, ...], Route] = {}
    for name, candidate in chosen.items():
        if candidate.planned not in built:
            placement = [
                [c for c, semester in enumerate(candidate.planned) if semester == number]
                for number in range(1, candidate.semesters + 1)
            ]
            built[candidate.planned] = _route(
                graph, problem, name, placement, np.array(candidate.planned)[:, None],
                attempts, credit_cap, candidate.peak_credits, assumptions,
            )
    return tuple(replace(built[candidate.planned], id=name) for name, candidate in chosen.items())


def simulate_repeat(
    graph: PrereqGraph,
    route: Route,
    code: str,
    completed: Iterable[str] = (),
    chosen_electives: Iterable[str] = (),
    credit_cap: int = 18,
    assumptions: Assumptions = Assumptions(),
    next_term_is_odd: bool = True,
    runs: int = 2401,
) -> Route:
    """La misma ruta replanificada, con tope, si ``code`` se reprueba una vez.

    La materia aparece en el semestre en que se reprueba y en el que se
    repite. Los demás argumentos deben ser los que generaron la ruta.

    Raises:
        ValueError: Si la materia no está en la ruta o la ruta es de otro plan.
    """
    problem = build_problem(
        graph, completed, chosen_electives, credit_cap,
        assumptions.failure, assumptions.default_failure, next_term_is_odd,
    )
    semester_of = {unit: semester.number for semester in route.semesters for unit in semester.courses}
    if set(semester_of) != set(problem.codes):
        raise ValueError("Esta ruta no corresponde a tus materias pendientes. Vuelve a calcularla.")
    if code not in semester_of:
        raise ValueError(f"{unit_label(graph, code)} no está en esta ruta.")
    planned = np.array([semester_of[unit] for unit in problem.codes])[:, None]
    repeated = np.array([[unit == code] for unit in problem.codes], dtype=np.int8)
    placement: List[List[int]] = []
    simulate(problem, planned, 1 + repeated, credit_cap, np.array(route.credit_cap), placement)
    return _route(
        graph, problem, route.id, placement, planned, draw_attempts(problem, runs) + repeated,
        credit_cap, route.credit_cap, assumptions,
    )
