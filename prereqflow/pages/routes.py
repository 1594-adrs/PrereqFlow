"""Rutas: en cuántos semestres puedes terminar y qué ofrece cada ruta."""

from html import escape

import streamlit as st

from prereqflow import state
from prereqflow.routes import finish_probability
from prereqflow.style import courses, credits, md, number, percent, realistic, route_shape, semester_name, semesters, span

COLUMNS = 12
MARGIN = 0.02  # el error de 2.401 simulaciones


def _hardest(route, started: bool) -> tuple:
    """Horas del semestre más cargado y dónde cae; suelen ser varios empatados."""
    tied = [s for s in route.semesters if s.weekly_hours == route.peak_weekly_hours]
    where = f"{len(tied)} semestres con esa carga"
    if len(tied) == 1:
        where = f"{semester_name(tied[0].number, len(route.semesters) if started else 0)}, {courses(len(tied[0].courses))}"
    return f"{number(route.peak_weekly_hours)} h", where


def _in_courses(amount: float, route) -> str:
    """Créditos traducidos a materias del tamaño medio de la ruta, de media en media; vacío si no llegan a un cuarto."""
    average = sum(s.credits for s in route.semesters) / sum(len(s.courses) for s in route.semesters)
    whole, half = divmod(round(2 * amount / average), 2)
    if not whole:
        return "media materia" if half else ""
    return f"{'una materia' if whole == 1 else courses(whole)}{' y media' if half else ''}"


def _trade(route, routes) -> tuple:
    """Qué ganas y qué cedes, en cifras, frente a la Rápida (o frente a la más segura distinta, si es ella)."""
    first = next(other for other in routes if other.semesters == route.semesters)
    if first is not route:
        return f"Es la misma ruta que la {state.ROUTE_NAMES[first.id]}.", "Nada distinto."
    other = routes[0]
    if route is other:
        other = next((item for item in reversed(routes) if item.semesters != route.semesters), None)
        if other is None:
            return "Termina antes y también es de las que menos te hacen repetir.", "Nada: las otras dos son esta misma ruta."
    name = f"la {state.ROUTE_NAMES[other.id]}"
    finish = (route.median_semesters, route.likely_semesters), (other.median_semesters, other.likely_semesters)
    repeated = route.expected_repeated_credits - other.expected_repeated_credits
    later = (finish[0] > finish[1]) - (finish[0] < finish[1])
    timing = f"{realistic(route)}, frente a {span(*finish[1])} en {name}."
    limit = _deadline(routes)
    mine, theirs = finish_probability(route, limit), finish_probability(other, limit)
    if abs(mine - theirs) >= MARGIN and later * (theirs - mine) <= 0:
        later = theirs - mine
        timing = f"{percent(mine)} de probabilidad de lograrlo en {semesters(limit)} o menos, frente a {percent(theirs)} en {name}."
    gains, costs = [], []
    for change, better, worse, detail in (
        (later, "Terminas antes", "Terminas después", timing),
        (
            repeated if _in_courses(abs(repeated), routes[0]) else 0, "Repites menos", "Repites más",
            f"{number(route.expected_repeated_credits)} créditos en promedio, frente a {number(other.expected_repeated_credits)} en {name}.",
        ),
        (
            route.peak_weekly_hours - other.peak_weekly_hours, "Menos carga", "Más carga",
            f"{number(route.peak_weekly_hours)} horas por semana en el semestre más exigente, frente a {number(other.peak_weekly_hours)} en {name}.",
        ),
    ):
        if change:
            (gains if change < 0 else costs).append(f"{better if change < 0 else worse}: {detail}")
    nothing = f"Nada frente a {name}."
    return " ".join(gains) or nothing, " ".join(costs) or nothing


def _deadline(routes) -> int:
    """Plazo común para comparar: en el que ya terminó la mitad de las simulaciones de la ruta más lenta."""
    return max(route.median_semesters for route in routes)


def _meaning(routes) -> str:
    """La diferencia entre la Rápida y la Segura, en palabras de estudiante."""
    fast, _, safe = routes
    if fast.semesters == safe.semesters:
        return ""
    limit = _deadline(routes)
    quick, calm = finish_probability(fast, limit), finish_probability(safe, limit)
    chance = f"de probabilidad de graduarte en {semesters(limit)} o menos"
    if percent(quick) == percent(calm):
        text = f"La Rápida y la Segura te dan lo mismo en tiempo: {percent(quick)} {chance}."
    elif abs(quick - calm) < MARGIN:
        text = f"La Rápida y la Segura te dan casi lo mismo en tiempo: {percent(quick)} y {percent(calm)} {chance}."
    elif quick > calm:
        text = f"La Rápida termina antes, aunque tropieces: {percent(quick)} {chance}, frente a {percent(calm)} con la Segura."
    else:
        text = f"Con estos supuestos la Segura termina antes: {percent(calm)} {chance}, frente a {percent(quick)} con la Rápida."
    saved = _in_courses(max(fast.expected_repeated_credits - safe.expected_repeated_credits, 0), fast)
    hours = fast.peak_weekly_hours - safe.peak_weekly_hours
    offers = [f"repites más o menos {saved} menos en toda la ruta"] if saved else []
    offers += [f"estudias {number(hours)} horas menos por semana en el semestre más exigente"] if hours > 0 else []
    return f"{text} Con la Segura {' y '.join(offers)}." if offers else f"{text} En las dos repites casi lo mismo."


def _comparison(graph, routes, chosen: str, started: bool) -> str:
    total = max(len(route.semesters) for route in routes)
    cap = max(semester.credits for route in routes for semester in route.semesters)
    limit = _deadline(routes)
    trades = [_trade(route, routes) for route in routes]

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
        "</th>"
        for route in routes
    )
    rows = [
        row("Lo realista", "En el primero ya terminó la mitad de las simulaciones; en el segundo, 9 de cada 10.",
            [value(f"{realistic(r)}{' más' if started else ''}", f"{len(r.semesters)} si apruebas todo") for r in routes]),
        row("Forma de la ruta", "Una columna por semestre, un bloque por materia. Resaltadas, las materias clave.",
            [route_shape(graph, route, total, cap) for route in routes]),
        row(f"Terminar en {semesters(limit)} o menos", "Las tres rutas, al mismo plazo.",
            [value(percent(finish_probability(r, limit)).replace(" %", "&nbsp;%")) for r in routes]),
        row("Créditos que repites", "En promedio, en toda la ruta.",
            [value(number(r.expected_repeated_credits)) for r in routes]),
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
    when = "según cuántos semestres más te tome, contados desde el próximo" if started else "según el número de semestres"
    every = sorted({t for route in routes for t in route.graduation})
    start = next(t for t in every if any(finish_probability(route, t) >= 0.01 for route in routes))
    end = next(t for t in every if all(finish_probability(route, t) > 0.99 for route in routes))
    width = -(-(end - start + 1) // COLUMNS)
    # Cada columna va hasta su último semestre; las de los extremos recogen lo que queda fuera.
    limits = list(range(start + width - 1, end + width, width))
    names = [str(limit) if width == 1 else f"{limit - width + 1} a {limit}" for limit in limits]
    if every[0] < start:
        names[0] = f"{limits[0]} o menos"
    if every[-1] > limits[-1]:
        names[-1] = f"{limits[-1] - width + 1} o más"
        limits[-1] = every[-1]
    shares = {}
    for route in routes:
        reached = [0.0, *(finish_probability(route, limit) for limit in limits)]
        shares[route.id] = [after - before for before, after in zip(reached, reached[1:])]
    top = max(max(values) for values in shares.values())
    head = "".join(f'<th role="columnheader" scope="col">{name}</th>' for name in names)
    rows = []
    for route in routes:
        cells = ""
        for share in shares[route.id]:
            text = percent(share).replace("menos de ", "&lt;").replace("más de ", "&gt;").replace(" %", "&nbsp;%")
            bar = f'<span class="bar" style="height:{max(share / top * 64, 2):.0f}px"></span>'
            cells += f'<td role="cell">{text + bar if share > 1e-9 else ""}</td>'
        mine = route.id == chosen
        rows.append(
            f'<tr role="row"{" class=on" if mine else ""}><th role="rowheader" scope="row">{state.ROUTE_NAMES[route.id]}'
            f'{", tu ruta" if mine else ""}</th>{cells}</tr>'
        )
    return (
        f'<div class="pf"><table class="pf-dist{" pf-many" if len(names) > 8 else ""}" role="table" style="--columns:{len(names)}"><caption>Probabilidad de graduarte {when}.</caption>'
        f'<thead role="rowgroup"><tr role="row"><td></td>{head}</tr></thead><tbody role="rowgroup">{"".join(rows)}</tbody></table></div>'
    )


def _save(field: str, key: str) -> None:
    state.update(**{field: st.session_state[key]})


def _controls(graph, choices) -> None:
    done, total, _, _ = state.required_units(graph)
    for key, value in (
        ("cap", choices.credit_cap), ("risk", choices.default_failure), ("weeks", choices.weeks), ("odd", choices.starts_odd),
        ("comfortable", choices.comfortable_credits), ("load", choices.load_effect),
    ):
        state.sync(key, value)
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small"):
        st.number_input(
            "Tope de créditos", *state.cap_bounds(graph), key="cap", width=150,
            on_change=_save, args=("credit_cap", "cap"),
            help=f"Los créditos que puedes matricular en un semestre. {state.cap_origin(graph)}.",
        )
        st.number_input(
            "Supuesto: reprobar (%)", 0, state.MAX_PERCENT, step=5, key="risk", width=176,
            on_change=_save, args=("default_failure", "risk"),
            help="Qué tan probable es que repruebes una materia. Lo pones tú; no es un dato de la universidad. En Semestre a semestre puedes cambiarlo para cada materia.",
        )
        with st.popover("Más supuestos"):
            st.markdown("**Cuánto influye la carga**")
            st.number_input(
                "Créditos cómodos por semestre", 1, state.MAX_CREDIT_CAP, key="comfortable",
                on_change=_save, args=("comfortable_credits", "comfortable"),
                help="Hasta esa carga, la probabilidad de reprobar no cambia.",
            )
            st.number_input(
                "Riesgo extra por cada crédito de más (%)", 0, state.MAX_LOAD_PERCENT, key="load",
                on_change=_save, args=("load_effect", "load"), help="Con 0, la carga no influye.",
            )
            st.markdown(f"{state.load_rule(choices)} {state.LOAD_ORIGIN}")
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


def _headline(route, fast, choices) -> tuple:
    planned, fewest = len(route.semesters), len(fast.semesters)
    best = "Lo más rápido posible" if fast.proven_minimum else "Lo más rápido que encontramos"
    more = " más" if choices.completed else ""
    title = f"Ruta {state.ROUTE_NAMES[route.id]}: lo realista es terminar en {realistic(route)}{more}. "
    title += f"Es {best[0].lower()}{best[1:]}." if route.likely_semesters == fewest else f"{best}, {fewest}."
    risk = f"{choices.default_failure} % de probabilidad de reprobar cada materia"
    risk += ", salvo las que cambiaste" if choices.failure else ""
    if (choices.default_failure or choices.failure) and choices.load_effect and choices.credit_cap > choices.comfortable_credits:
        risk += f", y algo más en semestres de más de {credits(choices.comfortable_credits)}"
    bound = "es el mínimo posible" if fast.proven_minimum else "es lo más corto que encontramos"
    join = ":" if planned == fewest else f"; {fewest}"
    return title, (
        f"Si apruebas todo a la primera, esta ruta toma {semesters(planned)}{join} {bound} con "
        f"{credits(choices.credit_cap)} por semestre. Lo realista cuenta con tropiezos: supone {risk}."
        f"{' Contamos desde tu próximo semestre, sin los que ya cursaste.' if choices.completed else ''}"
    )


def _coincidences(routes) -> str:
    fast, balanced, safe = (route.semesters for route in routes)
    if fast == balanced == safe:
        return "Con estos datos las tres rutas son la misma: la que termina antes también es de las que menos te hacen repetir."
    if fast == balanced:
        return "Con estos datos la Rápida y la Equilibrada son la misma ruta."
    if balanced == safe:
        return "Con estos datos la Equilibrada y la Segura son la misma ruta."
    if fast == safe:
        return "Con estos datos la Rápida y la Segura son la misma ruta: la que termina antes también es de las que menos te hacen repetir."
    return ""


def _render() -> None:
    graph, choices = state.graph(), state.choices()
    st.html(f'<div class="pf pf-context">{escape(graph.program or "Plan sin nombre")}</div>')
    try:
        routes = state.routes()
    except ValueError as error:
        st.title("No encontramos una ruta con estos datos", anchor=False)
        st.error(md(str(error)))
        if choices.load_effect > state.Choices.load_effect:
            st.markdown("Subiste el riesgo extra por carga. Prueba con uno menor en «Más supuestos».")
        state.failure_reset()
        _controls(graph, choices)
        return
    if not routes[0].semesters:
        st.title("Ya completaste el plan", anchor=False)
        st.markdown("No te queda ninguna materia pendiente. Si falta algo, corrígelo en tu avance.")
        st.page_link("prereqflow/pages/progress.py", label="Revisar avance")
        return

    title, lead = _headline(state.current_route(), routes[0], choices)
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
    if meaning := _meaning(routes):
        st.markdown(meaning)
    st.html(_comparison(graph, routes, choices.route, bool(choices.completed)))
    st.page_link("prereqflow/pages/semesters.py", label=f"Ver la ruta {state.ROUTE_NAMES[choices.route]} semestre a semestre")

    st.header("Cuándo te gradúas", anchor=False)
    st.html(_distribution(routes, choices.route, bool(choices.completed)))
    st.caption(
        "Simulamos 2.401 trayectorias por ruta: cuando repites una materia, lo demás se reacomoda sin pasar de la carga de esa ruta. "
        "Son estimaciones a partir de tus supuestos, no estadísticas de la universidad."
    )


_render()
