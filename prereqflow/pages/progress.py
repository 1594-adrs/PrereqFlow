"""Avance: qué materias aprobaste y qué electivas quieres cursar."""

import streamlit as st

from prereqflow import state
from prereqflow.style import courses, credits, md, some_names


def _save_done(codes: tuple, key: str) -> None:
    state.update(completed=set(state.choices().completed) - set(codes) | set(st.session_state[key]))


def _save_chosen(codes: tuple, key: str) -> None:
    """Una electiva elegida queda por cursar, salvo que ya estuviera aprobada."""
    choices, chosen = state.choices(), set(st.session_state[key])
    dropped = set(codes) - chosen
    state.update(completed=set(choices.completed) - dropped, electives=set(choices.electives) - dropped | chosen)


def _save_passed(codes: tuple, key: str) -> None:
    """Las elegidas que no están aprobadas vuelven a quedar por cursar."""
    choices, passed = state.choices(), set(st.session_state[key])
    state.update(
        completed=set(choices.completed) - set(codes) | passed, electives=set(choices.electives) | set(codes) - passed
    )


def _pick(graph, label: str, codes: list, selected: set, save, key: str, **options) -> None:
    value = [code for code in codes if code in selected]
    if set(st.session_state.get(key) or ()) != set(value):
        st.session_state[key] = value
    st.pills(
        label, codes, selection_mode="multi", key=key, on_change=save, args=(tuple(codes), key),
        format_func=lambda code: md(graph.courses[code].name), wrap=True, **options,
    )


def _semesters(graph) -> None:
    groups = {}
    for code, course in graph.courses.items():
        if course.required:
            groups.setdefault(course.semester or 0, []).append(code)
    done = set(state.choices().completed)
    for number in sorted(groups, key=lambda n: n or 99):
        codes = groups[number]
        complete = done.issuperset(codes)
        title = f"Semestre {number}" if number else "Sin semestre sugerido"
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.subheader(title, anchor=False, width="content")
            st.button(
                "Desmarcar todas" if complete else "Marcar todas", key=f"all_{number}", type="tertiary",
                on_click=state.mark, args=(codes, not complete),
            )
        _pick(
            graph, f"Materias aprobadas, {title}", codes, done, _save_done, f"done_{number}", label_visibility="collapsed"
        )


def _electives(graph) -> None:
    groups = {}
    for code, course in graph.courses.items():
        if not course.required:
            groups.setdefault(course.elective_group or "", []).append(code)
    if not groups:
        return
    st.header("Electivas", anchor=False)
    st.markdown(
        "Toca las que cursaste o quieres cursar. Mientras no elijas, la ruta reserva un cupo con los créditos de la "
        "opción más liviana."
    )
    choices = state.choices()
    done = set(choices.completed)
    for position, name in enumerate(sorted(groups)):
        codes = groups[name]
        rule = graph.elective_groups.get(name)
        st.subheader(md(name or "Otras electivas"), anchor=False)
        chosen = [code for code in codes if code in done or code in choices.electives]
        if rule:
            origin = "Es un supuesto; se cambia en Programa." if rule.assumed else "Así lo pide el plan."
            st.caption(f"Se eligen {rule.required} de {len(codes)}. {origin}")
        else:
            st.caption("El plan no dice cuántas se eligen: solo cuentan las que marques.")
        _pick(
            graph, f"Cursadas o por cursar, {md(name or 'otras electivas')}", codes, set(chosen), _save_chosen,
            f"elective_{position}", label_visibility="collapsed",
        )
        if chosen:
            _pick(graph, "De esas, ¿cuáles ya aprobaste?", chosen, done, _save_passed, f"elective_done_{position}")
        if rule and len(chosen) > rule.required:
            st.caption(f"Marcaste {len(chosen)} y se piden {rule.required}: tu ruta las incluye todas.")


def _load() -> None:
    upload = st.session_state.progress_file
    if upload is None:
        return
    try:
        choices, unknown = state.parse_progress(state.graph(), upload.getvalue())
    except ValueError as error:
        st.session_state.progress_error = str(error)
        return
    st.session_state.progress_error = ""
    st.session_state.choices = choices
    message = f"Avance cargado: {courses(len(choices.completed))} aprobadas."
    st.toast(message + (f" {courses(unknown)} del archivo no existen en este plan." if unknown else ""))


@st.dialog("¿Borrar tu avance?")
def _confirm_reset() -> None:
    st.markdown("Se desmarcan todas las materias aprobadas y las electivas elegidas. Descárgalo antes si quieres conservarlo.")
    if st.button("Borrar avance", type="primary"):
        state.update(completed=(), electives=())
        st.toast("Avance borrado.")
        st.rerun()


def _render() -> None:
    graph, choices = state.graph(), state.choices()
    done, total, earned, target = state.required_units(graph)
    st.title(f"Llevas {done} de {courses(total)}", anchor=False)
    st.progress(earned / target if target else 0.0, text=f"{earned} de {credits(target)}")
    st.markdown("Toca las materias que ya aprobaste, según el semestre en que las sugiere el plan.")
    if pending := state.pending_requisites(graph, choices.completed):
        missing = sorted(
            {need for code in pending for need in graph.get_prerequisite_closure(code)} - set(choices.completed)
        )
        first = next(iter(pending))
        st.warning(
            f"Marcaste {md(graph.courses[first].name)} sin {md(some_names(graph, pending[first]))}, que se aprueba antes. "
            "Si te la homologaron, déjalo así."
        )
        st.button(
            f"Marcar también {'el requisito que falta' if len(missing) == 1 else f'los {len(missing)} requisitos que faltan'}",
            on_click=state.mark, args=(missing, True),
        )
    _semesters(graph)
    _electives(graph)

    st.header("Guarda tu avance", anchor=False)
    st.markdown(
        "Tu avance va en la dirección de esta página: si la guardas en favoritos, lo recuperas. "
        "Quien reciba ese enlace verá lo que marcaste. También puedes guardarlo en un archivo."
    )
    with st.container(horizontal=True, gap="medium"):
        st.download_button(
            "Descargar avance", state.dump_progress(graph, choices), file_name="avance-prereqflow.json",
            mime="application/json", on_click="ignore",
        )
        if (choices.completed or choices.electives) and st.button("Borrar avance"):
            _confirm_reset()
    st.file_uploader("Cargar un avance descargado (.json)", type="json", key="progress_file", on_change=_load, width=480)
    if error := st.session_state.get("progress_error"):
        st.error(error)


_render()
