"""Validación de archivos curriculares antes de construir el grafo.

Revisa el diccionario JSON crudo (formato de ``PrereqGraph.to_dict``) y
devuelve mensajes para el estudiante. ``validate_curriculum`` reporta lo
que impide planificar; ``curriculum_warnings``, lo que conviene revisar.
"""

import json
from graphlib import CycleError, TopologicalSorter
from itertools import pairwise
from typing import Dict, List, Set, Tuple

from .graph import PrereqGraph

MAX_COURSES = 150
MAX_RELATIONS = 3000
MAX_CREDIT_CAP = 40
MAX_CODE_LENGTH = 40
MAX_TEXT_LENGTH = 200
MAX_ERRORS = 50

_WHOLE_FIELDS = (
    ("credits", "los créditos", 1, 12),
    ("semester", "el semestre sugerido", 1, 14),
    ("min_completed_credits", "los créditos aprobados que exige", 0, 300),
)
_OFFERINGS = ("odd", "even")
_CODE_FIELDS = ("code", "course", "prereq", "co_req")


def _code(value: object) -> str:
    return value.strip().upper() if isinstance(value, str) else ""


def _got(value: object) -> str:
    if value is None:
        return "está vacío"
    if isinstance(value, (list, dict)):
        return "pusiste una lista" if isinstance(value, list) else "pusiste un objeto"
    return f"pusiste {json.dumps(value, ensure_ascii=False)[:40]}"


def _is_whole(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _items(data: Dict[str, object], key: str, errors: List[str]) -> list:
    value = data.get(key, [])
    if isinstance(value, list):
        return value
    # An empty object has always been accepted as an empty list.
    if value != {}:
        errors.append(f"«{key}» debe ser una lista entre corchetes [ ]; {_got(value)}.")
    return []


def _oversized(data: Dict[str, object], groups: List[Tuple[list, Tuple[str, ...]]], declared: list) -> List[str]:
    """Textos demasiado largos; se revisan antes de citarlos en otros mensajes."""
    errors: List[str] = []
    fields = [(data, "program"), *((item, key) for items, keys in groups for item in items for key in keys)]
    for item, key in fields:
        value = item.get(key) if isinstance(item, dict) else None
        limit = MAX_CODE_LENGTH if key in _CODE_FIELDS else MAX_TEXT_LENGTH
        if isinstance(value, str) and len(value) > limit:
            errors.append(f"Un texto de «{key}» tiene {len(value)} caracteres y el máximo es {limit}: «{value[:30]}…».")
    errors.extend(
        f"Un código de «co_requisites» tiene {len(code)} caracteres y el máximo es {MAX_CODE_LENGTH}: «{code[:30]}…»."
        for _, items in declared
        for code in items
        if isinstance(code, str) and len(code) > MAX_CODE_LENGTH
    )
    return errors


def _shorten(errors: List[str]) -> List[str]:
    hidden = len(errors) - MAX_ERRORS
    return errors if hidden <= 0 else [*errors[:MAX_ERRORS], f"Hay {hidden} errores más. Corrige estos primero."]


def _course_errors(code: str, entry: Dict[str, object]) -> List[str]:
    errors: List[str] = []
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append(f"{code}: escribe el nombre de la materia («name») como texto; {_got(name)}.")
    for key, label, low, high in _WHOLE_FIELDS:
        value = entry.get(key)
        if value is None and key != "credits":
            continue
        if not _is_whole(value, low, high):
            errors.append(
                f"{code}: revisa {label} («{key}»). Escribe un número entero "
                f"de {low} a {high}, sin comillas; {_got(value)}."
            )
    for key in ("area", "elective_group"):
        value = entry.get(key)
        if value is not None and not isinstance(value, str):
            errors.append(f"{code}: «{key}» debe ser texto entre comillas; {_got(value)}.")
    required = entry.get("required", True)
    if not isinstance(required, bool):
        errors.append(
            f"{code}: en «required» escribe true si es obligatoria o false si es electiva; {_got(required)}."
        )
    metadata = entry.get("metadata", {})
    if not isinstance(metadata, dict):
        errors.append(f"{code}: «metadata» debe ser un objeto entre llaves {{ }}; {_got(metadata)}. Si no lo usas, bórralo.")
    offered = entry.get("semester_offered")
    if isinstance(offered, str):
        offered_ok = offered.strip().lower() in _OFFERINGS
    elif isinstance(offered, list):
        offered_ok = bool(offered) and all(_is_whole(value, 1, 2) for value in offered)
    else:
        offered_ok = offered is None
    if not offered_ok:
        errors.append(
            f"{code}: revisa cuándo se ofrece («semester_offered»). Usa \"odd\" (semestres impares), "
            f"\"even\" (pares) o null (todos); {_got(offered)}."
        )
    return errors


def _program_errors(data: Dict[str, object]) -> List[str]:
    errors: List[str] = []
    program, source, cap = data.get("program"), data.get("source"), data.get("credit_cap")
    if program is not None and not isinstance(program, str):
        errors.append(f"El nombre del programa («program») debe ser texto entre comillas; {_got(program)}.")
    if source is not None and not isinstance(source, dict):
        errors.append(f"«source» debe ser un objeto entre llaves {{ }}; {_got(source)}.")
    if cap is not None and not _is_whole(cap, 1, MAX_CREDIT_CAP):
        errors.append(
            f"El tope de créditos por semestre («credit_cap») debe ser un número entero "
            f"de 1 a {MAX_CREDIT_CAP}; {_got(cap)}."
        )
    return errors


def _elective_errors(rules: list, entries: list) -> List[str]:
    errors: List[str] = []
    options: Dict[str, int] = {}
    for entry in entries:
        if isinstance(entry, dict) and entry.get("required") is False and isinstance(entry.get("elective_group"), str):
            group = entry["elective_group"].strip()
            options[group] = options.get(group, 0) + 1
    seen: Set[str] = set()
    for index, rule in enumerate(rules, start=1):
        name = rule.get("name") if isinstance(rule, dict) else None
        if not isinstance(name, str) or not name.strip():
            errors.append(f"Grupo de electivas #{index}: escribe su nombre en «name».")
            continue
        name = name.strip()
        if name in seen:
            errors.append(f"El grupo de electivas «{name}» está repetido en «elective_groups».")
        seen.add(name)
        required, assumed = rule.get("required"), rule.get("assumed", False)
        if not isinstance(assumed, bool):
            errors.append(f"Grupo «{name}»: en «assumed» escribe true o false; {_got(assumed)}.")
        if not _is_whole(required, 1, MAX_COURSES):
            errors.append(
                f"Grupo «{name}»: en «required» escribe cuántas materias hay que elegir "
                f"(un número entero desde 1); {_got(required)}."
            )
        elif required > options.get(name, 0):
            errors.append(
                f"El grupo «{name}» pide elegir {required} y solo tiene {options.get(name, 0)} "
                "para escoger (cuentan las materias con «required»: false)."
            )
    return errors


def _edges(items: list, key: str, label: str, codes: Set[str], errors: List[str]) -> List[Tuple[str, str]]:
    edges: List[Tuple[str, str]] = []
    for index, edge in enumerate(items, start=1):
        pair = (_code(edge.get("course")), _code(edge.get(key))) if isinstance(edge, dict) else ("", "")
        if not all(pair):
            errors.append(f"{label} #{index}: escribe los códigos de las dos materias en «course» y «{key}».")
            continue
        if not isinstance(edge.get("assumed", False), bool):
            errors.append(f"{label} #{index}: en «assumed» escribe true o false; {_got(edge['assumed'])}.")
        edges.append(pair)
    return _known(edges, label, codes, errors)


def _known(
    edges: List[Tuple[str, str]], label: str, codes: Set[str], errors: List[str]
) -> List[Tuple[str, str]]:
    known: List[Tuple[str, str]] = []
    for course, other in edges:
        unknown = [code for code in (course, other) if code not in codes]
        if unknown:
            errors.append(
                f"{label} de {course} con {other}: no existe ninguna materia con el código "
                f"{' ni '.join(unknown)}. Revisa si está mal escrito."
            )
        elif course == other:
            errors.append(f"{label} de {course}: una materia no puede depender de sí misma.")
        else:
            known.append((course, other))
    return known


def _cycle(prerequisites: Dict[str, Set[str]]) -> List[str]:
    ordered = {code: sorted(prerequisites[code]) for code in sorted(prerequisites)}
    try:
        TopologicalSorter(ordered).prepare()
    except CycleError as exc:
        return exc.args[1]
    return []


def _order_errors(prerequisites: List[Tuple[str, str]], co_requisites: List[Tuple[str, str]]) -> List[str]:
    """Ciclos de prerrequisitos y choques entre prerrequisitos y corequisitos."""
    needs: Dict[str, Set[str]] = {}
    for course, prereq in prerequisites:
        needs.setdefault(course, set()).add(prereq)
    cycle = _cycle(needs)
    if cycle:
        return [
            f"Estas materias se exigen en círculo: {' → '.join(cycle)}. "
            "Nadie podría cursar la primera; quita uno de esos prerrequisitos."
        ]

    partners: Dict[str, Set[str]] = {}
    for course, co_req in co_requisites:
        partners.setdefault(course, set()).add(co_req)
        partners.setdefault(co_req, set()).add(course)
    block: Dict[str, str] = {}
    for code in sorted(partners):
        if code in block:
            continue
        block[code] = code
        pending = [code]
        while pending:
            for partner in partners[pending.pop()]:
                if partner not in block:
                    block[partner] = code
                    pending.append(partner)

    errors: List[str] = []
    links: Dict[Tuple[str, str], Tuple[str, str]] = {}
    for course, prereq in sorted(set(prerequisites)):
        ends = (block.get(prereq, prereq), block.get(course, course))
        if ends[0] == ends[1]:
            errors.append(
                f"{prereq} y {course} van en el mismo semestre por ser corequisitos, pero {course} "
                f"también exige aprobar {prereq} antes. Quita una de las dos relaciones."
            )
        links.setdefault(ends, (course, prereq))
    if errors:
        return errors

    merged: Dict[str, Set[str]] = {}
    for prereq_block, course_block in links:
        merged.setdefault(course_block, set()).add(prereq_block)
    steps = [links[ends] for ends in pairwise(_cycle(merged))]
    if not steps:
        return []
    requires = [f"{course} exige aprobar {prereq} antes" for course, prereq in steps]
    together = [
        f"{min(course, prereq)} y {max(course, prereq)} van en el mismo semestre"
        for (course, _), (_, prereq) in zip(steps, steps[1:] + steps[:1])
        if course != prereq
    ]
    return [
        f"Estas relaciones se contradicen: {'; '.join(requires + together)}. "
        "Ninguna ruta puede cumplirlas todas; quita una."
    ]


def validate_curriculum(data: Dict[str, object]) -> List[str]:
    """Valida un currículo serializado y retorna lo que impide planificar.

    Args:
        data: Contenido del archivo JSON, en el formato de
            ``PrereqGraph.to_dict``.

    Returns:
        Lista de mensajes de error; vacía si el currículo es válido.

    Complejidad: O(V log V + E log E), acotada por MAX_COURSES y MAX_RELATIONS.
    """
    if not isinstance(data, dict) or "courses" not in data:
        return ["El archivo debe ser un objeto JSON con la lista de materias en «courses»."]
    errors: List[str] = []
    entries = _items(data, "courses", errors)
    prerequisites = _items(data, "prerequisites", errors)
    co_requisites = _items(data, "co_requisites", errors)
    rules = _items(data, "elective_groups", errors)
    declared = [
        (entry, entry["co_requisites"])
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("co_requisites"), list)
    ]
    relations = len(prerequisites) + len(co_requisites) + sum(len(items) for _, items in declared)
    for amount, limit, what in (
        (len(entries), MAX_COURSES, "materias"),
        (relations, MAX_RELATIONS, "relaciones entre materias"),
        (len(rules), MAX_COURSES, "grupos de electivas"),
    ):
        if amount > limit:
            return [f"El plan tiene {amount} {what} y el máximo es {limit}. Sube un solo programa por archivo."]
    oversized = _oversized(
        data,
        [
            (entries, ("code", "name", "area", "elective_group")),
            (prerequisites, ("course", "prereq")),
            (co_requisites, ("course", "co_req")),
            (rules, ("name",)),
        ],
        declared,
    )
    if oversized:
        return _shorten(oversized)

    errors.extend(_program_errors(data))
    codes: Set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            errors.append(f"Materia #{index}: debe ser un objeto entre llaves {{ }}; {_got(entry)}.")
            continue
        code = _code(entry.get("code"))
        if not code:
            errors.append(f"Materia #{index}: escribe su código («code») como texto entre comillas; {_got(entry.get('code'))}.")
            continue
        if code in codes:
            errors.append(f"{code}: el código está repetido. Cada materia necesita uno distinto.")
        codes.add(code)
        errors.extend(_course_errors(code, entry))
        if not isinstance(entry.get("co_requisites", []), list):
            errors.append(
                f"{code}: «co_requisites» debe ser una lista entre corchetes [ ]; "
                f"{_got(entry['co_requisites'])}. Si no tiene, usa []."
            )
    errors.extend(_elective_errors(rules, entries))

    prereq_edges = _edges(prerequisites, "prereq", "Prerrequisito", codes, errors)
    co_edges = _edges(co_requisites, "co_req", "Corequisito", codes, errors)
    declared_edges: List[Tuple[str, str]] = []
    for entry, items in declared:
        code = _code(entry.get("code"))
        for co_req in items if code else []:
            if _code(co_req):
                declared_edges.append((code, _code(co_req)))
            else:
                errors.append(f"{code}: en «co_requisites» cada código va como texto entre comillas; {_got(co_req)}.")
    co_edges += _known(declared_edges, "Corequisito", codes, errors)
    return _shorten(errors + _order_errors(prereq_edges, co_edges))


def curriculum_warnings(data: Dict[str, object]) -> List[str]:
    """Retorna avisos que no impiden planificar un currículo válido.

    Args:
        data: Contenido del archivo JSON. Si tiene errores según
            ``validate_curriculum``, no se emiten avisos.

    Returns:
        Lista de avisos; vacía si no hay nada que revisar.
    """
    if validate_curriculum(data):
        return []
    graph = PrereqGraph.from_dict(data)
    if not graph.courses:
        return ["El plan no tiene materias."]
    warnings: List[str] = []
    for code, course in graph.courses.items():
        for prereq in sorted(graph.get_prerequisites(code)):
            before = graph.courses[prereq].semester
            if before and course.semester and before >= course.semester:
                warnings.append(
                    f"{code} (semestre {course.semester}) exige aprobar antes {prereq} (semestre {before}): "
                    "no podrás seguir el orden sugerido tal cual."
                )
        for co_req in sorted(graph.get_co_requisites(code)):
            other = graph.courses[co_req].semester
            if code < co_req and other and course.semester and other != course.semester:
                warnings.append(
                    f"{code} y {co_req} van en el mismo semestre, pero el plan las sugiere en "
                    f"semestres distintos ({course.semester} y {other})."
                )
        if course.required and course.elective_group:
            warnings.append(
                f"{code} está en el grupo de electivas «{course.elective_group}» y también aparece "
                "como obligatoria. La contamos como obligatoria."
            )
    groups = {c.elective_group for c in graph.courses.values() if c.elective_group and not c.required}
    warnings.extend(
        f"El grupo de electivas «{group}» no dice cuántas materias debes elegir. "
        "Agrega ese número en «elective_groups»."
        for group in sorted(groups - graph.elective_groups.keys())
    )
    return warnings
