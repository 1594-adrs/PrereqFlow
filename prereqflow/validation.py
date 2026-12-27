"""Validación de archivos curriculares antes de construir el grafo.

Revisa el diccionario JSON crudo (formato de ``PrereqGraph.to_dict``)
y devuelve mensajes legibles para el usuario: códigos desconocidos,
créditos no positivos, oferta inválida, prerrequisitos que no están en
un semestre estrictamente anterior, corequisitos en semestres distintos
y ciclos de prerrequisitos.
"""

from typing import Dict, List, Optional, Set, Tuple

from .models import parse_semester_offered


def _code(value: object) -> str:
    return str(value or "").strip().upper()


def _find_cycle(prerequisites: Dict[str, Set[str]]) -> Optional[List[str]]:
    """Retorna un ciclo de prerrequisitos (lista de códigos) o None."""
    state: Dict[str, int] = {}
    path: List[str] = []

    def visit(node: str) -> Optional[List[str]]:
        state[node] = 1
        path.append(node)
        for prereq in sorted(prerequisites.get(node, set())):
            if state.get(prereq) == 1:
                return path[path.index(prereq):] + [prereq]
            if prereq not in state:
                cycle = visit(prereq)
                if cycle:
                    return cycle
        state[node] = 2
        path.pop()
        return None

    for node in sorted(prerequisites):
        if node not in state:
            cycle = visit(node)
            if cycle:
                return cycle
    return None


def validate_curriculum(data: Dict[str, object]) -> List[str]:
    """Valida un currículo serializado y retorna la lista de errores.

    Args:
        data: Diccionario con 'courses', 'prerequisites' y 'co_requisites'.

    Returns:
        Lista de mensajes de error; vacía si el currículo es válido.

    Complejidad: O(V + E).
    """
    errors: List[str] = []
    semesters: Dict[str, Optional[int]] = {}

    for index, entry in enumerate(data.get("courses") or [], start=1):
        if not isinstance(entry, dict):
            errors.append(f"Curso #{index}: la entrada no es un objeto JSON.")
            continue
        code = _code(entry.get("code"))
        if not code:
            errors.append(f"Curso #{index}: falta el código.")
            continue
        if code in semesters:
            errors.append(f"{code}: código duplicado.")
        semester = entry.get("semester")
        semesters[code] = semester if isinstance(semester, int) else None
        try:
            credits = int(entry.get("credits", 3))
        except (TypeError, ValueError):
            errors.append(f"{code}: créditos no numéricos ({entry.get('credits')!r}).")
        else:
            if credits <= 0:
                errors.append(f"{code}: los créditos deben ser mayores que 0 (tiene {credits}).")
        try:
            parse_semester_offered(entry.get("semester_offered"))
        except (TypeError, ValueError) as exc:
            errors.append(f"{code}: {exc}.")

    prerequisites: Dict[str, Set[str]] = {}
    for edge in data.get("prerequisites") or []:
        if not isinstance(edge, dict):
            errors.append(f"Prerrequisito inválido: {edge!r}.")
            continue
        course, prereq = _code(edge.get("course")), _code(edge.get("prereq"))
        unknown = [code for code in (course, prereq) if code not in semesters]
        if unknown:
            errors.append(
                f"Prerrequisito {prereq} → {course}: código desconocido {', '.join(unknown)}."
            )
            continue
        if course == prereq:
            errors.append(f"{course}: un curso no puede ser su propio prerrequisito.")
            continue
        prerequisites.setdefault(course, set()).add(prereq)
        course_sem, prereq_sem = semesters[course], semesters[prereq]
        if course_sem is not None and prereq_sem is not None and prereq_sem >= course_sem:
            errors.append(
                f"{prereq} (semestre {prereq_sem}) es prerrequisito de {course} "
                f"(semestre {course_sem}): debe estar en un semestre anterior."
            )

    co_pairs: List[Tuple[str, str]] = [
        (_code(edge.get("course")), _code(edge.get("co_req")))
        for edge in data.get("co_requisites") or []
        if isinstance(edge, dict)
    ]
    for entry in data.get("courses") or []:
        if isinstance(entry, dict):
            co_pairs.extend(
                (_code(entry.get("code")), _code(co_req))
                for co_req in entry.get("co_requisites") or []
            )
    seen: Set[frozenset] = set()
    for course, co_req in co_pairs:
        key = frozenset((course, co_req))
        if key in seen:
            continue
        seen.add(key)
        unknown = [code for code in (course, co_req) if code not in semesters]
        if unknown:
            errors.append(
                f"Corequisito {course} ↔ {co_req}: código desconocido {', '.join(unknown)}."
            )
            continue
        if course == co_req:
            errors.append(f"{course}: un curso no puede ser su propio corequisito.")
            continue
        course_sem, co_sem = semesters[course], semesters[co_req]
        if course_sem is not None and co_sem is not None and course_sem != co_sem:
            errors.append(
                f"Corequisitos {course} (semestre {course_sem}) y {co_req} "
                f"(semestre {co_sem}) deben estar en el mismo semestre."
            )

    cycle = _find_cycle(prerequisites)
    if cycle:
        errors.append(f"Ciclo de prerrequisitos: {' → '.join(reversed(cycle))}.")
    return errors
