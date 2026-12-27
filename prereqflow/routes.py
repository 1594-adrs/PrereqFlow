"""Tres rutas de carrera comparables: la más rápida, la equilibrada y la más segura.

Se generan muchas rutas válidas, se simula cuándo se gradúa quien las
sigue y se descartan las que otra mejora en todo (frente de Pareto) según
semestres (S), grado medio simulado (G), créditos del semestre más cargado
(C) y peligro del semestre más expuesto (P). El peligro de un semestre son
los créditos que se espera repetir en él: Σ p · créditos.

Como supuesto editable, p sube con cada crédito sobre la carga cómoda. Una
ruta ligera hace repetir menos, pero rara vez adelanta el grado: para saber
cuál termina antes se comparan al mismo plazo con ``finish_probability``.
"""

import math
import random
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple

import numpy as np

from .graph import PrereqGraph
from .simulation import OTHER_ELECTIVES, Problem, build_problem, check_horizon, draw_luck, simulate

CREDIT_HOURS = 48
CREDIT_HOURS_SOURCE = (
    "Decreto 1330 de 2019, artículo 2.5.3.2.4.1 del Decreto 1075 de 2015: un crédito equivale a "
    "48 horas de trabajo académico por periodo. "
    "https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=98270"
)
ASSUMED_WEEKS_PER_TERM = 16
ASSUMED_FAILURE = 0.10
ASSUMED_COMFORTABLE_CREDITS = 15
ASSUMED_LOAD_EFFECT = 0.05
MAX_EXTRA_SEMESTERS = 2
MIN_LAST_LOAD = 0.25
RANDOM_ORDERS = 100
SCREENING_RUNS = 8000
FINISH_TOLERANCE = 0.1
REPEATED_TOLERANCE = 0.02
BALANCE_TOLERANCE = 0.05
MAX_KEY_COURSES = 3


@dataclass(frozen=True)
class Assumptions:
    """Supuestos del plan; ninguno es un dato medido.

    Attributes:
        default_failure: Probabilidad de reprobar, con una carga cómoda, si
            el estudiante no la edita.
        failure: Probabilidad por código, editada por el estudiante.
        weekly_hours_per_credit: Horas semanales de trabajo por crédito:
            las 48 de la norma entre un periodo supuesto de 16 semanas.
        comfortable_credits: Carga hasta la que la probabilidad no cambia.
        load_effect: Cuánto suben las posibilidades (odds) de reprobar por
            cada crédito de más; 0 = la carga no influye.
    """
    default_failure: float = ASSUMED_FAILURE
    failure: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    weekly_hours_per_credit: float = CREDIT_HOURS / ASSUMED_WEEKS_PER_TERM
    comfortable_credits: int = ASSUMED_COMFORTABLE_CREDITS
    load_effect: float = ASSUMED_LOAD_EFFECT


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
    expected_repeated_credits: float


@dataclass(frozen=True)
class _Candidate:
    planned: Tuple[int, ...]
    semesters: int
    peak_credits: int
    peak_danger: float
    finish: float
    repeated: float
    on_time: float

    def goals(self) -> Tuple[float, ...]:
        return self.semesters, self.finish, self.peak_credits, self.peak_danger


def minimum_semesters(problem: Problem, credit_cap: int) -> int:
    """Cota inferior demostrada de semestres, sin importar qué electivas se elijan.

    Es el menor T en que cada unidad cabe entre su semestre más temprano y
    el más tardío, y en que lo que está obligado a cursarse en cada
    intervalo de semestres (también solo lo impar o solo lo par) no supera
    su cupo de créditos. Los cupos de electiva cuentan con su opción más
    liviana y sin requisitos.

    Raises:
        ValueError: Si pasa de MAX_SEMESTERS.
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
        check_horizon(total)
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


def _links(problem: Problem) -> Tuple[List[int], List[List[int]]]:
    """Por grupo, cuántos otros exige y cuáles lo exigen."""
    owner = {c: g for g, group in enumerate(problem.groups) for c in group}
    before = [{owner[p] for c in group for p in problem.prerequisites[c]} for group in problem.groups]
    after: List[List[int]] = [[] for _ in before]
    for g, sources in enumerate(before):
        for source in sources:
            after[source].append(g)
    return [len(sources) for sources in before], after


def _schedule(
    problem: Problem, order: Sequence[int], credit_cap: int, danger_cap: float, links: Tuple[List[int], List[List[int]]]
) -> Tuple[int, ...]:
    """Ubica cada grupo en el primer semestre donde cabe, en el orden dado."""
    missing, after = list(links[0]), links[1]
    rank = {g: position for position, g in enumerate(order)}
    planned = [0] * len(problem.codes)
    credits = [sum(problem.credits[c] for c in group) for group in problem.groups]
    danger = [sum(problem.credits[c] * problem.failure[c] for c in group) for group in problem.groups]
    earned, semester, idle = problem.earned, 0, 0
    left = len(order)
    ready = [g for g in order if not missing[g]]
    while left:
        semester += 1
        load, exposed, waiting, placed = 0, 0.0, [], []
        for g in ready:
            group = problem.groups[g]
            if (
                load + credits[g] <= credit_cap
                and (load == 0 or exposed + danger[g] <= danger_cap)
                and all(
                    problem.offered[c][semester % 2]
                    and earned >= problem.minimum_credits[c]
                    for c in group
                )
            ):
                placed.append(g)
                load += credits[g]
                exposed += danger[g]
                for c in group:
                    planned[c] = semester
            else:
                waiting.append(g)
        idle = 0 if placed else idle + 1
        if idle == 2:
            stuck = [g for g in order if not planned[problem.groups[g][0]]]
            names = ", ".join(problem.codes[c] for g in stuck[:4] for c in problem.groups[g])
            raise ValueError(
                f"No hay forma de llegar a {names}: exigen más créditos aprobados de los que puedes reunir antes."
                + (OTHER_ELECTIVES if problem.slots else "")
            )
        earned += load
        left -= len(placed)
        for g in placed:
            for follower in after[g]:
                missing[follower] -= 1
                if not missing[follower]:
                    waiting.append(follower)
        ready = sorted(waiting, key=rank.__getitem__)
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


def _simulate_plans(
    problem: Problem, plans: Sequence[Tuple[int, ...]], loads: Sequence[int], luck: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    """Semestre de grado y créditos repetidos (planes × corridas), con la misma suerte para todos los planes."""
    runs = luck.shape[1]
    finish, repeated = simulate(
        problem, np.array(plans).T, np.tile(luck, len(plans)), np.array(loads)
    )
    return finish.reshape(-1, runs), repeated.reshape(-1, runs)


def _candidates(problem: Problem, credit_cap: int, minimum: int, luck: np.ndarray) -> List[_Candidate]:
    """Rutas entre las que se elige; ``on_time`` usa para todas el plazo más largo admitido.

    Una ruta más larga que la mínima debe llevar en su último semestre al
    menos un cuarto de su carga máxima: alargar la carrera por una materia
    suelta mejora la probabilidad de cumplir, pero no le sirve a nadie.
    """
    credits = np.array(problem.credits)
    danger = credits * np.array(problem.failure)
    units = np.arange(len(credits))
    orders, links = _orders(problem), _links(problem)
    found = {_schedule(problem, order, credit_cap, math.inf, links) for order in orders}
    generator = random.Random(0)
    for _ in range(RANDOM_ORDERS):
        if min(max(planned) for planned in found) == minimum:
            break
        noise = {g: problem.tail[problem.groups[g][0]] + 2 * generator.random() for g in problem.priority}
        order = sorted(problem.priority, key=lambda g: -noise[g] - sum(credits[c] for c in problem.groups[g]) / 6)
        found.add(_schedule(problem, order, credit_cap, math.inf, links))
    fastest = min(max(planned) for planned in found)
    longest = fastest + min(MAX_EXTRA_SEMESTERS, math.ceil(fastest / 4))
    largest = max(int(credits[list(group)].sum()) for group in problem.groups)
    for cap in range(max(largest, math.ceil(credits.sum() / longest)), credit_cap + 1):
        for semesters in (None, *range(fastest, longest + 1)):
            danger_cap = math.inf
            if semesters is not None:
                average = danger.sum() / semesters
                # Con menos margen, la materia más temida quedaría sola en su semestre.
                danger_cap = max(1.1 * average, danger.max() + average / 2)
            found |= {_schedule(problem, order, cap, danger_cap, links) for order in orders}
    by_semester = {planned: np.bincount(planned, credits) for planned in sorted(found) if max(planned) <= longest}
    plans = [
        planned for planned, load in by_semester.items()
        if max(planned) == fastest or load[-1] >= MIN_LAST_LOAD * load.max()
    ]
    lengths = [max(planned) for planned in plans]
    loads = [int(by_semester[planned].max()) for planned in plans]
    exposed = [
        float(np.bincount(planned, credits * problem.risk[units, by_semester[planned].astype(int)[list(planned)]]).max())
        for planned in plans
    ]
    finish, repeated = _simulate_plans(problem, plans, loads, luck[:, :max(1, SCREENING_RUNS // len(plans))])
    on_time = (finish <= longest).mean(axis=1)
    return [
        _Candidate(*values) for values in zip(
            plans, lengths, loads, exposed,
            finish.mean(axis=1).tolist(), repeated.mean(axis=1).tolist(), on_time.tolist(),
        )
    ]


def _front(candidates: List[_Candidate]) -> List[_Candidate]:
    """Rutas que ninguna otra mejora en todo (frente de Pareto)."""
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


def _safe(candidates: List[_Candidate]) -> _Candidate:
    """Menos créditos repetidos; entre las casi iguales, la que más probablemente termina en el plazo común.

    Casi iguales: hasta un 2 % más que la mejor. Si la carga no influye,
    todas repiten lo mismo y gana la que antes termina: la segura puede
    coincidir con la rápida.
    """
    least = min(c.repeated for c in candidates)
    return min(
        (c for c in candidates if c.repeated <= (1 + REPEATED_TOLERANCE) * least + 1e-9),
        key=lambda c: (-c.on_time, c.repeated, c.finish, c.planned),
    )


def _safest(routes: Sequence[Route]) -> Route:
    """El mismo criterio de ``_safe`` entre las rutas ya simuladas, al plazo de la más larga."""
    deadline = max(len(route.semesters) for route in routes)
    least = min(route.expected_repeated_credits for route in routes)
    return min(
        (r for r in routes if r.expected_repeated_credits <= (1 + REPEATED_TOLERANCE) * least + 1e-9),
        key=lambda r: (-finish_probability(r, deadline), r.expected_repeated_credits),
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
    distance = np.sqrt(scaled[:, 0] ** 2 + (scaled[:, 1] ** 2 + scaled[:, 2] ** 2) / 2)
    near = distance <= distance.min() + BALANCE_TOLERANCE
    return min((c for c, keep in zip(front, near) if keep), key=lambda c: (c.peak_danger, c.peak_credits, c.planned))


def unit_label(graph: PrereqGraph, code: str) -> str:
    """Nombre legible de una materia o de un cupo de electiva ``GRUPO#n``."""
    if code in graph.courses:
        return graph.courses[code].name
    group, _, number = code.rpartition("#")
    if group not in graph.elective_groups:
        return code
    return group if graph.elective_groups[group].required == 1 else f"{group}, cupo {number}"


def _key_courses(
    graph: PrereqGraph,
    problem: Problem,
    units: Sequence[int],
    delays: Sequence[int],
    assumptions: Assumptions,
) -> Tuple[KeyCourse, ...]:
    """Materias que destacan dentro de su semestre, de 0 a 3.

    Puntaje = necesidad + peligro. La necesidad es la media de los créditos
    que abre y del retraso seguro del grado si se repite; el peligro es
    p · créditos. Créditos y peligro se miden contra el máximo de toda la
    carrera pendiente; el retraso, en semestres. Destaca la que supera la media de su semestre en más de media
    desviación estándar y de una décima, y además abre materias, atrasa el
    grado o tiene un riesgo que el estudiante subió: valer muchos créditos no
    basta. Un cupo sin elegir no destaca porque se puede cambiar por otro.
    """
    if not units:
        return ()
    credits = np.array(problem.credits)
    opened = np.array([sum(problem.credits[j] for j in items) for items in problem.opens])
    danger = credits * np.array(problem.failure)
    chosen = list(units)
    parts = np.array([
        opened[chosen] / max(opened.max(), 1),
        np.array(delays),
        danger[chosen] / max(danger.max(), 1e-9),
    ])
    score = (parts[0] + parts[1]) / 2 + parts[2]
    limit = score.mean() + max(score.std() / 2, 0.1)
    stands_out = parts > parts.mean(axis=1, keepdims=True)
    total = int(credits[chosen].sum())
    result = []
    for position in sorted(range(len(units)), key=lambda i: (-score[i], units[i])):
        unit = units[position]
        if score[position] <= limit or len(result) == MAX_KEY_COURSES:
            break
        rate, delay = problem.failure[unit], delays[position]
        reasons = []
        if stands_out[0][position]:
            reasons.append(_opens_reason(graph, problem, unit))
        if stands_out[1][position]:
            reasons.append(f"Si la repites, tu grado se corre al menos {delay} semestre{'s' if delay > 1 else ''}.")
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
            delay=float(delay),
            failure=float(problem.risk[unit, total]),
        ))
    return tuple(result)


def _opens_reason(graph: PrereqGraph, problem: Problem, unit: int) -> str:
    following = [j for j in problem.opens[unit] if unit in problem.prerequisites[j]]
    following.sort(key=lambda j: (-len(problem.opens[j]), problem.codes[j]))
    names = " y ".join(unit_label(graph, problem.codes[j]) for j in following[:2])
    count = len(problem.opens[unit])
    return f"Abre {names}." if count <= 2 and count == len(following) else f"Abre {count} materias, empezando por {names}."


def _delays(problem: Problem, placement: Sequence[Sequence[int]]) -> List[List[int]]:
    """Por semestre y materia, semestres que se corre el grado como mínimo si se repite.

    Solo cuenta la cadena de requisitos y la oferta par/impar, sin mirar el
    cupo de créditos: es una cota demostrada y no depende de los códigos.
    """

    def wait(units: Sequence[int], semester: int) -> int:
        return 1 if all(problem.offered[c][(semester + 1) % 2] for c in units) else 2

    after = [[0, 0] for _ in problem.codes]
    for group in reversed(problem.groups):
        for p in {p for c in group for p in problem.prerequisites[c]}:
            for term in (0, 1):
                gap = wait(group, term)
                after[p][term] = max(after[p][term], gap + max(after[c][(term + gap) % 2] for c in group))
    delays = []
    for semester, units in enumerate(placement, start=1):
        again = [semester + wait([c], semester) for c in units]
        delays.append([max(0, t + after[c][t % 2] - len(placement)) for c, t in zip(units, again)])
    return delays


def _route(
    graph: PrereqGraph,
    problem: Problem,
    route_id: str,
    placement: Sequence[Sequence[int]],
    finish: np.ndarray,
    repeated: np.ndarray,
    credit_cap: int,
    route_cap: int,
    assumptions: Assumptions,
) -> Route:
    delays = _delays(problem, placement)
    counts = np.bincount(finish)
    reached = counts.cumsum() / len(finish)
    minimum = minimum_semesters(problem, credit_cap)
    semesters = []
    for number, units in enumerate(placement, start=1):
        credits = sum(problem.credits[c] for c in units)
        risk = problem.risk[:, credits]
        semesters.append(SemesterPlan(
            number=number,
            courses=tuple(problem.codes[c] for c in units),
            credits=credits,
            weekly_hours=credits * assumptions.weekly_hours_per_credit,
            expected_repeated_credits=float(sum(problem.credits[c] * risk[c] for c in units)),
            clean_probability=float(math.prod(1 - risk[c] for c in units)),
            key_courses=_key_courses(graph, problem, units, delays[number - 1], assumptions),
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
        expected_repeated_credits=float(repeated.mean()),
    )


def finish_probability(route: Route, semesters: int) -> float:
    """Probabilidad de haberse graduado en ese número de semestres o antes; sirve para comparar rutas al mismo plazo."""
    return sum(chance for number, chance in route.graduation.items() if number <= semesters)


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
        assumptions: Supuestos de reprobación, efecto de la carga y horas por crédito.
        next_term_is_odd: Si el próximo semestre es el primero del año.
        runs: Estudiantes simulados; 2.401 dan ±2 puntos al 95 %.

    Raises:
        ValueError: Si no hay ninguna ruta posible o la carrera pasaría de
            MAX_SEMESTERS; el mensaje dice qué cambiar.
    """
    problem = build_problem(
        graph, completed, chosen_electives, credit_cap, assumptions.failure, assumptions.default_failure,
        next_term_is_odd, assumptions.comfortable_credits, assumptions.load_effect,
    )
    check_horizon(sum(c / (1 - p) for c, p in zip(problem.credits, problem.failure)) / credit_cap)
    luck = draw_luck(problem, runs)
    if not problem.codes:
        nothing = np.zeros(1, dtype=np.int16)
        return tuple(
            _route(graph, problem, name, (), nothing, nothing, credit_cap, 0, assumptions)
            for name in ("fast", "balanced", "safe")
        )
    minimum = minimum_semesters(problem, credit_cap)
    candidates = _candidates(problem, credit_cap, minimum, luck)
    front = _front(candidates)
    chosen = {"fast": _fast(front), "balanced": _balanced(front), "safe": _safe(candidates)}
    distinct = {candidate.planned: candidate for candidate in chosen.values()}
    results = _simulate_plans(problem, list(distinct), [c.peak_credits for c in distinct.values()], luck)
    built: Dict[Tuple[int, ...], Route] = {}
    for candidate, finish, repeated in zip(distinct.values(), *results):
        placement = [
            [c for c, semester in enumerate(candidate.planned) if semester == number]
            for number in range(1, candidate.semesters + 1)
        ]
        built[candidate.planned] = _route(
            graph, problem, "", placement, finish, repeated, credit_cap, candidate.peak_credits, assumptions
        )
    fast, balanced, safe = (built[candidate.planned] for candidate in chosen.values())
    # Con otra ruta segura cambia el plazo común; a la segunda vuelta ya no.
    for _ in range(2):
        safe = _safest((fast, balanced, safe))
    return replace(fast, id="fast"), replace(balanced, id="balanced"), replace(safe, id="safe")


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
    """La misma ruta replanificada, sin pasar de su carga, si ``code`` se reprueba una vez.

    La materia aparece en el semestre en que se reprueba y en el que se
    repite. Los demás argumentos deben ser los que generaron la ruta.

    Raises:
        ValueError: Si la materia no está en la ruta o la ruta es de otro plan.
    """
    problem = build_problem(
        graph, completed, chosen_electives, credit_cap, assumptions.failure, assumptions.default_failure,
        next_term_is_odd, assumptions.comfortable_credits, assumptions.load_effect,
    )
    semester_of = {unit: semester.number for semester in route.semesters for unit in semester.courses}
    if set(semester_of) != set(problem.codes):
        raise ValueError("Esta ruta no corresponde a tus materias pendientes. Vuelve a calcularla.")
    if code not in semester_of:
        raise ValueError(f"{unit_label(graph, code)} no está en esta ruta.")
    planned = np.array([semester_of[unit] for unit in problem.codes])[:, None]
    repeat = problem.codes.index(code)
    nobody_fails = np.zeros((len(problem.codes), 1), dtype=np.float32)
    placement: List[List[int]] = []
    simulate(problem, planned, nobody_fails, np.array(route.credit_cap), placement, repeat)
    finish, repeated = simulate(problem, planned, draw_luck(problem, runs), np.array(route.credit_cap), repeat=repeat)
    return _route(
        graph, problem, route.id, placement, finish, repeated, credit_cap, route.credit_cap, assumptions
    )
