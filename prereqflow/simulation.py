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
MAX_UNFINISHED = 0.05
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
    misma suerte. Cada unidad reparte sus corridas en estratos iguales, así los
    promedios casi no dependen de la semilla.
    """
    draws = np.random.default_rng(SEED)
    strata = draws.permuted(np.tile(np.arange(runs), (len(problem.codes), 1)), axis=1)
    return -np.log((strata + 1 - draws.random(strata.shape)) / runs).astype(np.float32)


def check_horizon(semesters: float) -> None:
    """Corta los planes que no terminan en un tiempo humano, para no gastar CPU en ellos."""
    if semesters > MAX_SEMESTERS:
        raise ValueError(
            f"Con estos datos la carrera puede pasar de {MAX_SEMESTERS} semestres. "
            "Baja los riesgos que pusiste; si tu tope de créditos es muy bajo, súbelo."
        )


def _at_least(number: Sequence[int], value: int, runs: int) -> int:
    """Corridas de ``runs`` en las que ``number`` llega a ``value``."""
    if value >> len(number):
        return 0
    reached = runs
    for digit, bits in enumerate(number):
        reached = reached & bits if value >> digit & 1 else reached | bits
    return reached & runs


def _subtract(number: List[int], value: int, runs: int) -> None:
    """Resta ``value`` a ``number`` en las corridas de ``runs``; todas deben tenerlo."""
    borrow = digit = 0
    while borrow or value >> digit:
        if value >> digit & 1:
            change = runs ^ borrow
            number[digit] ^= change
            borrow |= change & number[digit]
        else:
            number[digit] ^= borrow
            borrow &= number[digit]
        digit += 1


def _needs(
    group: Sequence[int], credits: Sequence[int], waiting: Sequence[int], ready: int
) -> Iterable[Tuple[int, int]]:
    """Créditos que pide el grupo y corridas que los piden: quien ya aprobó una parte solo cursa el resto."""
    if len(group) == 1:
        return ((credits[group[0]], ready),)
    needs = {0: ready}
    for c in group:
        split: Dict[int, int] = {}
        for need, runs in needs.items():
            repeats = runs & waiting[c]
            split[need] = split.get(need, 0) | runs ^ repeats
            split[need + credits[c]] = split.get(need + credits[c], 0) | repeats
        needs = split
    del needs[0]
    return needs.items()


def _earned(problem: Problem, waiting: Sequence[int], everyone: int) -> List[int]:
    """Créditos aprobados de cada corrida: todos menos los que le faltan."""
    total = problem.earned + sum(problem.credits)
    earned = [everyone * (total >> digit & 1) for digit in range(total.bit_length())]
    for credits, runs in zip(problem.credits, waiting):
        if runs:
            _subtract(earned, credits, runs)
    return earned


def _flags(sets: Sequence[int], runs: int) -> np.ndarray:
    """Conjuntos de corridas como filas de 0 y 1."""
    width = runs // 8 + 1
    raw = b"".join(runs_in.to_bytes(width, "little") for runs_in in sets)
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8).reshape(-1, width), axis=1, count=runs, bitorder="little")


def _sets(flags: np.ndarray) -> List[int]:
    """Inversa de ``_flags``."""
    return [int.from_bytes(row.tobytes(), "little") for row in np.packbits(flags, axis=1, bitorder="little")]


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

    Cada conjunto de corridas es un entero con un bit por corrida, y el cupo
    son varios enteros, uno por cifra binaria: una operación de Python avanza
    todas las corridas a la vez. La suerte se gasta con NumPy solo en quienes
    pueden reprobar.

    Args:
        problem: Instancia a simular.
        planned: Semestre de cada unidad en cada ruta (unidades × rutas). Las
            corridas se reparten en bloques iguales y seguidos, uno por ruta.
        luck: Resultado de ``draw_luck``; con ceros nadie reprueba.
        route_cap: Carga máxima de cada ruta, o una común.
        trace: Si se pasa, recibe las unidades cursadas por la primera
            corrida en cada semestre.
        repeat: Unidad que todos reprueban la primera vez, además de lo que
            diga su suerte.

    Raises:
        ValueError: Si más de MAX_UNFINISHED de las corridas pasa de
            MAX_SEMESTERS; las demás que pasen se cuentan ahí.
    """
    with np.errstate(divide="ignore"):
        cost = -np.log(problem.risk).astype(np.float32)
    count, runs = luck.shape
    routes = planned.shape[1]
    size = runs // routes
    everyone = (1 << runs) - 1
    blocks = [(1 << size) - 1 << route * size for route in range(routes)]
    caps = np.broadcast_to(route_cap, routes)
    top = np.repeat(caps, size).astype(np.int16)
    full = [sum(block for cap, block in zip(caps.tolist(), blocks) if cap >> d & 1) for d in range(int(caps.max()).bit_length())]
    starts: Dict[Tuple[int, int], int] = {}
    for unit, semesters in enumerate(planned.tolist()):
        for number, block in zip(semesters, blocks):
            starts[unit, number] = starts.get((unit, number), 0) | block
    # El riesgo no baja con la carga: quien reprueba con una carga reprueba con cualquiera mayor.
    steps = [0] + [n for n in range(1, int(caps.max()) + 1) if (cost[:, n] != cost[:, n - 1]).any()]
    unlucky = [_sets(luck > cost[:, n:n + 1]) for n in steps]
    left = luck.copy()
    credits, before = problem.credits, problem.prerequisites
    waiting, done, due = [everyone] * count, [0] * count, [0] * count
    untouched = everyone
    studied = np.zeros(runs, dtype=np.int32)
    pending = [problem.groups[g] for g in problem.priority]
    late = semester = left_over = 0
    unfinished = []
    while pending:
        if semester == MAX_SEMESTERS and left_over.bit_count() <= MAX_UNFINISHED * runs:
            break
        semester += 1
        check_horizon(semester)
        room = list(full)
        earned: List[int] = []
        taken: List[Tuple[int, int]] = []
        for group in pending:
            first = group[0]
            due[first] |= starts.get((first, semester), 0)
            ready = due[first] | late
            for c in group:
                able = ready & waiting[c] if problem.offered[c][semester % 2] else 0
                for p in before[c]:
                    able &= done[p]
                if able and problem.minimum_credits[c]:
                    earned = earned or _earned(problem, waiting, everyone)
                    able = _at_least(earned, problem.minimum_credits[c], able)
                ready = able if len(group) == 1 else ready & (able | done[c])
            if not ready:
                continue
            for need, takers in _needs(group, credits, waiting, ready):
                takers = _at_least(room, need, takers)
                if takers:
                    _subtract(room, need, takers)
                    taken += [(c, takers & waiting[c]) for c in group] if len(group) > 1 else [(first, takers)]
        if trace is not None:
            trace.append([c for c, takes in taken if takes & 1])
        load = top.copy()
        for digit, bits in enumerate(_flags(room, runs)):
            load -= bits.astype(np.int16) << digit
        studied += load
        reached = _sets(load >= np.array(steps, dtype=np.int16)[:, None])
        spends = []
        for c, takes in taken:
            if c == repeat:
                again = untouched
                takes, untouched = takes & ~untouched, untouched & ~takes
            failed = 0
            for runs_there, unlucky_there in zip(reached, unlucky):
                failed |= runs_there & unlucky_there[c]
            spends.append(takes & failed)
        if any(spends):
            flags = _flags(spends, runs)
            row, run = np.divmod(np.flatnonzero(flags.view(bool)), runs)  # nonzero en dos dimensiones tarda diez veces más
            unit = np.array([c for c, _ in taken])[row]
            rest = left[unit, run] - cost[unit, load[run]]
            left[unit, run] = rest
            flags[row, run] = rest > 0
            spends = _sets(flags)
        for (c, takes), failed in zip(taken, spends):
            if c == repeat:
                failed |= takes & again
            late |= failed
            waiting[c] ^= takes ^ failed
            done[c] |= takes ^ failed
        pending = [group for group in pending if any(waiting[c] for c in group)]
        left_over = 0
        for group in pending:
            for c in group:
                left_over |= waiting[c]
        unfinished.append(left_over)
    finish = _flags(unfinished, runs).sum(axis=0, dtype=np.int16) + (semester > 0)
    finish = np.minimum(finish, MAX_SEMESTERS)
    return np.maximum(finish, np.repeat(planned.max(axis=0, initial=0), size)).astype(np.int16), studied - sum(credits)
