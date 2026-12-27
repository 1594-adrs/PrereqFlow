"""Semestre a semestre: qué cursas, qué materias son clave y qué pasa si repites una."""

from datetime import date
from html import escape

import streamlit as st

from prereqflow import state
from prereqflow.pages.document import route_document
from prereqflow.route_graph import route_graph_html
from prereqflow.routes import unit_label
from prereqflow.style import courses, md, notes, number, percent, realistic, semester_name, semesters, some_names


def _facts(semester, route, weeks: int) -> str:
    count = len(route.semesters)
    hours = sum(s.weekly_hours for s in route.semesters) / count
    danger = sum(s.expected_repeated_credits for s in route.semesters) / count
    demand = semester.weekly_hours / max(hours, 1e-9) + semester.expected_repeated_credits / max(danger, 1e-9)
    level = "Por encima del promedio" if demand > 2.1 else "Por debajo del promedio" if demand < 1.9 else "Como el promedio"
    items = (
        ("Créditos", str(semester.credits)),
        (f"Clase y estudio, en {weeks} semanas", f"{number(semester.weekly_hours)} h por semana"),
        ("Exigencia dentro de tu ruta", level),
        ("Aprobarlo completo a la primera", percent(semester.clean_probability)),
        ("Peligro: lo que repites en promedio", f"{number(semester.expected_repeated_credits)} créditos"),
    )
    return f'<dl class="pf pf-facts">{"".join(f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in items)}</dl>'


def _keys(graph, semester) -> str:
    if not semester.key_courses:
        return (
            '<div class="pf"><p>Ninguna materia destaca sobre las demás este semestre. '
            "Reparte tu esfuerzo según los créditos de cada una.</p></div>"
        )
    items = "".join(
        f"<li><strong><mark>{escape(unit_label(graph, key.code))}</mark></strong><p>{escape(' '.join(key.reasons))}</p></li>"
        for key in semester.key_courses
    )
    return f'<div class="pf"><ol class="pf-keys">{items}</ol></div>'


def _course_table(graph, semester, choices) -> str:
    keys = {key.code for key in semester.key_courses}
    own = dict(choices.failure)
    rows = []
    for code in semester.courses:
        name = escape(unit_label(graph, code))
        course = graph.courses.get(code)
        detail = ", ".join(([code] if course else []) + (["materia clave"] if code in keys else []) + notes(graph, code))
        rows.append(
            f"<tr><th scope=row>{f'<mark>{name}</mark>' if code in keys else name}"
            f'<div class="pf-soft">{escape(detail)}</div></th>'
            f'<td class="n">{course.credits if course else "Según cuál elijas"}</td>'
            f'<td class="n">{own.get(code, choices.default_failure)} %</td></tr>'
        )
    return (
        '<div class="pf"><table class="pf-list"><thead><tr><th scope="col">Materia</th>'
        '<th scope="col" class="n">Créditos</th><th scope="col" class="n">Reprobar (supuesto)</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>{_load_note(semester, choices)}</div>'
    )


def _load_note(semester, choices) -> str:
    loaded = choices.loaded_failure(semester.credits)
    if loaded == str(choices.default_failure):
        return ""
    return (
        f'<p class="pf-soft">Con los {semester.credits} créditos de este semestre, un {choices.default_failure} % sube a {loaded} %. '
        "La probabilidad de aprobarlo completo y el peligro ya lo cuentan.</p>"
    )


def _save_failure(code: str, key: str) -> None:
    state.set_failure(code, st.session_state[key])


def _failure_editor(graph, semester, choices) -> None:
    own = dict(choices.failure)
    with st.expander("Cambiar la probabilidad de reprobar de cada materia"):
        st.markdown(
            f"Partimos de {choices.default_failure} % para todas. Sube la de las que te cuestan más y baja la de las que dominas."
        )
        with st.container(horizontal=True, gap="medium"):
            for code in semester.courses:
                key = f"risk_{code}"
                state.sync(key, own.get(code, choices.default_failure))
                st.number_input(
                    f"{md(unit_label(graph, code))} (%)", 0, state.MAX_PERCENT, step=5, key=key, width=260,
                    on_change=_save_failure, args=(code, key),
                )
        if choices.failure:
            st.button(
                f"Volver a {choices.default_failure} % en todas las materias", on_click=state.update, kwargs={"failure": ()}
            )


def _repeat_message(graph, route, after, code: str) -> str:
    before = {unit: s.number for s in route.semesters for unit in s.courses}
    later = {unit: s.number for s in after.semesters for unit in s.courses}
    name = md(unit_label(graph, code))
    moved = [unit for unit in before if unit != code and later[unit] > before[unit]]
    planned, now = len(route.semesters), len(after.semesters)
    text = f"Si repites {name}, la cursas de nuevo en el semestre {later[code]}"
    text += f" y se corre {md(some_names(graph, moved))}. " if len(moved) == 1 else (
        f" y se corren {md(some_names(graph, moved))}. " if moved else " y nada más se mueve. "
    )
    text += "Si apruebas todo lo demás, " + (
        f"**tu ruta pasa de {planned} a {semesters(now)}.**" if now > planned
        else f"**tu ruta no se alarga: cabe en {semesters(planned)}.**"
    )
    delay = sum(t * p for t, p in after.graduation.items()) - sum(t * p for t, p in route.graduation.items())
    if delay < 0.05:
        return f"{text} Contando los demás tropiezos que supones, tu grado llega casi al mismo tiempo."
    unit = "semestre" if number(delay) == "1" else "semestres"
    return f"{text} Contando los demás tropiezos que supones, tu grado llega {number(delay)} {unit} después, en promedio."


@st.fragment
def _what_if(graph, route, semester) -> None:
    options = [code for code in semester.courses if code in graph.courses]
    if not options:
        st.markdown("Este semestre solo tiene electivas por elegir. Elígelas en Avance para ver qué pasa si repites una.")
        return
    first = semester.key_courses[0].code if semester.key_courses else options[0]
    code = st.selectbox(
        "Materia que repetirías", options, index=options.index(first), key=f"repeat_{semester.number}",
        format_func=lambda unit: unit_label(graph, unit), width=420,
    )
    st.info(_repeat_message(graph, route, state.repeat(code), code))


def _open(key: str) -> None:
    st.session_state.open_semester = st.session_state[key]


def _render() -> None:
    graph, choices = state.graph(), state.choices()
    try:
        route = state.current_route()
    except ValueError as error:
        st.title("No encontramos una ruta con estos datos", anchor=False)
        st.error(md(str(error)))
        st.page_link("prereqflow/pages/routes.py", label="Cambiar créditos y supuestos")
        return
    if not route.semesters:
        st.title("Ya completaste el plan", anchor=False)
        st.page_link("prereqflow/pages/progress.py", label="Revisar avance")
        return

    total = len(route.semesters)
    started = bool(choices.completed)
    name = state.ROUTE_NAMES[route.id]
    position = min(st.session_state.get("open_semester", 1), total)
    semester = route.semesters[position - 1]

    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        st.html(
            f'<div class="pf pf-context">Ruta {name}: lo realista es terminar en {realistic(route)}{" más" if started else ""}; '
            f"{total} si apruebas todo</div>",
            width="content",
        )
        st.page_link("prereqflow/pages/routes.py", label="Comparar rutas")
    st.title(
        f"{semester_name(position, total if started else 0)}{', el próximo' if position == 1 and not started else ''}: {courses(len(semester.courses))}, "
        f"{number(semester.weekly_hours)} horas por semana",
        anchor=False,
    )
    state.sync("semester", position)
    st.segmented_control(
        "Semestres que te faltan: el 1 es el próximo" if started else "Semestre, contado desde el próximo", list(range(1, total + 1)), key="semester", required=True,
        on_change=_open, args=("semester",),
    )
    st.html(_facts(semester, route, choices.weeks))

    left, right = st.columns(2, gap="large")
    with left:
        st.header("Materias clave", anchor=False)
        st.html(_keys(graph, semester))
        st.header("¿Y si repito una materia?", anchor=False)
        _what_if(graph, route, semester)
    with right:
        st.header("Lo que cursas", anchor=False)
        st.html(_course_table(graph, semester, choices))
        _failure_editor(graph, semester, choices)

    st.header("La ruta que te falta" if started else "La ruta completa", anchor=False)
    if started:
        st.markdown("El semestre 1 es el próximo, no el primero de la carrera.")
    label, distributed = state.plan_label(), state.is_distributed()  # la descarga se genera fuera de la sesión
    st.download_button(
        "Descargar la ruta para imprimir",
        lambda: route_document(graph, route, choices, label, date.today(), distributed),
        file_name=f"ruta-{name.lower().replace('á', 'a')}.html", mime="text/html", on_click="ignore",
    )
    st.iframe(
        route_graph_html(graph, route, choices.completed, dark=st.context.theme.type == "dark"),
        alt="Grafo de tu ruta: semestres, materias y requisitos",
    )


_render()
