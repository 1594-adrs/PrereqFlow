"""Estado único de la aplicación: plan activo, avance, tope, ruta y supuestos.

Vive en ``st.session_state`` y se copia a la URL con códigos, no con
etiquetas. Todo lo que llega de fuera (URL o archivo) pasa por
``read_choices`` o ``parse_plan``. Los grafos en caché se comparten entre
sesiones: editar un plan crea otro, nunca modifica el que está en uso.
"""

import hashlib
import json
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

import streamlit as st

from .diagnosis import Finding, diagnose
from .graph import PrereqGraph
from .routes import (
    ASSUMED_COMFORTABLE_CREDITS, ASSUMED_LOAD_EFFECT, CREDIT_HOURS, Assumptions, Route, compute_routes, simulate_repeat,
)
from .simulation import MAX_FAILURE, MAX_LOAD_EFFECT, effective_failure
from .style import number
from .validation import MAX_CREDIT_CAP, curriculum_warnings, validate_curriculum

ROOT = Path(__file__).resolve().parent.parent
UTP = "utp"
PLAN_FILES = {
    UTP: ROOT / "data" / "utp_sistemas.json",
    **{path.stem: path for path in sorted((ROOT / "examples").glob("*.json"))},
}
ROUTE_NAMES = {"fast": "Rápida", "balanced": "Equilibrada", "safe": "Segura"}
DEFAULT_CAP = 18
MAX_PERCENT = round(MAX_FAILURE * 100)
MAX_LOAD_PERCENT = round(MAX_LOAD_EFFECT * 100)
WEEKS = (12, 24)
MAX_FILE_KB = 256
SHARED_PLANS = 64
OWN_PLANS = 4
CACHED_ROUTES = 128
EDITED = ", con tus cambios"
SHARED_LABEL = "Plan compartido por enlace"
PROGRESS_FORMAT = "prereqflow-avance"
LOAD_ORIGIN = (
    "El valor de partida lo elegimos nosotros y no es una estimación: los estudios que encontramos no miden la "
    "reprobación por crédito y varios no hallan efecto."
)


@dataclass(frozen=True)
class Choices:
    """Lo que decide el estudiante sobre un plan. Los porcentajes son supuestos suyos."""
    credit_cap: int
    completed: Tuple[str, ...] = ()
    electives: Tuple[str, ...] = ()
    route: str = "balanced"
    default_failure: int = 10
    failure: Tuple[Tuple[str, int], ...] = ()
    weeks: int = 16
    starts_odd: bool = True
    comfortable_credits: int = ASSUMED_COMFORTABLE_CREDITS
    load_effect: int = round(ASSUMED_LOAD_EFFECT * 100)

    def assumptions(self) -> Assumptions:
        return Assumptions(
            default_failure=self.default_failure / 100,
            failure={code: percent / 100 for code, percent in self.failure},
            weekly_hours_per_credit=CREDIT_HOURS / self.weeks,
            comfortable_credits=self.comfortable_credits,
            load_effect=self.load_effect / 100,
        )

    def loaded_failure(self, credits: int) -> str:
        """Porcentaje de reprobar una materia sin editar en un semestre de esos créditos."""
        loaded = effective_failure([self.default_failure / 100], [credits], self.comfortable_credits, self.load_effect / 100)
        return number(100 * float(loaded[0, 0]))


# El motor ocupa la CPU: dos cálculos a la vez dejan respirar a las demás sesiones.
_ENGINE = threading.Semaphore(2)


def cap_bounds(graph: PrereqGraph) -> Tuple[int, int]:
    """Topes que se pueden pedir: desde el que admite las materias que van juntas hasta 40."""
    low, seen = 1, set()
    for start in graph.courses:
        together, stack = 0, [start]
        while stack:
            code = stack.pop()
            if code not in seen:
                seen.add(code)
                together += graph.courses[code].credits
                stack.extend(graph.get_co_requisites(code))
        low = max(low, together)
    return min(low, MAX_CREDIT_CAP), MAX_CREDIT_CAP


def default_cap(graph: PrereqGraph) -> int:
    low, high = cap_bounds(graph)
    return min(max(graph.credit_cap or DEFAULT_CAP, low), high)


def cap_origin(graph: PrereqGraph) -> str:
    """De dónde sale el tope con el que se abre el plan."""
    cap = default_cap(graph)
    if graph.credit_cap and cap != graph.credit_cap:
        return f"El plan trae {graph.credit_cap}, pero hay materias que van juntas y suman {cap}"
    if cap != graph.credit_cap:
        return f"{cap} es un supuesto: el plan no dice cuántos se pueden matricular"
    loads: Dict[int, int] = {}
    for course in graph.courses.values():
        if course.required and course.semester:
            loads[course.semester] = loads.get(course.semester, 0) + course.credits
    if cap == max(loads.values(), default=0):
        return f"{cap} es lo que suma el semestre más cargado del plan, no un límite oficial de matrícula"
    return f"{cap} es el que trae el plan; confirma en tu programa si es el oficial"


def load_rule(choices: Choices) -> str:
    """Qué hace la carga con la probabilidad de reprobar, con un ejemplo del propio estudiante."""
    if not choices.load_effect:
        return "La carga del semestre no influye en la probabilidad de reprobar."
    if choices.credit_cap <= choices.comfortable_credits:
        return f"Tu tope no pasa de {choices.comfortable_credits} créditos, así que la carga no cambia tu riesgo."
    example = replace(choices, default_failure=choices.default_failure or Choices.default_failure)
    return (
        f"Hasta {choices.comfortable_credits} créditos por semestre la carga no influye. En uno de {choices.credit_cap}, "
        f"una materia con {example.default_failure} % de probabilidad de reprobar pasa a "
        f"{example.loaded_failure(choices.credit_cap)} %."
    )


def _whole(values: Sequence[str], low: int, high: int, default: int) -> int:
    text = values[0] if values else ""
    if not (text.isascii() and text.isdigit() and len(text) <= 3):
        return default
    return min(max(int(text), low), high)


def _units(graph: PrereqGraph) -> set:
    slots = {f"{name}#{n}" for name, rule in graph.elective_groups.items() for n in range(1, rule.required + 1)}
    return slots | set(graph.courses)


def read_choices(graph: PrereqGraph, params: Mapping[str, Sequence[str]]) -> Choices:
    """Interpreta parámetros no confiables; lo que no reconoce toma su valor por defecto."""
    low, high = cap_bounds(graph)
    completed = {code for code in params.get("a", ()) if code in graph.courses}
    electives = {code for code in params.get("e", ()) if code in graph.courses and not graph.courses[code].required}
    route = next(iter(params.get("r", ())), "")
    default_failure = _whole(params.get("p", ()), 0, MAX_PERCENT, Choices.default_failure)
    units = _units(graph)
    failure = {}
    for item in params.get("f", ()):
        code, _, percent = item.rpartition(":")
        value = _whole([percent], 0, MAX_PERCENT, default_failure)
        if code in units and value != default_failure:
            failure[code] = value
    return Choices(
        credit_cap=_whole(params.get("t", ()), low, high, default_cap(graph)),
        completed=tuple(sorted(completed)),
        electives=tuple(sorted(electives - completed)),
        route=route if route in ROUTE_NAMES else Choices.route,
        default_failure=default_failure,
        failure=tuple(sorted(failure.items())),
        weeks=_whole(params.get("w", ()), *WEEKS, Choices.weeks),
        starts_odd=list(params.get("n", ())) != ["2"],
        comfortable_credits=_whole(params.get("c", ()), 1, MAX_CREDIT_CAP, Choices.comfortable_credits),
        load_effect=_whole(params.get("i", ()), 0, MAX_LOAD_PERCENT, Choices.load_effect),
    )


def write_choices(graph: PrereqGraph, choices: Choices) -> Dict[str, List[str]]:
    """Inversa de ``read_choices``; omite lo que está en su valor por defecto."""
    base = Choices(default_cap(graph))
    params = {
        "a": list(choices.completed),
        "e": list(choices.electives),
        "t": [str(choices.credit_cap)] if choices.credit_cap != base.credit_cap else [],
        "r": [choices.route] if choices.route != base.route else [],
        "p": [str(choices.default_failure)] if choices.default_failure != base.default_failure else [],
        "f": [f"{code}:{percent}" for code, percent in choices.failure],
        "w": [str(choices.weeks)] if choices.weeks != base.weeks else [],
        "n": [] if choices.starts_odd else ["2"],
        "c": [str(choices.comfortable_credits)] if choices.comfortable_credits != base.comfortable_credits else [],
        "i": [str(choices.load_effect)] if choices.load_effect != base.load_effect else [],
    }
    return {key: values for key, values in params.items() if values}


def dump_progress(graph: PrereqGraph, choices: Choices) -> str:
    content = {"format": PROGRESS_FORMAT, "program": graph.program, "choices": write_choices(graph, choices)}
    return json.dumps(content, ensure_ascii=False, indent=2)


def _json(raw: bytes) -> object:
    if len(raw) > MAX_FILE_KB * 1024:
        raise ValueError(f"El archivo pesa más de {MAX_FILE_KB} KB, el máximo que abrimos.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("El archivo tiene caracteres dañados. Vuelve a escribir los nombres con tildes o símbolos raros.") from None
    except (ValueError, RecursionError):
        raise ValueError("El archivo no es un JSON válido. Revisa que lo hayas descargado completo.") from None
    return data


def parse_progress(graph: PrereqGraph, raw: bytes) -> Tuple[Choices, int]:
    """Avance leído de un archivo y cuántas de sus materias no existen en el plan.

    Raises:
        ValueError: Si el archivo no es un avance descargado de PrereqFlow.
    """
    data = _json(raw)
    params = data.get("choices") if isinstance(data, dict) and data.get("format") == PROGRESS_FORMAT else None
    if not isinstance(params, dict) or not all(
        isinstance(values, list) and all(isinstance(value, str) for value in values) for values in params.values()
    ):
        raise ValueError("Este archivo no es un avance de PrereqFlow. Sube el que descargaste en esta página.")
    codes = {*params.get("a", ()), *params.get("e", ())}
    return read_choices(graph, params), len(codes - set(graph.courses))


def parse_plan(raw: bytes) -> Dict[str, object]:
    """Contenido de un plan subido, ya validado y sin metadatos que la aplicación no usa.

    Raises:
        ValueError: Con una línea por cada error que impide planificar.
    """
    data = _json(raw)
    errors = validate_curriculum(data)
    if not errors and not data["courses"]:
        errors = ["El plan no tiene materias."]
    if errors:
        raise ValueError("\n".join(errors))
    for course in data["courses"]:
        status = (course.get("metadata") or {}).get("requisite_status")
        course["metadata"] = {"requisite_status": status} if isinstance(status, str) else {}
    data["source"] = {
        key: value for key, value in (data.get("source") or {}).items()
        if isinstance(value, str) or isinstance(value, list) and all(isinstance(item, str) for item in value)
    }
    return data


class SharedPlans:
    """Planes que se abren con un enlace: salen los menos usados y ninguna sesión ocupa más de ``OWN_PLANS``."""

    def __init__(self) -> None:
        self._plans: Dict[str, Tuple[str, set]] = {}
        self._lock = threading.Lock()

    def get(self, plan_id: str) -> Optional[str]:
        with self._lock:
            if plan_id not in self._plans:
                return None
            self._plans[plan_id] = self._plans.pop(plan_id)
            return self._plans[plan_id][0]

    def add(self, plan_id: str, text: str, owner: object) -> None:
        with self._lock:
            _, owners = self._plans.pop(plan_id, (text, set()))
            self._plans[plan_id] = (text, owners | {owner})
            while len(self._plans) > SHARED_PLANS:
                del self._plans[next(iter(self._plans))]

    def release(self, plan_id: str, owner: object) -> None:
        """Quita el plan si nadie más lo subió."""
        with self._lock:
            if plan_id in self._plans:
                self._plans[plan_id][1].discard(owner)
                if not self._plans[plan_id][1]:
                    del self._plans[plan_id]


@st.cache_resource(show_spinner=False)
def _shared_plans() -> SharedPlans:
    return SharedPlans()


@st.cache_resource(show_spinner=False, max_entries=SHARED_PLANS)
def _graph(plan_id: str, _text: Optional[str]) -> PrereqGraph:
    text = _text if _text is not None else PLAN_FILES[plan_id].read_text(encoding="utf-8")
    return PrereqGraph.from_dict(json.loads(text))


def load_plan(plan_id: str) -> PrereqGraph:
    return _graph(plan_id, None if plan_id in PLAN_FILES else st.session_state.own_plans[plan_id][1])


def plan_label() -> str:
    """De dónde sale el plan activo."""
    if st.session_state.plan_id == UTP:
        return "Plan de la Universidad Tecnológica de Pereira"
    if st.session_state.plan_id in PLAN_FILES:
        return "Ejemplo ilustrativo, no es un plan oficial"
    return st.session_state.own_plans[st.session_state.plan_id][0]


def is_distributed() -> bool:
    """Si el plan activo viene con la aplicación; los demás declaran sus propias fuentes."""
    return st.session_state.plan_id in PLAN_FILES


def start() -> None:
    """Prepara el estado: la URL solo se lee al abrir la sesión; después manda la sesión."""
    if "choices" not in st.session_state:
        st.session_state.own_plans, st.session_state.saved, st.session_state.owner = {}, {}, object()
        params = {key: st.query_params.get_all(key) for key in st.query_params}
        plan_id = next(iter(params.get("plan", ())), UTP)
        if plan_id not in PLAN_FILES:
            text = _shared_plans().get(plan_id)
            if text is None:
                st.toast("Ese plan ya no está en el servidor. Abrimos el de la UTP; súbelo de nuevo en Programa.")
                plan_id, params = UTP, {}
            else:
                st.session_state.own_plans[plan_id] = (SHARED_LABEL, text)
        st.session_state.plan_id = plan_id
        st.session_state.choices = read_choices(load_plan(plan_id), params)
    params = write_choices(graph(), st.session_state.choices)
    if st.session_state.plan_id != UTP:
        params["plan"] = [st.session_state.plan_id]
    if params != {key: st.query_params.get_all(key) for key in st.query_params}:
        st.query_params.from_dict(params)


def graph() -> PrereqGraph:
    """Plan activo. Es compartido: solo lectura."""
    return load_plan(st.session_state.plan_id)


def choices() -> Choices:
    return st.session_state.choices


def update(**changes: object) -> None:
    """Único punto de escritura; normaliza lo que cambió."""
    for key in ("completed", "electives"):
        if key in changes:
            changes[key] = tuple(sorted(set(changes[key])))
    result = replace(choices(), **changes)
    done = set(result.completed)
    st.session_state.choices = replace(
        result,
        electives=tuple(code for code in result.electives if code not in done),
        failure=tuple(item for item in result.failure if item[1] != result.default_failure),
    )


def mark(codes: Iterable[str], done: bool) -> None:
    """Marca o desmarca materias aprobadas sobre el avance del momento, no el de cuando se dibujó el botón."""
    current = set(choices().completed)
    update(completed=current | set(codes) if done else current - set(codes))


def sync(key: str, value: object) -> None:
    """Pone el valor del estado en un widget solo si difiere: reenviarlo pisaría un clic más reciente."""
    if key not in st.session_state or st.session_state[key] != value:
        st.session_state[key] = value


def set_failure(code: str, percent: int) -> None:
    update(failure=tuple(sorted({**dict(choices().failure), code: percent}.items())))


def failure_reset() -> None:
    """Botón que devuelve todas las materias al supuesto general, si alguna cambió."""
    if choices().failure:
        st.button(
            f"Volver a {choices().default_failure} % en todas las materias", on_click=update, kwargs={"failure": ()}
        )


def open_plan(plan_id: str) -> None:
    """Cambia de plan y guarda el avance del anterior para cuando se vuelva a él."""
    st.session_state.saved[st.session_state.plan_id] = choices()
    st.session_state.plan_id = plan_id
    st.session_state.choices = st.session_state.saved.get(plan_id) or read_choices(graph(), {})


def add_plan(data: Mapping[str, object], label: str, keep_choices: bool = False) -> None:
    """Abre un plan validado y lo deja en memoria, nunca en disco. La sesión conserva el activo y los 3 últimos."""
    text = json.dumps(data, ensure_ascii=False)
    plan_id = "p" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    own, owner = st.session_state.own_plans, st.session_state.owner
    params = write_choices(graph(), choices())
    own.pop(plan_id, None)
    own[plan_id] = (label, text)
    _shared_plans().add(plan_id, text, owner)
    open_plan(plan_id)
    for old in list(own)[:-OWN_PLANS]:
        del own[old]
        st.session_state.saved.pop(old, None)
        _shared_plans().release(old, owner)
    if keep_choices:
        st.session_state.choices = read_choices(graph(), params)


@st.cache_resource(show_spinner="Calculando tus rutas", max_entries=CACHED_ROUTES)
def _routes(plan_id: str, key: Choices, _graph: PrereqGraph) -> Union[Tuple[Route, ...], str]:
    """Las rutas, o el motivo por el que no hay: el error también se guarda para no recalcularlo en cada recarga."""
    with _ENGINE:
        try:
            return compute_routes(
                _graph, key.completed, key.electives, key.credit_cap, key.assumptions(), key.starts_odd
            )
        except ValueError as error:
            return str(error)


def routes() -> Tuple[Route, ...]:
    """Las tres rutas del estado actual.

    Raises:
        ValueError: Si no hay ninguna ruta posible; el mensaje dice qué cambiar.
    """
    result = _routes(st.session_state.plan_id, replace(choices(), route="balanced"), graph())
    if isinstance(result, str):
        raise ValueError(result)
    return result


def current_route() -> Route:
    return next(route for route in routes() if route.id == choices().route)


@st.cache_resource(show_spinner=False, max_entries=CACHED_ROUTES)
def _repeat(plan_id: str, key: Choices, code: str, _graph: PrereqGraph, _route: Route) -> Route:
    with _ENGINE:
        return simulate_repeat(
            _graph, _route, code, key.completed, key.electives, key.credit_cap, key.assumptions(), key.starts_odd
        )


def repeat(code: str) -> Route:
    """La ruta elegida si ``code`` se reprueba una vez."""
    return _repeat(st.session_state.plan_id, choices(), code, graph(), current_route())


@st.cache_resource(show_spinner=False, max_entries=SHARED_PLANS)
def _report(plan_id: str, _graph: PrereqGraph) -> Tuple[List[str], List[Finding]]:
    with _ENGINE:
        return curriculum_warnings(_graph.to_dict()), diagnose(_graph)


def report() -> Tuple[List[str], List[Finding]]:
    """Avisos y diagnóstico del plan activo."""
    return _report(st.session_state.plan_id, graph())


def edit_plan(data: Dict[str, object]) -> None:
    """Abre una versión corregida del plan activo y conserva el avance.

    Raises:
        ValueError: Con una línea por cada error que impide planificar.
    """
    errors = validate_curriculum(data)
    if errors:
        raise ValueError("\n".join(errors))
    add_plan(data, plan_label().removesuffix(EDITED) + EDITED, keep_choices=True)


def with_course(
    graph: PrereqGraph, entry: Mapping[str, object], prerequisites: Sequence[str], co_requisites: Sequence[str],
    confirmed: bool,
) -> Dict[str, object]:
    """El plan con una materia nueva o cambiada. Un prerrequisito que se agrega sin confirmar es un supuesto."""
    code = str(entry["code"])
    known = {prereq for prereq in graph.get_prerequisites(code) if (code, prereq) not in graph.assumed_prerequisites}
    data = without_course(graph, code, keep_dependents=True)
    fresh = {**entry, "co_requisites": sorted(co_requisites)}
    position = list(graph.courses).index(code) if code in graph.courses else len(data["courses"])
    data["courses"].insert(position, fresh)
    data["prerequisites"] += [
        {"course": code, "prereq": prereq, **({} if confirmed or prereq in known else {"assumed": True})}
        for prereq in sorted(prerequisites)
    ]
    return data


def without_course(graph: PrereqGraph, code: str, keep_dependents: bool = False) -> Dict[str, object]:
    """El plan sin una materia ni sus relaciones."""
    data = graph.to_dict()
    data["courses"] = [
        {**course, "co_requisites": [other for other in course["co_requisites"] if other != code]}
        for course in data["courses"] if course["code"] != code
    ]
    data["prerequisites"] = [
        edge for edge in data["prerequisites"]
        if edge["course"] != code and (keep_dependents or edge["prereq"] != code)
    ]
    data["co_requisites"] = [edge for edge in data["co_requisites"] if code not in (edge["course"], edge["co_req"])]
    return data


def with_rule(graph: PrereqGraph, name: str, required: int, assumed: bool) -> Dict[str, object]:
    """El plan con otra regla para un grupo de electivas."""
    data = graph.to_dict()
    rules = [rule for rule in data["elective_groups"] if rule["name"] != name]
    data["elective_groups"] = rules + [{"name": name, "required": required, "assumed": assumed}]
    return data


def pending_requisites(graph: PrereqGraph, completed: Iterable[str]) -> Dict[str, List[str]]:
    """Materias aprobadas cuyos prerrequisitos no lo están."""
    done = set(completed)
    return {
        code: missing for code in sorted(done)
        if (missing := sorted(graph.get_prerequisites(code) - done))
    }


def required_units(graph: PrereqGraph) -> Tuple[int, int, int, int]:
    """Materias y créditos: aprobados que cuentan para el grado y total exigido."""
    done = set(choices().completed)
    total = credits = count = earned = 0
    for code, course in graph.courses.items():
        if course.required:
            total += 1
            credits += course.credits
            count += code in done
            earned += course.credits * (code in done)
    for name, rule in graph.elective_groups.items():
        members = [c for c in graph.courses.values() if c.elective_group == name and not c.required]
        passed = sorted((c.credits for c in members if c.code in done), reverse=True)[:rule.required]
        rest = sorted(c.credits for c in members if c.code not in done)[:rule.required - len(passed)]
        total += rule.required
        count += len(passed)
        credits += sum(passed) + sum(rest)
        earned += sum(passed)
    return count, total, earned, credits
