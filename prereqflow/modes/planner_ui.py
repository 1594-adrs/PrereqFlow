"""Modo Planificador — interfaz de generación y visualización del plan de estudios.

Proporciona la interfaz de Streamlit para configurar parámetros,
generar el plan semestral, marcar las materias críticas por holgura,
simular la reprobación de una materia, comparar los modos de
planificación y consultar el grafo y la información de cada asignatura.
"""

import html as html_lib
import json
import math
from typing import Dict, List, Optional, Tuple

import streamlit as st

from ..critical_path import FailureImpact, plan_slack, shifted_loads, simulate_failure
from ..graph import PrereqGraph
from ..models import Course
from ..optimizer import compare_plans
from ..planner import generate_study_plan
from ..utils import course_label, course_select_options, required_only
from ..visualization import SLACK_COLORS, SLACK_LABELS, render_graph, slack_level, slack_text

PLAN_MODES = {
    "Óptimo (ILP)": "optimal",
    "Balanceado": "balanced",
    "Rápido": "fast",
    "Bajo riesgo": "low_risk",
}
MODE_CAPTIONS = [
    "Menos semestres posibles y carga pareja (programación entera)",
    "Sigue el semestre sugerido del plan oficial",
    "Primero las materias que desbloquean más",
    "Primero las materias de menor dificultad",
]
MODE_NAMES = {key: label for label, key in PLAN_MODES.items()}

LANES_CSS = """
<style>
.pf-legend.pf-legend,.pf-lanes.pf-lanes,.pf-chips.pf-chips{margin:0;padding:0;list-style:none}
.pf-legend li,.pf-lanes>li,.pf-chips>li{margin-left:0}
.pf-legend{display:flex;flex-wrap:wrap;gap:.5rem 1.5rem;margin:0;padding:0;list-style:none;font-size:.875rem}
.pf-legend li{display:flex;align-items:center;gap:.5rem;margin:0}
.pf-swatch{width:.875rem;height:.875rem;border-radius:3px;flex:none;background:var(--c)}
.pf-swatch.critical{box-shadow:inset 0 0 0 2px #023047}
.pf-lanes{list-style:none;margin:0;padding:0}
.pf-lane{display:grid;grid-template-columns:8.5rem 1fr;gap:1rem;margin:0;padding:.75rem 0;border-top:1px solid rgba(128,128,128,.3)}
.pf-lane:last-child{border-bottom:1px solid rgba(128,128,128,.3)}
.pf-lane h4{margin:0;padding:0;font-size:1rem;font-weight:700;line-height:1.3}
.pf-load{display:block;font-size:.875rem;opacity:.8;font-variant-numeric:tabular-nums}
.pf-load.over{opacity:1;font-weight:700}
.pf-chips{display:flex;flex-wrap:wrap;gap:.5rem;margin:0;padding:0;list-style:none}
.pf-chip{display:flex;flex-direction:column;gap:.125rem;width:15rem;margin:0;padding:.375rem .625rem .4375rem;border-radius:6px;border-left:4px solid var(--c);background:color-mix(in srgb,var(--c) 18%,transparent);font-size:.875rem;line-height:1.3}
.pf-chip.critical{box-shadow:inset 0 0 0 1px var(--c)}
.pf-code{font-weight:700;font-variant-numeric:tabular-nums}
.pf-meta{opacity:.82;font-variant-numeric:tabular-nums}
.pf-chip.critical .pf-meta b{font-weight:700}
.pf-chip.failed{outline:2px dashed currentColor;outline-offset:2px}
.pf-move{font-weight:700}
.pf-note{margin:0;font-size:.875rem;opacity:.82}
@media (max-width:640px){.pf-lane{grid-template-columns:1fr;gap:.5rem}.pf-lane header{display:flex;gap:.75rem;align-items:baseline}.pf-load{display:inline}.pf-chip{width:100%}}
</style>
"""


def _graph_key(graph: PrereqGraph) -> str:
    return json.dumps(graph.to_dict(), sort_keys=True, ensure_ascii=False, default=list)


@st.cache_data(show_spinner=False, max_entries=64)
def _cached_plan(
    graph_json: str, max_credits: int, max_semesters: int, mode: str, completed: Tuple[str, ...]
) -> Tuple[Optional[List[List[str]]], Optional[str]]:
    graph = PrereqGraph.from_dict(json.loads(graph_json))
    try:
        plan = generate_study_plan(graph, max_credits, max_semesters, mode, list(completed))
    except ValueError as exc:
        return None, str(exc)
    return [[course.code for course in semester] for semester in plan], None


@st.cache_data(show_spinner=False, max_entries=64)
def _cached_comparison(
    graph_json: str, max_credits: int, max_semesters: int, completed: Tuple[str, ...]
) -> Dict[str, Dict[str, object]]:
    graph = PrereqGraph.from_dict(json.loads(graph_json))
    return compare_plans(graph, max_credits, max_semesters, list(completed))


def plan_error_message(error: str, max_credits: int, max_semesters: int) -> str:
    """Traduce un error del planificador a una indicación accionable."""
    if "semester limit" in error:
        return (
            f"El plan no cabe en {max_semesters} semestres con {max_credits} créditos por semestre. "
            "Sube el tope de créditos o el máximo de semestres en la barra lateral."
        )
    if "maximum credit limit" in error:
        return f"Hay materias con más de {max_credits} créditos. Sube el tope de créditos por semestre."
    return f"No se pudo generar el plan: {error}"


def _escape(text: object) -> str:
    return html_lib.escape(str(text), quote=True)


def legend_html() -> str:
    """Leyenda de colores de holgura con su significado en texto."""
    items = "".join(
        f'<li><span class="pf-swatch {level}" style="--c:{SLACK_COLORS[level]}" aria-hidden="true"></span>'
        f"{_escape(SLACK_LABELS[level])}</li>"
        for level in ("critical", "tight", "loose")
    )
    return f'{LANES_CSS}<ul class="pf-legend" aria-label="Leyenda de holgura">{items}</ul>'


def plan_lanes_html(
    plan: List[List[Course]],
    slack: Dict[str, int],
    max_credits: int,
    impact: Optional[FailureImpact] = None,
    failed: Optional[str] = None,
) -> str:
    """HTML del plan por semestres con cada materia marcada por holgura.

    Args:
        plan: Cursos por semestre.
        slack: Holgura por curso (``plan_slack``).
        max_credits: Tope de créditos, para marcar semestres excedidos.
        impact: Simulación de reprobación a anotar, si existe.
        failed: Curso reprobado en la simulación.

    Returns:
        Fragmento HTML (estilos + lista ordenada de semestres).
    """
    delayed = impact.delayed if impact else {}
    loads = shifted_loads(plan, impact) if impact else {}
    first_shifted = delayed[failed][0] + 1 if failed in delayed else 1
    lanes = []
    for index, semester in enumerate(plan, start=1):
        credits = sum(course.credits for course in semester)
        load = f"{credits} créditos"
        over = ""
        if index >= first_shifted and index in loads and loads[index] != credits:
            over = " over" if loads[index] > max_credits else ""
            load += f", {loads[index]} si repruebas"
        chips = []
        for course in semester:
            value = slack.get(course.code)
            level = slack_level(value)
            classes = f"pf-chip {level}"
            move = ""
            if course.code == failed:
                classes += " failed"
                move = f'<span class="pf-move">Reprobada: la repites en S{delayed[course.code][1]}</span>'
            elif course.code in delayed:
                move = f'<span class="pf-move">Se corre a S{delayed[course.code][1]}</span>'
            chips.append(
                f'<li class="{classes}" style="--c:{SLACK_COLORS[level]}">'
                f'<span><span class="pf-code">{_escape(course.code)}</span> {_escape(course.name)}</span>'
                f'<span class="pf-meta">{course.credits} cr, <b>{_escape(slack_text(value))}</b></span>'
                f"{move}</li>"
            )
        if not semester:
            chips.append('<li class="pf-note">Ninguna materia pendiente se ofrece este semestre</li>')
        lanes.append(
            f'<li class="pf-lane"><header><h4>Semestre {index}</h4>'
            f'<span class="pf-load{over}">{load}</span></header>'
            f'<ul class="pf-chips">{"".join(chips)}</ul></li>'
        )
    for index in sorted({new for _, new in delayed.values()} - set(range(1, len(plan) + 1))):
        moved = sorted(code for code, (_, new) in delayed.items() if new == index)
        lanes.append(
            f'<li class="pf-lane"><header><h4>Semestre {index}</h4>'
            f'<span class="pf-load">nuevo, {loads.get(index, 0)} créditos</span></header>'
            f'<ul class="pf-chips"><li class="pf-note">Llegan aquí: {_escape(", ".join(moved))}</li></ul></li>'
        )
    return f'{LANES_CSS}<ol class="pf-lanes" aria-label="Plan por semestres">{"".join(lanes)}</ol>'


def comparison_rows(
    stats: Dict[str, Dict[str, object]], selected: str, max_semesters: int
) -> List[Dict[str, object]]:
    """Filas de la tabla de comparación de modos (orden de ``PLAN_MODES``).

    Args:
        stats: Resultado de ``compare_plans``.
        selected: Modo mostrado en pantalla.
        max_semesters: Límite usado, para el texto de los modos sin plan.

    Returns:
        Lista de filas con modo, semestres, desviación de créditos y nota.
    """
    rows = []
    for label, key in PLAN_MODES.items():
        entry = stats.get(key)
        if entry is None:
            continue
        semesters = entry["semesters"]
        variance = entry["credit_variance"]
        if semesters is None:
            note = f"Sin plan en {max_semesters} semestres"
        elif key == "optimal" and entry.get("optimal"):
            note = "Óptimo demostrado"
        elif key == "optimal":
            note = f"Sin demostrar: muestra {MODE_NAMES.get(str(entry.get('fallback')), 'la mejor heurística')}"
        else:
            note = "Heurística"
        rows.append({
            "Modo": f"{label} (en pantalla)" if key == selected else label,
            "Semestres": semesters,
            "Desviación de créditos": None if variance is None else round(math.sqrt(float(variance)), 1),
            "Resultado": note,
        })
    return rows


def render_course_info(graph: PrereqGraph, selected_course: str) -> None:
    """Muestra información detallada de una asignatura seleccionada."""
    if not selected_course or selected_course not in graph.courses:
        return
    selected = graph.courses[selected_course]
    prereqs = graph.get_prerequisites(selected_course)
    co_reqs = graph.get_co_requisites(selected_course)
    dependents = graph.get_dependents(selected_course)
    _opts_info = course_select_options(graph)
    st.write(f"**Área:** {selected.area or 'N/A'}")
    st.write(f"**Semestre sugerido:** {selected.semester or 'N/A'}")
    if selected.semester_offered is not None:
        st.write(f"**Semestres ofrecidos:** {', '.join(str(s) for s in selected.semester_offered)}")
    if selected.min_completed_credits is not None:
        st.write(f"**Requisito de créditos aprobados:** {selected.min_completed_credits}")
    if selected.elective_group:
        st.write(f"**Grupo electivo:** {selected.elective_group}")
    if not selected.required:
        st.write("**Tipo:** Electiva")
    st.write(f"**Prerrequisitos:** {', '.join(_opts_info.get(p, p) for p in sorted(prereqs)) or 'Ninguno'}")
    st.write(f"**Corequisitos:** {', '.join(_opts_info.get(c, c) for c in sorted(co_reqs)) or 'Ninguno'}")
    st.write(f"**Dependientes:** {', '.join(_opts_info.get(d, d) for d in sorted(dependents)) or 'Ninguno'}")


def _select_failure(
    graph: PrereqGraph, plan: List[List[Course]], completed: Tuple[str, ...]
) -> Tuple[Optional[FailureImpact], Optional[str]]:
    placement = {course.code: index for index, semester in enumerate(plan, start=1) for course in semester}
    options: List[Optional[str]] = [None] + list(placement)
    failed = st.selectbox(
        "¿Y si repruebo…?",
        options=options,
        format_func=lambda code: "Elige una materia del plan" if code is None
        else f"S{placement[code]}: {course_label(code, graph)}",
        key="what_if_course",
        help="Simula reprobar la materia en el semestre planeado y repetirla en el siguiente en que se ofrezca.",
    )
    if failed is None or failed not in placement:
        return None, None
    placement.update({code: 0 for code in completed})
    return simulate_failure(graph, failed, placement[failed], placement), failed


def _render_failure(
    graph: PrereqGraph, plan: List[List[Course]], impact: FailureImpact, failed: str, max_credits: int
) -> None:
    extra = impact.graduation - impact.original_graduation
    name = course_label(failed, graph)
    if extra > 0:
        st.error(
            f"Si repruebas **{name}**, te gradúas en el **semestre {impact.graduation}** "
            f"en vez del {impact.original_graduation} (+{extra})."
        )
    else:
        st.success(f"Si repruebas **{name}**, tu graduación no se mueve: sigue en el semestre {impact.graduation}.")
    fail_semester = impact.delayed[failed][0]
    loads = shifted_loads(plan, impact)
    over = sorted(s for s, load in loads.items() if s > fail_semester and load > max_credits)
    if over:
        listed = ", ".join(f"S{s} ({loads[s]})" for s in over)
        st.warning(
            f"Las materias corridas te dejan por encima de {max_credits} créditos en {listed}; "
            "en la práctica el retraso puede ser mayor."
        )
    rows = [
        {"Materia que se corre": course_label(code, graph), "Planeada en": f"S{old}", "Pasa a": f"S{new}"}
        for code, (old, new) in sorted(impact.delayed.items(), key=lambda item: (item[1][0], item[0]))
    ]
    st.dataframe(rows, hide_index=True, width="stretch")


def render_planner_mode(
    graph: PrereqGraph,
    data_source: str,
    program_name: str,
) -> None:
    """Renderiza el modo Planificador completo.

    Args:
        graph: Grafo de prerrequisitos del programa.
        data_source: Nombre descriptivo de la fuente de datos.
        program_name: Nombre del programa académico.
    """
    st.sidebar.header("Tu plan")
    max_credits = st.sidebar.slider("Créditos máximos por semestre", 9, 24, 18, 1)
    max_semesters = st.sidebar.slider("Máximo de semestres", 6, 14, 12, 1)
    mode_label = st.sidebar.radio("Tipo de plan", list(PLAN_MODES), index=0, captions=MODE_CAPTIONS)
    mode = PLAN_MODES[mode_label]
    electives = sum(1 for course in graph.courses.values() if not course.required)
    include_electives = electives > 0 and st.sidebar.checkbox(
        f"Incluir las {electives} electivas",
        value=False,
        help="El archivo no dice cuántas electivas exige cada grupo; al incluirlas se planifican todas.",
    )
    planning_graph = required_only(graph) if electives and not include_electives else graph
    _opts_sidebar = course_select_options(planning_graph)
    completed_courses = st.sidebar.multiselect(
        "Materias ya aprobadas", options=list(_opts_sidebar.keys()),
        format_func=lambda k: _opts_sidebar.get(k, k), default=[],
    )
    if graph.detect_cycle():
        st.sidebar.error("El grafo tiene ciclos: no se puede planificar.")

    st.title(program_name)
    st.markdown(
        "Qué materias no te puedes dar el lujo de perder: el plan marca como **críticas** las que, "
        "si las repruebas, retrasan tu grado."
    )
    scope = "solo obligatorias" if planning_graph is not graph else "todas las materias"
    st.caption(f"Fuente: {data_source}. {len(planning_graph.courses)} materias en el plan ({scope}).")

    completed = tuple(sorted(code for code in completed_courses if code in planning_graph.courses))
    graph_json = _graph_key(planning_graph)
    with st.spinner("Calculando el plan…"):
        codes, error = _cached_plan(graph_json, max_credits, max_semesters, mode, completed)
    plan: List[List[Course]] = []
    slack: Dict[str, int] = {}
    if error is not None:
        st.error(plan_error_message(error, max_credits, max_semesters))
    elif not codes:
        st.success("No te quedan materias pendientes en este plan.")
    else:
        plan = [[planning_graph.courses[code] for code in semester] for semester in codes]
        slack = plan_slack(planning_graph, plan)

    if plan:
        critical = sum(1 for value in slack.values() if value <= 0)
        col1, col2, col3 = st.columns(3)
        col1.metric("Semestres", len(plan))
        col2.metric("Créditos planificados", sum(c.credits for semester in plan for c in semester))
        col3.metric("Materias críticas", f"{critical} de {len(slack)}")

        st.header("Plan por semestre")
        st.html(legend_html())
        impact, failed = _select_failure(planning_graph, plan, completed)
        if impact is not None and failed is not None:
            _render_failure(planning_graph, plan, impact, failed, max_credits)
        st.html(plan_lanes_html(plan, slack, max_credits, impact, failed))
        st.caption(
            "Holgura: semestres que una materia puede atrasarse sin mover tu graduación. Cuenta "
            "prerrequisitos, correquisitos y oferta, no el tope de créditos."
        )

    st.header("Comparar modos")
    with st.spinner("Comparando modos…"):
        stats = _cached_comparison(graph_json, max_credits, max_semesters, completed)
    st.dataframe(
        comparison_rows(stats, mode, max_semesters),
        hide_index=True,
        width="stretch",
        column_config={
            "Semestres": st.column_config.NumberColumn(format="%d"),
            "Desviación de créditos": st.column_config.NumberColumn(
                help="Desviación estándar de los créditos por semestre: menor es una carga más pareja.",
                format="%.1f",
            ),
        },
    )
    st.caption(f"Todos los modos con {max_credits} créditos por semestre y un máximo de {max_semesters} semestres.")

    st.header("Grafo de prerrequisitos")
    if st.toggle("Mostrar el grafo", value=True):
        levels = {course.code: index for index, semester in enumerate(plan, start=1) for course in semester}
        graph_html = render_graph(
            planning_graph,
            height="800px",
            slack=slack or None,
            levels=levels or None,
            dark=st.context.theme.type == "dark",
        )
        st.iframe(graph_html, height=820, alt="Grafo de prerrequisitos ordenado por semestre del plan")
        st.caption(
            "Cada columna es un semestre del plan; las flechas son prerrequisitos y la línea punteada, "
            "correquisitos. Arrastra para moverte y usa la rueda para acercar."
        )

    st.header("Información de una materia")
    _opts_all = course_select_options(graph)
    selected_course = st.selectbox(
        "Materia", options=list(_opts_all.keys()), format_func=lambda k: _opts_all.get(k, k),
    )
    render_course_info(graph, selected_course)

    with st.expander(f"Todas las materias del programa ({len(graph.courses)})"):
        for course in sorted(graph.courses.values(), key=lambda c: c.code):
            prereq_labels = ", ".join(_opts_all.get(p, p) for p in sorted(graph.get_prerequisites(course.code)))
            st.write(f"**{course.code}** {course.name}: prerrequisitos {prereq_labels or 'ninguno'}")
