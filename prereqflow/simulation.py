"""Instancia de planificación y simulación de trayectorias académicas.

Traduce el grafo a unidades por cursar (materias y cupos de electiva) y
simula, para muchos estudiantes a la vez, qué pasa al reprobar: la materia
se repite y el resto se reacomoda respetando la carga de la ruta,
prerrequisitos, correquisitos, oferta par/impar y créditos mínimos.
"""

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from .graph import PrereqGraph

MAX_FAILURE = 0.95
MAX_LOAD_EFFECT = 1.0
MAX_SEMESTERS = 100
SEED = 0
OTHER_ELECTIVES = " Elige tú las electivas: con otra de más créditos quizá sí se pueda."


@dataclass(frozen=True)
class Problem:
    """Lo que falta por cursar, con índices enteros en lugar de códigos.

    Attributes:
        codes: Código de cada unidad; un cupo sin elegir es ``GRUPO#n``.
        credits: Créditos por unidad.
        prerequisites: Unidades pendientes que deben aprobarse antes.
        groups: Unidades que se cursan juntas, en orden topológico.
        offered: Por unidad, si se ofrece en los semestres (pares, impares)
            contados desde el próximo, que es el 1.
        minimum_credits: Créditos aprobados que exige cada unidad.
        suggested: Semestre sugerido por el plan oficial (0 si no hay).
        failure: Probabilidad de reprobar cada intento con una carga cómoda.
        risk: Probabilidad efectiva por unidad y créditos cursados ese
            semestre (unidades × 0..tope).
        opens: Unidades que dependen de cada una, directa o indirectamente.
        tail: Intentos esperados en la cadena más larga que sigue a cada una.
        slots: Cupo sin elegir → créditos de la opción más liviana.
        earned: Créditos ya aprobados.
        priority: Índices de ``groups``, primero las cadenas más largas.
    """
    codes: Tuple[str, ...]
    credits: Tuple[int, ...]
    prerequisites: Tuple[Tuple[int, ...], ...]
    groups: Tuple[Tuple[int, ...], ...]
    offered: Tuple[Tuple[bool, bool], ...]
    minimum_credits: Tuple[int, ...]
    suggested: Tuple[int, ...]
    failure: Tuple[float, ...]
    risk: np.ndarray
    opens: Tuple[Tuple[int, ...], ...]
    tail: Tuple[float, ...]
    slots: Mapping[int, int]
    earned: int
    priority: Tuple[int, ...]


def effective_failure(rates: Sequence[float], loads: Sequence[int], comfortable: int, effect: float) -> np.ndarray:
    """Probabilidad de reprobar según la carga del semestre (materias × cargas).

    Cada crédito sobre la carga cómoda multiplica por 1 + effect las
    posibilidades (odds) de reprobar, p / (1 - p), hasta MAX_FAILURE.
    """
    rates = np.asarray(rates, dtype=float).reshape(-1, 1)
    odds = rates / (1 - rates) * (1 + effect) ** np.maximum(0, np.asarray(loads) - comfortable)
    return np.minimum(odds / (1 + odds), MAX_FAILURE)


def _normalized(codes: Iterable[str], graph: PrereqGraph) -> Set[str]:
    result = {code.strip().upper() for code in codes}
    unknown = sorted(result - set(graph.courses))
    if unknown:
        raise ValueError(f"No encuentro estas materias en el plan de estudios: {', '.join(unknown)}.")
    return result


def _names(graph: PrereqGraph, codes: Iterable[str]) -> str:
    names = [f"{graph.courses[code].name} ({code})" for code in codes]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} y {names[-1]}"


def _with_requisites(graph: PrereqGraph, start: Iterable[str], done: Set[str]) -> Set[str]:
    found: Set[str] = set()
    stack = sorted(set(start) - done)
    while stack:
        code = stack.pop()
        if code in found:
            continue
        found.add(code)
        linked = graph.prerequisites[code] | graph.co_requisites[code]
        stack.extend(sorted(linked - done - found))
    return found


def group_options(graph: PrereqGraph, name: str) -> List[str]:
    """Materias entre las que se elige en un grupo; una obligatoria no es una opción."""
    return [
        code for code, course in sorted(graph.courses.items()) if course.elective_group == name and not course.required
    ]


def _fill_slots(graph: PrereqGraph, selected: Set[str], done: Set[str]) -> Dict[str, str]:
    """Asigna a cada cupo libre una opción real que lo represente.

    El cupo hereda créditos, requisitos y oferta de la opción más fácil de
    ubicar, así que la ruta siempre se puede cumplir al menos con ella. Los
    grupos se recorren hasta que no haya avance, porque una electiva puede
    exigir otra de otro grupo; si alguno queda sin opciones, se empieza de
    nuevo prefiriendo las electivas que lo abren.
    """
    known = selected | done
    members = {name: group_options(graph, name) for name in sorted(graph.elective_groups)}
    open_slots = [
        (name, number)
        for name, options in members.items()
        for number in range(1, graph.elective_groups[name].required - len(known.intersection(options)) + 1)
    ]
    preferred: Set[str] = set()
    while True:
        slots: Dict[str, str] = {}
        waiting = open_slots
        progress = True
        while waiting and progress:
            blocked = []
            for name, number in waiting:
                taken = known | set(slots)
                ready = [
                    code for code in members[name]
                    if code not in taken and (graph.prerequisites[code] | graph.co_requisites[code]) <= taken
                ]
                if not ready:
                    blocked.append((name, number))
                    continue
                choice = min(ready, key=lambda code: (
                    code not in preferred,
                    len(_with_requisites(graph, [code], done)),
                    graph.courses[code].semester_offered is not None,
                    graph.courses[code].min_completed_credits or 0,
                    graph.courses[code].credits,
                    code,
                ))
                slots[choice] = f"{name}#{number}"
            progress = len(blocked) < len(waiting)
            waiting = blocked
        if not waiting:
            return slots
        name = waiting[0][0]
        keys = [
            sorted(_with_requisites(graph, [code], known) - {code})
            for code in members[name] if code not in known and code not in slots
        ]
        missing = set(min(keys, key=lambda codes: (len(codes), codes), default=())) - preferred
        if not missing:
            raise ValueError(
                f"«{name}» pide {graph.elective_groups[name].required} materias, pero no hay suficientes opciones "
                "que puedas cursar. Elige tú las electivas de ese grupo o revisa sus requisitos."
            )
        preferred |= missing


def _linked_groups(units: Sequence[str], co_requisites: Mapping[str, Set[str]]) -> List[List[str]]:
    seen: Set[str] = set()
    groups = []
    for unit in units:
        if unit in seen:
            continue
        seen.add(unit)
        group, stack = [], [unit]
        while stack:
            code = stack.pop()
            group.append(code)
            for partner in sorted(co_requisites[code] - seen):
                seen.add(partner)
                stack.append(partner)
        groups.append(sorted(group))
    return groups


def _sorted_groups(graph: PrereqGraph, groups: List[List[str]], pending: Mapping[str, Set[str]]) -> List[List[str]]:
    owner = {code: index for index, group in enumerate(groups) for code in group}
    before = [{owner[p] for code in group for p in pending[code]} for group in groups]
    after: List[List[int]] = [[] for _ in groups]
    for index, sources in enumerate(before):
        for source in sorted(sources):
            after[source].append(index)
    missing = [len(sources) for sources in before]
    ready = [index for index, count in enumerate(missing) if count == 0]
    ordered = []
    for index in ready:
        ordered.append(groups[index])
        for nxt in after[index]:
            missing[nxt] -= 1
            if missing[nxt] == 0:
                ready.append(nxt)
    if len(ordered) < len(groups):
        stuck = sorted(code for index, count in enumerate(missing) if count for code in groups[index])
        raise ValueError(
            f"Los requisitos se contradicen y no dejan cursar {_names(graph, stuck[:4])}: "
            "alguna materia termina exigiéndose a sí misma. Revisa sus prerrequisitos y correquisitos."
        )
    return ordered


def _offer(course_terms: Optional[Sequence[int]], next_term_is_odd: bool) -> Tuple[bool, bool]:
    if course_terms is None:
        return True, True
    even, odd = any(t % 2 == 0 for t in course_terms), any(t % 2 for t in course_terms)
    return (even, odd) if next_term_is_odd else (odd, even)


def build_problem(
    graph: PrereqGraph,
    completed: Iterable[str],
    chosen_electives: Iterable[str],
    credit_cap: int,
    failure: Mapping[str, float],
    default_failure: float,
    next_term_is_odd: bool,
    comfortable_credits: int = 0,
    load_effect: float = 0.0,
) -> Problem:
    """Reúne lo que falta por cursar y comprueba que se pueda cursar.

    Raises:
        ValueError: Si no existe ninguna ruta posible; el mensaje dice por qué.
    """
    if not 0 <= load_effect <= MAX_LOAD_EFFECT:
        raise ValueError(f"El efecto de la carga debe estar entre 0 % y {100 * MAX_LOAD_EFFECT:.0f} % por crédito.")
    done = _normalized(completed, graph)
    chosen = _normalized(chosen_electives, graph)
    mandatory = {code for code, course in graph.courses.items() if course.required}
    selected = _with_requisites(graph, mandatory | chosen, done)
    slot_of = _fill_slots(graph, selected, done)
    sources = sorted(selected | set(slot_of))
    pending = {code: graph.prerequisites[code] - done for code in sources}
    partners = {code: graph.co_requisites[code] - done for code in sources}
    groups = _sorted_groups(graph, _linked_groups(sources, partners), pending)
    order = [code for group in groups for code in group]
    index = {code: i for i, code in enumerate(order)}
    courses = [graph.courses[code] for code in order]
    offered = [_offer(course.semester_offered, next_term_is_odd) for course in courses]

    for group in groups:
        total = sum(graph.courses[code].credits for code in group)
        if total > credit_cap:
            verb = "vale" if len(group) == 1 else "se cursan en el mismo semestre y suman"
            raise ValueError(
                f"{_names(graph, group)} {verb} {total} créditos y tu tope es {credit_cap}. "
                f"Sube el tope a {total} o más."
            )
        if not any(all(offered[index[code]][term] for code in group) for term in (0, 1)):
            raise ValueError(f"{_names(graph, group)} se cursan juntas, pero no se ofrecen en un mismo semestre.")

    opens: List[Set[int]] = [set() for _ in order]
    for i in reversed(range(len(order))):
        for p in pending[order[i]]:
            opens[index[p]] |= {i} | opens[i]
    rates = [failure.get(slot_of.get(code, code), default_failure) for code in order]
    for code, rate in zip(order, rates):
        if not 0 <= rate <= MAX_FAILURE:
            raise ValueError(
                f"La probabilidad de reprobar {_names(graph, [code])} debe estar entre 0 % y {100 * MAX_FAILURE:.0f} %."
            )
    earned = graph.completed_credits(done)
    for i, course in enumerate(courses):
        reachable = earned + sum(c.credits for j, c in enumerate(courses) if j != i and j not in opens[i])
        if (course.min_completed_credits or 0) > reachable:
            raise ValueError(
                f"{_names(graph, [order[i]])} pide {course.min_completed_credits} créditos aprobados, "
                f"pero antes de cursarla solo puedes reunir {reachable}."
                + (OTHER_ELECTIVES if slot_of else "")
            )

    tail = [0.0] * len(order)
    group_index = [[index[code] for code in group] for group in groups]
    for members in reversed(group_index):
        longest = max(tail[i] for i in members)
        for i in members:
            tail[i] = longest
            for p in pending[order[i]]:
                parent = index[p]
                tail[parent] = max(tail[parent], longest + max(1 / (1 - rates[j]) for j in members))
    credits = [course.credits for course in courses]
    suggested = [course.semester or 0 for course in courses]
    priority = sorted(range(len(groups)), key=lambda g: (
        -max(tail[i] for i in group_index[g]),
        -max(sum(credits[j] for j in opens[i]) for i in group_index[g]),
        min(suggested[i] for i in group_index[g]),
        groups[g],
    ))
    return Problem(
        codes=tuple(slot_of.get(code, code) for code in order),
        credits=tuple(credits),
        prerequisites=tuple(tuple(sorted(index[p] for p in pending[code])) for code in order),
        groups=tuple(tuple(members) for members in group_index),
        offered=tuple(offered),
        minimum_credits=tuple(course.min_completed_credits or 0 for course in courses),
        suggested=tuple(suggested),
        failure=tuple(rates),
        risk=effective_failure(rates, range(credit_cap + 1), comfortable_credits, load_effect),
        opens=tuple(tuple(sorted(items)) for items in opens),
        tail=tuple(tail),
        slots={
            index[code]: min(graph.courses[c].credits for c in group_options(graph, graph.courses[code].elective_group))
            for code in slot_of
        },
        earned=earned,
        priority=tuple(priority),
    )


def draw_luck(problem: Problem, runs: int) -> np.ndarray:
    """Resistencia a aprobar de cada unidad para cada estudiante simulado (unidades × corridas).

    Es una exponencial de media 1. Cada intento le resta -ln(p) y se aprueba
    al agotarla: P(E > Σ -ln pᵢ) = Π pᵢ, la probabilidad de reprobar esos
    intentos seguidos aunque p cambie con la carga. Supone fallos
    independientes. La semilla es fija: rutas distintas se comparan con la
    misma suerte.
    """
    return np.random.default_rng(SEED).standard_exponential((len(problem.codes), runs), dtype=np.float32)


def check_horizon(semesters: float) -> None:
    """Corta los planes que no terminan en un tiempo humano, para no gastar CPU en ellos."""
    if semesters > MAX_SEMESTERS:
        raise ValueError(
            f"Con estos riesgos y este tope, la carrera puede pasar de {MAX_SEMESTERS} semestres. "
            "Baja la probabilidad de reprobar o cuánto influye la carga."
        )


def simulate(
    problem: Problem,
    planned: np.ndarray,
    luck: np.ndarray,
    route_cap: np.ndarray,
    trace: Optional[List[List[int]]] = None,
    repeat: Optional[int] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Semestre de grado y créditos repetidos de cada corrida al seguir una ruta.

    Mientras nada se repruebe se sigue la ruta tal cual. Tras un fallo se
    replanifica sin pasar de la carga máxima de la ruta, y se adelantan
    materias si caben. Nadie se gradúa antes de lo planeado: ese margen no
    se cuenta como ganancia.

    Args:
        problem: Instancia a simular.
        planned: Semestre de cada unidad en la ruta (unidades × corridas, o
            una sola columna si todas siguen la misma).
        luck: Resultado de ``draw_luck``; con ceros nadie reprueba.
        route_cap: Carga máxima de la ruta (por corrida o común).
        trace: Si se pasa, recibe las unidades cursadas por la primera
            corrida en cada semestre.
        repeat: Unidad que todos reprueban la primera vez, además de lo que
            diga su suerte.

    Raises:
        ValueError: Si alguna corrida pasa de MAX_SEMESTERS.
    """
    kind = np.int8 if problem.risk.shape[1] <= 127 else np.int16
    route_cap = np.asarray(route_cap, dtype=kind)
    with np.errstate(divide="ignore"):
        cost = -np.log(problem.risk).astype(np.float32)
    count, runs = luck.shape
    left = luck.copy()
    done = np.zeros((count, runs), dtype=bool)
    late = np.zeros(runs, dtype=bool)
    untouched = np.ones(runs, dtype=bool)
    finish = np.zeros(runs, dtype=np.int16)
    earned = np.full(runs, problem.earned, dtype=np.int32)
    needs_credits = any(problem.minimum_credits)
    studied = np.zeros(runs, dtype=np.int32)
    pending = [problem.groups[g] for g in problem.priority]
    semester = 0
    while pending:
        semester += 1
        check_horizon(semester)
        load = np.zeros(runs, dtype=kind)
        taken: List[Tuple[int, np.ndarray]] = []
        for group in pending:
            members = [(c, ~done[c]) for c in group]
            ready = members[0][1].copy()
            for _, waiting in members[1:]:
                ready |= waiting
            for c, waiting in members:
                able = None if problem.offered[c][semester % 2] else np.zeros(runs, dtype=bool)
                for p in problem.prerequisites[c]:
                    able = done[p] if able is None else able & done[p]
                if problem.minimum_credits[c]:
                    enough = earned >= problem.minimum_credits[c]
                    able = enough if able is None else able & enough
                if able is not None:
                    ready &= able if len(group) == 1 else able | ~waiting
            if not ready.any():
                continue
            if len(group) == 1:
                need = kind(problem.credits[group[0]])
            else:
                need = sum(waiting.view(np.int8) * kind(problem.credits[c]) for c, waiting in members)
            ready &= load <= route_cap - need
            due = planned[group[0]] <= semester
            if not due.all():
                ready &= due | late
            load += ready.view(np.int8) * need
            taken += [(c, ready if len(group) == 1 else ready & waiting) for c, waiting in members]
        studied += load
        finished = np.zeros(runs, dtype=bool)
        for c, takes in taken:
            counts = takes
            if c == repeat:
                counts = takes & ~untouched
                untouched &= ~takes
            left[c] -= np.where(counts, cost[c][load], 0)
            passed = counts & (left[c] <= 0)
            late |= takes ^ passed
            done[c] |= passed
            finished |= passed
            if needs_credits:
                earned += passed * problem.credits[c]
        finish[finished] = semester
        if trace is not None:
            trace.append([c for c, takes in taken if takes[0]])
        pending = [group for group in pending if not all(done[c].all() for c in group)]
    return np.maximum(finish, planned.max(axis=0, initial=0)).astype(np.int16), studied - sum(problem.credits)
