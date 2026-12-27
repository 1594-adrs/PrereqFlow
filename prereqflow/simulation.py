"""Instancia de planificación y simulación de trayectorias académicas.

Traduce el grafo a unidades por cursar (materias y cupos de electiva) y
simula, para muchos estudiantes a la vez, qué pasa al reprobar: la materia
se repite y el resto se reacomoda respetando tope de créditos,
prerrequisitos, correquisitos, oferta par/impar y créditos mínimos.
"""

from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from .graph import PrereqGraph

MAX_FAILURE = 0.95
MAX_ATTEMPTS = 100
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
        failure: Probabilidad de reprobar cada intento.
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
    opens: Tuple[Tuple[int, ...], ...]
    tail: Tuple[float, ...]
    slots: Mapping[int, int]
    earned: int
    priority: Tuple[int, ...]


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
    ubicar, así que la ruta siempre se puede cumplir al menos con ella.
    """
    slots: Dict[str, str] = {}
    known = selected | done
    for name in sorted(graph.elective_groups):
        rule = graph.elective_groups[name]
        members = group_options(graph, name)
        missing = rule.required - sum(code in known for code in members)
        for number in range(1, missing + 1):
            ready = [
                code for code in members
                if code not in known and (graph.prerequisites[code] | graph.co_requisites[code]) <= known
            ]
            if not ready:
                raise ValueError(
                    f"«{name}» pide {rule.required} materias, pero no hay suficientes opciones que puedas cursar. "
                    "Elige tú las electivas de ese grupo o revisa sus requisitos."
                )
            choice = min(ready, key=lambda code: (
                len(_with_requisites(graph, [code], done)),
                graph.courses[code].semester_offered is not None,
                graph.courses[code].min_completed_credits or 0,
                graph.courses[code].credits,
                code,
            ))
            slots[choice] = f"{name}#{number}"
            known = known | {choice}
    return slots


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
) -> Problem:
    """Reúne lo que falta por cursar y comprueba que se pueda cursar.

    Raises:
        ValueError: Si no existe ninguna ruta posible; el mensaje dice por qué.
    """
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
        opens=tuple(tuple(sorted(items)) for items in opens),
        tail=tuple(tail),
        slots={
            index[code]: min(graph.courses[c].credits for c in group_options(graph, graph.courses[code].elective_group))
            for code in slot_of
        },
        earned=earned,
        priority=tuple(priority),
    )


def draw_attempts(problem: Problem, runs: int) -> np.ndarray:
    """Veces que cada estudiante simulado cursa cada unidad (unidades × corridas).

    Supone fallos independientes y la misma probabilidad en cada intento.
    La semilla es fija: rutas distintas se comparan con la misma suerte.
    """
    rates = np.array(problem.failure)[:, None]
    draws = np.random.default_rng(SEED).geometric(1 - rates, (len(rates), runs))
    return np.minimum(draws, MAX_ATTEMPTS).astype(np.int8)


def simulate(
    problem: Problem,
    planned: np.ndarray,
    attempts: np.ndarray,
    credit_cap: int,
    route_cap: np.ndarray,
    trace: Optional[List[List[int]]] = None,
    fail_again: Sequence[int] = (),
) -> np.ndarray:
    """Semestre de grado de cada corrida al seguir una ruta y replanificar.

    Mientras nada se repruebe se sigue la ruta tal cual. Tras un fallo, lo
    atrasado se cursa hasta el tope del estudiante, y solo se adelantan
    materias si caben en la carga máxima de la ruta. Nadie se gradúa antes
    de lo planeado: ese margen no se cuenta como ganancia.

    Args:
        problem: Instancia a simular.
        planned: Semestre de cada unidad en la ruta (unidades × corridas, o
            una sola columna si todas siguen la misma).
        attempts: Veces que se cursa cada unidad (unidades × corridas).
        credit_cap: Tope del estudiante.
        route_cap: Carga máxima de la ruta (por corrida o común).
        trace: Si se pasa, recibe las unidades cursadas por la primera
            corrida en cada semestre.
        fail_again: Unidades para las que se repiten las mismas corridas con
            un fallo más. El resultado pasa a tener una fila para el caso
            base y otra por cada una de ellas.
    """
    kind = np.int8 if credit_cap < 127 else np.int16
    route_cap = np.asarray(route_cap, dtype=kind)
    count, base = attempts.shape
    rows: Dict[int, int] = {}
    size = base * (len(fail_again) + 1)
    all_left = np.zeros((count, size), dtype=np.int8)
    all_left[:, :base] = attempts
    all_done = np.zeros((count, size), dtype=bool)
    all_late = np.zeros(size, dtype=bool)
    all_finish = np.zeros(size, dtype=np.int16)
    all_earned = np.full(size, problem.earned, dtype=np.int16)
    states = (all_left, all_done, all_late, all_finish, all_earned)
    runs = base
    left, done, late, finish, earned = (state[..., :runs] for state in states)
    pending = [problem.groups[g] for g in problem.priority]
    semester = 0
    while pending:
        semester += 1
        load = np.zeros(runs, dtype=kind)
        taken: List[Tuple[int, np.ndarray]] = []
        needs_credits = any(problem.minimum_credits[c] for group in pending for c in group)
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
            due = planned[group[0]] <= semester
            fits = load <= credit_cap - need
            if not due.all():
                fits &= due | (late & (load <= route_cap - need))
            ready &= fits
            load += ready.view(np.int8) * need
            taken += [(c, ready if len(group) == 1 else ready & waiting) for c, waiting in members]
        # Un escenario es idéntico al base hasta que alguien cursa su unidad: se separa ahí.
        fresh = [c for c, takes in taken if c in fail_again and c not in rows and takes[:base].any()]
        for c in fresh:
            for state in states:
                state[..., runs:runs + base] = state[..., :base]
            all_left[c, runs:runs + base] += 1
            rows[c] = runs // base
            runs += base
        if fresh:
            left, done, late, finish, earned = (state[..., :runs] for state in states)
            taken = [(c, np.concatenate([takes] + [takes[:base]] * len(fresh))) for c, takes in taken]
        finished = np.zeros(runs, dtype=bool)
        gained = np.zeros(runs, dtype=kind)
        for c, takes in taken:
            left[c] -= takes.view(np.int8)
            passed = takes & (left[c] == 0)
            late |= takes ^ passed
            done[c] |= passed
            finished |= passed
            if needs_credits:
                gained += passed.view(np.int8) * kind(problem.credits[c])
        earned += gained
        finish[finished] = semester
        if trace is not None:
            trace.append([c for c, takes in taken if takes[0]])
        pending = [group for group in pending if not all(done[c].all() for c in group)]
    result = np.maximum(finish, planned.max(axis=0, initial=0)).astype(np.int16)
    if not fail_again:
        return result
    return result.reshape(-1, base)[[0] + [rows[c] for c in fail_again]]
