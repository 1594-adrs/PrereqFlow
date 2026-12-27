"""Programa: con qué plan de estudios trabajas, qué le falta y cómo corregirlo."""

import json
import re
from html import escape

import streamlit as st

from prereqflow import state
from prereqflow.diagnosis import SOURCED_STATUS
from prereqflow.pages.document import sources
from prereqflow.style import courses, credits, labelled, md, notes

SEVERITIES = {"error": "Por corregir", "warning": "Por revisar", "info": "Para tener en cuenta"}
OFFERS = {None: "Todos los semestres", 1: "Solo el primero del año", 2: "Solo el segundo del año"}
MANDATORY, FREE = "Obligatoria", "Electiva sin grupo"


@st.cache_resource(show_spinner=False)
def _plan_names() -> dict:
    return {plan_id: state.load_plan(plan_id).program or plan_id for plan_id in state.PLAN_FILES}


def _open_example() -> None:
    plan_id = st.session_state.example
    if plan_id:
        state.open_plan(plan_id)
        st.session_state.plan_errors = []


def _upload(key: str) -> None:
    upload = st.session_state[key]
    if upload is None:
        return
    try:
        data = state.parse_plan(upload.getvalue())
    except ValueError as error:
        st.session_state.plan_errors = [upload.name, *str(error).split("\n")]
        return
    state.add_plan(data, f"Archivo {upload.name}")
    st.session_state.plan_errors = []
    st.session_state.uploads = st.session_state.get("uploads", 0) + 1
    st.toast(f"Abrimos {md(upload.name)}. Las rutas ya usan este plan.")


def _switcher() -> None:
    names = _plan_names()
    active = st.session_state.plan_id
    state.sync("example", active if active in names else None)
    left, right = st.columns(2, gap="large")
    with left:
        st.selectbox(
            "Elegir un plan", list(names), key="example", on_change=_open_example, placeholder="Tu archivo está abierto",
            format_func=lambda plan_id: names[plan_id] + (" (UTP)" if plan_id == state.UTP else " (ejemplo)"),
        )
        if active != state.UTP:
            st.button("Volver al plan de la UTP", on_click=state.open_plan, args=(state.UTP,))
    with right:
        key = f"plan_file_{st.session_state.get('uploads', 0)}"
        st.file_uploader(
            "Subir un plan (.json)", type="json", key=key, on_change=_upload, args=(key,),
            help="El formato es el del plan que descargas al final de esta página. Se queda en la memoria del servidor, no en su disco.",
        )
    if errors := st.session_state.get("plan_errors"):
        shown, extra = errors[1:11], len(errors) - 11
        lines = "\n".join(f"- {md(line)}" for line in shown)
        more = f"\n- Y {extra} más." if extra > 0 else ""
        st.error(f"No abrimos {md(errors[0])}. Corrige esto y vuelve a subirlo:\n\n{lines}{more}")


def _diagnosis(graph) -> None:
    warnings, findings = state.report()
    groups = {severity: [] for severity in SEVERITIES}
    for finding in findings:
        groups[finding.severity].append(finding)
    html = ""
    for severity, title in SEVERITIES.items():
        items = ""
        for finding in groups[severity]:
            names = "".join(f"<li>{escape(labelled(graph, code))}</li>" for code in finding.courses)
            hidden = finding.kind == "unsourced" or finding.kind in ("overload", "assumed") and len(finding.courses) > 2
            summary = f"<summary>Ver las {len(finding.courses)} materias</summary>"
            detail = f"<details>{summary}<ul>{names}</ul></details>" if hidden else ""
            items += f"<li>{escape(finding.message)}{detail}</li>"
        if items:
            html += f"<h3>{title}</h3><ul>{items}</ul>"
    st.html(f'<div class="pf pf-findings">{html}</div>')
    if warnings:
        with st.expander(f"Avisos del archivo ({len(warnings)})"):
            st.html(f'<ul class="pf pf-findings">{"".join(f"<li>{escape(text)}</li>" for text in warnings)}</ul>')


def _course_list(graph) -> str:
    rows = ""
    for code, course in sorted(graph.courses.items(), key=lambda item: (item[1].semester or 99, item[0])):
        needs = ", ".join(graph.courses[other].name for other in sorted(graph.get_prerequisites(code)))
        partners = ", ".join(graph.courses[other].name for other in sorted(graph.get_co_requisites(code)))
        detail = [f"Exige antes: {needs}."] if needs else []
        detail += [f"Con: {partners}."] if partners else []
        detail += [f"{text[0].upper()}{text[1:]}." for text in notes(graph, code)]
        kind = "" if course.required else f" ({course.elective_group or 'electiva'})"
        rows += (
            f'<tr><td class="n">{course.semester or ""}</td><th scope="row">{escape(course.name + kind)}'
            f'<div class="pf-soft">{escape(" ".join([code + "."] + detail))}</div></th><td class="n">{course.credits}</td></tr>'
        )
    return (
        '<div class="pf"><table class="pf-list"><thead><tr><th scope="col" class="n">Semestre</th>'
        f'<th scope="col">Materia</th><th scope="col" class="n">Créditos</th></tr></thead><tbody>{rows}</tbody></table></div>'
    )


def _apply(data: dict, message: str) -> None:
    try:
        state.edit_plan(data)
    except ValueError as error:
        st.error("\n\n".join(md(line) for line in str(error).split("\n")[:5]))
        return
    st.toast(message)
    st.rerun()


@st.dialog("Materia", width="medium")
def _edit_course(code: str) -> None:
    graph = state.graph()
    course = graph.courses.get(code)
    others = [other for other in sorted(graph.courses, key=lambda item: graph.courses[item].name) if other != code]
    prerequisites = sorted(graph.get_prerequisites(code)) if course else []
    kinds = [MANDATORY, *sorted(graph.elective_groups), FREE]
    kind = MANDATORY if not course or course.required else course.elective_group
    offered = course.semester_offered if course else None
    offer = offered[0] if offered and len(set(offered)) == 1 else None
    with st.form("course", border=False):
        if course is None:
            code = st.text_input("Código", max_chars=20).strip().upper()
        else:
            st.markdown(f"Código {md(code)}")
        name = st.text_input("Nombre", course.name if course else "", max_chars=120).strip()
        with st.container(horizontal=True):
            weight = st.number_input("Créditos", 1, 12, course.credits if course else 3, width=140)
            semester = st.number_input(
                "Semestre sugerido", 1, 14, course.semester if course else None, width=180, placeholder="Sin sugerir"
            )
            minimum = st.number_input(
                "Créditos aprobados que exige", 0, 300, (course.min_completed_credits or 0) if course else 0, width=240
            )
        kind = st.selectbox("Tipo", kinds, index=kinds.index(kind) if kind in kinds else len(kinds) - 1)
        needs = st.multiselect(
            "Prerrequisitos: se aprueban antes", others, prerequisites, placeholder="Ninguno",
            format_func=lambda other: labelled(graph, other),
        )
        partners = st.multiselect(
            "Correquisitos: van en el mismo semestre", others, sorted(graph.get_co_requisites(code)) if course else [],
            placeholder="Ninguno", format_func=lambda other: labelled(graph, other),
        )
        offer = st.selectbox("Se ofrece", list(OFFERS), index=list(OFFERS).index(offer), format_func=OFFERS.get)
        status = course.metadata.get("requisite_status") if course else None
        assumed = any((code, prereq) in graph.assumed_prerequisites for prereq in prerequisites)
        confirmed = st.checkbox(
            "Estos requisitos salen de un documento oficial", status == SOURCED_STATUS and not assumed,
            help="Si no lo marcas, los prerrequisitos que agregues se muestran como supuestos.",
        )
        if not st.form_submit_button("Guardar materia", type="primary"):
            return
    if not code or (course is None and code in graph.courses):
        st.error("Escribe un código." if not code else f"Ya existe una materia con el código {md(code)}. Usa otro.")
        return
    if confirmed:
        status = SOURCED_STATUS
    elif status in (None, SOURCED_STATUS):
        status = "unconfirmed"
    entry = {
        **(course.to_dict() if course else {}), "code": code, "name": name, "credits": weight, "semester": semester,
        "min_completed_credits": minimum or None, "required": kind == MANDATORY,
        "elective_group": None if kind in (MANDATORY, FREE) else kind, "semester_offered": [offer] if offer else None,
        "metadata": {**(course.metadata if course else {}), "requisite_status": status},
    }
    _apply(state.with_course(graph, entry, needs, partners, confirmed), f"{md(name)} guardada. Las rutas ya la tienen en cuenta.")


@st.dialog("¿Eliminar esta materia?")
def _delete_course(code: str) -> None:
    graph = state.graph()
    dependents = sorted(graph.get_dependents(code))
    st.markdown(f"Quitas **{md(graph.courses[code].name)}** de esta copia del plan. El plan original no cambia.")
    if dependents:
        st.markdown(f"Dejarían de exigirla: {md(', '.join(graph.courses[other].name for other in dependents))}.")
    if st.button("Eliminar materia", type="primary"):
        _apply(state.without_course(graph, code), f"{md(graph.courses[code].name)} eliminada.")


def _editor(graph) -> None:
    st.header("Materias y requisitos", anchor=False)
    st.markdown("Los cambios crean una copia del plan. Quien tenga el enlace puede verla. Descárgala para conservarla.")
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        code = st.selectbox(
            "Materia", sorted(graph.courses, key=lambda item: graph.courses[item].name), key="course_to_edit",
            format_func=lambda item: labelled(graph, item), width=420,
        )
        if st.button("Editar"):
            _edit_course(code)
        if st.button("Eliminar"):
            _delete_course(code)
        if st.button("Agregar una materia"):
            _edit_course("")
    with st.expander(f"Ver las {courses(len(graph.courses))}"):
        st.html(_course_list(graph))


def _save_rule(name: str, amount: str, official: str) -> None:
    try:
        state.edit_plan(state.with_rule(state.graph(), name, st.session_state[amount], not st.session_state[official]))
    except ValueError as error:
        st.toast(md(str(error)))


def _rules(graph) -> None:
    if not graph.elective_groups:
        return
    st.header("Cuántas electivas se eligen", anchor=False)
    for position, name in enumerate(sorted(graph.elective_groups)):
        rule = graph.elective_groups[name]
        members = sum(course.elective_group == name and not course.required for course in graph.courses.values())
        amount, official = f"rule_{position}", f"official_{position}"
        state.sync(amount, rule.required)
        state.sync(official, not rule.assumed)
        with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
            st.number_input(
                f"{md(name)}, de {members}", 1, max(members, 1), key=amount, width=360,
                on_change=_save_rule, args=(name, amount, official),
            )
            st.checkbox("Es un dato oficial", key=official, on_change=_save_rule, args=(name, amount, official))


def _render() -> None:
    graph = state.graph()
    st.title(md(graph.program or "Plan sin nombre"), anchor=False)
    _, total, _, target = state.required_units(graph)
    st.markdown(f"{md(state.plan_label())}. Para graduarte: {courses(total)} y {credits(target)}.")
    if state.is_distributed() and (declared := re.search(r"(\d+) asignaturas / (\d+) créditos", str(graph.source))):
        st.caption(
            f"El folleto oficial de 2021 dice {declared[1]} asignaturas y {declared[2]} créditos. Aquí contamos las de la página del plan "
            "y no sabemos a qué se debe la diferencia: confírmala con el programa."
        )
    _switcher()

    st.header("Diagnóstico del plan", anchor=False)
    st.markdown("Para la institución: qué contradice, qué alarga la carrera y qué falta confirmar.")
    _diagnosis(graph)
    if links := sources(graph, state.is_distributed()):
        items = "".join(
            f'<li>{escape(name)}: <a href="{escape(url)}" target="_blank" rel="noopener">{escape(url)}</a></li>'
            for name, url in links
        )
        st.html(f'<div class="pf pf-findings"><h3>Fuentes del plan</h3><ul>{items}</ul></div>')

    _editor(graph)
    _rules(graph)
    st.header("Descargar el plan", anchor=False)
    st.markdown("El archivo sirve como plantilla: cámbialo y súbelo en esta misma página.")
    st.download_button(
        "Descargar plan (.json)", lambda: json.dumps(graph.to_dict(), ensure_ascii=False, indent=2),
        file_name="plan.json", mime="application/json", on_click="ignore",
    )


_render()
