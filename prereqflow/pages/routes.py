"""Rutas: en cuántos semestres puedes terminar y qué ofrece cada ruta."""

from html import escape

import streamlit as st

from prereqflow import state
from prereqflow.style import courses, md, number, percent, route_shape, semester_name, semesters, span


def _hardest(route, started: bool) -> tuple:
    """Horas del semestre más cargado y dónde cae; suelen ser varios empatados."""
    tied = [s for s in route.semesters if s.weekly_hours == route.peak_weekly_hours]
    where = f"{len(tied)} semestres con esa carga"
    if len(tied) == 1:
        where = f"{semester_name(tied[0].number, len(route.semesters) if started else 0)}, {courses(len(tied[0].courses))}"
    return f"{number(route.peak_weekly_hours)} h", where


def _trade(route, fast, safe) -> tuple:
    """Qué ganas y qué cedes, en cifras, frente a la Rápida (o frente a la Segura, si es ella)."""
    if route.id == "fast":
        gain = "El menor número de semestres que permite tu plan." if route.proven_minimum else "La ruta más corta que encontramos."
        if route.semesters == safe.semesters:
            return gain, "Nada: también es la más segura."
        extra = route.peak_weekly_hours - safe.peak_weekly_hours
        if extra > 0:
            return gain, (
                f"{number(extra)} horas más por semana que la Segura en el semestre más exigente, "
                "y menos margen si repites algo."
            )
        return gain, "Margen: si repites algo, es más fácil que se te corra el plazo."
    if route.semesters == fast.semesters:
        return "Es la misma ruta que la Rápida.", "Nada frente a la Rápida."
    hours = fast.peak_weekly_hours - route.peak_weekly_hours
    gain = (
        f"Cumples el plazo con {percent(route.on_plan_probability)} de probabilidad; "
        f"en la Rápida, con {percent(fast.on_plan_probability)}."
    )
    if hours > 0:
        gain = f"{number(hours)} horas menos por semana en el semestre más exigente. {gain}"
    extra = len(route.semesters) - len(fast.semesters)
    later = route.median_semesters - fast.median_semesters
    cost = f"{semesters(extra)} más si apruebas todo" if extra > 0 else "Ningún semestre si apruebas todo"
    if later > 0:
        return gain, f"{cost}, y tu grado probable llega {semesters(later)} después."
    return gain, f"{cost}, pero tu grado probable es el mismo que en la Rápida."


def _comparison(graph, routes, chosen: str, started: bool) -> str:
    total = max(len(route.semesters) for route in routes)
    cap = max(semester.credits for route in routes for semester in route.semesters)
    fast, _, safe = routes
    trades = [_trade(route, fast, safe) for route in routes]

    def row(title: str, note: str, cells, kind: str = "") -> str:
        body = "".join(
            f'<td role="cell"{" class=on" if route.id == chosen else ""}>{cell}</td>'
            for route, cell in zip(routes, cells)
        )
        detail = f'<div class="pf-soft">{note}</div>' if note else ""
        return f'<tr role="row" class="{kind}"><th role="rowheader" scope="row">{title}{detail}</th>{body}</tr>'

    def value(text: str, note: str = "") -> str:
        return f'<div class="pf-value">{text}</div>' + (f'<div class="pf-soft">{note}</div>' if note else "")

    def prose(position: int):
        return [
            f'<span class="pf-who">{state.ROUTE_NAMES[route.id]}. </span>{trade[position]}'
            for route, trade in zip(routes, trades)
        ]

    head = "".join(
        f'<th role="columnheader" scope="col"{" class=on" if route.id == chosen else ""}>{state.ROUTE_NAMES[route.id]}'
        f'{"<span class=pf-yours>Tu ruta</span>" if route.id == chosen else ""}'
        f'<div class="pf-soft">{_left(len(route.semesters)) if started else semesters(len(route.semesters))} si apruebas todo</div></th>'
        for route in routes
    )
    rows = [
        row("Forma de la ruta", "Una columna por semestre, un bloque por materia. Resaltadas, las materias clave.",
            [route_shape(graph, route, total, cap) for route in routes]),
        row("Grado probable", "En el primero ya terminó la mitad de las simulaciones; en el segundo, 9 de cada 10.",
            [value(f"{'En ' if started else ''}{span(r.median_semesters, r.likely_semesters)} semestres") for r in routes]),
        row("Qué ganas", "", prose(0), "prose"),
        row("Qué cedes", "", prose(1), "prose"),
        row("Horas por semana", "Clase y estudio, en promedio.",
            [value(number(sum(s.weekly_hours for s in r.semesters) / len(r.semesters))) for r in routes]),
        row("Semestre más exigente", "", [value(*_hardest(r, started)) for r in routes]),
        row("Semestres limpios", "Los que apruebas completos a la primera, en promedio.",
            [value(f"{number(sum(s.clean_probability for s in r.semesters))} de {len(r.semesters)}") for r in routes]),
    ]
    return (
        f'<div class="pf"><table class="pf-compare" role="table"><thead role="rowgroup"><tr role="row"><td></td>{head}</tr></thead>'
        f'<tbody role="rowgroup">{"".join(rows)}</tbody></table></div>'
    )


def _distribution(routes, chosen: str, started: bool) -> str:
    when = "según cuántos semestres más te tome, contados desde el próximo" if started else "en cada semestre"
    start = min(min(route.graduation) for route in routes)
    end = max(len(route.semesters) for route in routes)
    while any(sum(p for t, p in route.graduation.items() if t > end) >= 0.01 for route in routes):
        end += 1
    tail = any(t > end for route in routes for t in route.graduation)
    columns = list(range(start, end + 1 + tail))
    last = columns[-1] if tail else None
    shares = {
        route.id: [
            sum(p for t, p in route.graduation.items() if t == column or (column == last and t > column))
            for column in columns
        ]
        for route in routes
    }
    top = max(max(values) for values in shares.values())
    head = "".join(
        f'<th role="columnheader" scope="col">{column}{" o más" if column == last else ""}</th>' for column in columns
    )
    rows = []
    for route in routes:
        cells = ""
        for column, share in zip(columns, shares[route.id]):
            text = percent(share).replace("menos de ", "&lt;&nbsp;").replace("más de ", "&gt;&nbsp;").replace(" %", "&nbsp;%")
            if column == len(route.semesters):
                text = f'<span class="plan">{text}</span>'
            bar = f'<span class="bar" style="height:{max(share / top * 64, 2):.0f}px"></span>'
            cells += f'<td role="cell">{text + bar if share else ""}</td>'
        mine = route.id == chosen
        rows.append(
            f'<tr role="row"{" class=on" if mine else ""}><th role="rowheader" scope="row">{state.ROUTE_NAMES[route.id]}'
            f'{", tu ruta" if mine else ""}</th>{cells}</tr>'
        )
    return (
        f'<div class="pf"><table class="pf-dist" role="table" style="--columns:{len(columns)}"><caption>Probabilidad de graduarte {when}. '
        'Subrayado, el plazo de cada ruta si apruebas todo.</caption>'
        f'<thead role="rowgroup"><tr role="row"><td></td>{head}</tr></thead><tbody role="rowgroup">{"".join(rows)}</tbody></table></div>'
    )


def _save(field: str, key: str) -> None:
    state.update(**{field: st.session_state[key]})


def _controls(graph, choices) -> None:
    done, total, _, _ = state.required_units(graph)
    for key, value in (
        ("cap", choices.credit_cap), ("risk", choices.default_failure), ("weeks", choices.weeks), ("odd", choices.starts_odd),
    ):
        state.sync(key, value)
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        st.number_input(
            "Tope de créditos", *state.cap_bounds(graph), key="cap", width=150,
            on_change=_save, args=("credit_cap", "cap"),
        )
        st.number_input(
            "Supuesto: reprobar (%)", 0, state.MAX_PERCENT, step=5, key="risk", width=176,
            on_change=_save, args=("default_failure", "risk"),
            help="Qué tan probable es que repruebes una materia. Lo pones tú; no es un dato de la universidad. En Semestre a semestre puedes cambiarlo para cada materia.",
        )
        with st.popover("Más supuestos"):
            st.number_input(
                "Semanas de un semestre", *state.WEEKS, key="weeks", on_change=_save, args=("weeks", "weeks"),
                help="Un crédito son 48 horas de trabajo (Decreto 1330 de 2019). Repartidas en estas semanas dan las horas por semana.",
            )
            st.radio(
                "Tu próximo semestre es", [True, False], key="odd", on_change=_save, args=("starts_odd", "odd"),
                format_func={True: "el primero del año", False: "el segundo del año"}.get,
                help="Solo cambia algo si el plan tiene materias que se ofrecen una vez al año.",
            )
        st.page_link("prereqflow/pages/progress.py", label=f"Llevas {done} de {courses(total)}: actualizar avance")


def _left(count: int) -> str:
    return f"Te {'falta' if count == 1 else 'faltan'} {semesters(count)}"


def _headline(fast, choices) -> tuple:
    planned, real = len(fast.semesters), fast.median_semesters
    title = f"Puedes terminar en {semesters(planned)}"
    count = ""
    if choices.completed:
        title = _left(planned) + ("" if real == planned else " si apruebas todo")
        count = " Contamos desde tu próximo semestre, sin los que ya cursaste."
    title += ", y es realista." if real == planned else f". Lo realista son {real}."
    limit = f"con {choices.credit_cap} créditos por semestre"
    bound = f"es el mínimo posible {limit}" if fast.proven_minimum else f"es lo más corto que encontramos {limit}"
    return title, (
        f"{planned} {bound} y sin repetir nada. Lo realista cuenta con tropiezos: supone {choices.default_failure} % de "
        f"probabilidad de reprobar cada materia{', salvo las que cambiaste' if choices.failure else ''}.{count}"
    )


def _coincidences(routes) -> str:
    fast, balanced, safe = (route.semesters for route in routes)
    if fast == balanced == safe:
        return "Con estos datos las tres rutas coinciden: la más rápida ya es la más segura."
    if fast == balanced:
        return "Con estos datos la Rápida y la Equilibrada son la misma ruta."
    if balanced == safe:
        return "Con estos datos la Equilibrada y la Segura son la misma ruta."
    return "Con estos datos la Rápida y la Segura son la misma ruta." if fast == safe else ""


def _render() -> None:
    graph, choices = state.graph(), state.choices()
    st.html(f'<div class="pf pf-context">{escape(graph.program or "Plan sin nombre")}</div>')
    try:
        routes = state.routes()
    except ValueError as error:
        st.title("Con estos datos no hay una ruta posible", anchor=False)
        st.error(md(str(error)))
        _controls(graph, choices)
        return
    if not routes[0].semesters:
        st.title("Ya completaste el plan", anchor=False)
        st.markdown("No te queda ninguna materia pendiente. Si falta algo, corrígelo en tu avance.")
        st.page_link("prereqflow/pages/progress.py", label="Revisar avance")
        return

    title, lead = _headline(routes[0], choices)
    st.title(title, anchor=False)
    st.html(f'<div class="pf pf-lead">{lead}</div>')
    _controls(graph, choices)

    st.header("Elige tu ruta", anchor=False)
    state.sync("route", choices.route)
    st.segmented_control(
        "La que elijas será tu ruta en toda la aplicación", list(state.ROUTE_NAMES), key="route", required=True,
        format_func=state.ROUTE_NAMES.get, on_change=_save, args=("route", "route"),
    )
    if message := _coincidences(routes):
        st.info(message)
    st.html(_comparison(graph, routes, choices.route, bool(choices.completed)))
    st.page_link("prereqflow/pages/semesters.py", label=f"Ver la ruta {state.ROUTE_NAMES[choices.route]} semestre a semestre")

    st.header("Cuándo te gradúas", anchor=False)
    st.html(_distribution(routes, choices.route, bool(choices.completed)))
    st.caption(
        "Simulamos 2.401 trayectorias por ruta: cuando repites una materia, lo demás se reacomoda sin pasar tu tope. "
        "Son estimaciones a partir de tus supuestos, no estadísticas de la universidad."
    )


_render()
