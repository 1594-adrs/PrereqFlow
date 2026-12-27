"""Las cuatro páginas de punta a punta con AppTest, sobre los datos reales."""

import hashlib
import json
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from prereqflow import state
from prereqflow.graph import PrereqGraph
from prereqflow.pages.document import route_document, sources
from prereqflow.routes import Route, SemesterPlan, compute_routes, finish_probability, simulate_repeat
from prereqflow.style import number, percent, realistic

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("routes", "semesters", "progress", "program")
EVIL = '<img src=x onerror="alert(1)"> href </script><script>alert(2)</script>'


def _open(page="routes", **params):
    app = AppTest.from_file(str(ROOT / "main.py"), default_timeout=30)
    for key, value in params.items():
        app.query_params[key] = value
    app.run()
    return app if page == "routes" else _go(app, page)


def _go(app, page):
    app.switch_page(f"prereqflow/pages/{page}.py").run()
    assert not app.exception
    return app


def _html(app):
    return "\n".join(item.proto.body for item in app.get("html"))


def _param(app, key):
    value = app.query_params.get(key, [])
    return [value] if isinstance(value, str) else list(value)


def _button(app, label):
    return next(button for button in app.button if button.label == label)


def _evil_plan():
    return {
        "program": EVIL,
        "elective_groups": [{"name": EVIL, "required": 1}],
        "courses": [
            {"code": "A<b>", "name": EVIL, "credits": 3, "semester": 1},
            {"code": "B", "name": EVIL, "credits": 3, "semester": 2},
            {"code": "E", "name": EVIL, "credits": 3, "required": False, "elective_group": EVIL},
        ],
        "prerequisites": [{"course": "B", "prereq": "A<b>", "assumed": True}],
        "source": {"page": 'https://example.org/"onmouseover="alert(3) javascript:alert(4)'},
    }


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(page):
    app = _open(page)
    assert not app.exception
    assert len(app.title) == 1


def _table(html, css):
    """Filas de una tabla: título y texto de cada celda, sin etiquetas ni la nota del título."""
    body = re.search(rf'<table class="{css}\b.*?</table>', html, re.S).group()
    clean = lambda cell: " ".join(re.sub(r"<[^>]+>", " ", cell).replace("&nbsp;", " ").replace("&lt;", "<").split())
    rows = {}
    for row in re.findall(r"<tr.*?</tr>", body, re.S)[1:]:
        title = re.search(r"<th.*?>(.*?)(?:<div|</th>)", row, re.S).group(1)
        rows[clean(title)] = [clean(cell) for cell in re.findall(r"<td.*?</td>", row, re.S)]
    return rows


def test_first_answer_is_how_many_semesters():
    app = _open()
    routes = compute_routes(state.load_plan(state.UTP), credit_cap=21)
    assert app.title[0].value == (
        f"Ruta Equilibrada: lo realista es terminar en {realistic(routes[1])}. Lo más rápido posible, {len(routes[0].semesters)}."
    )
    table = _table(_html(app), "pf-compare")
    assert table["Lo realista"] == [f"{realistic(route)} {len(route.semesters)} si apruebas todo" for route in routes]
    assert table["Créditos que repites"] == [number(route.expected_repeated_credits) for route in routes]
    limit = max(route.median_semesters for route in routes)
    assert table[f"Terminar en {limit} semestres o menos"] == [percent(finish_probability(route, limit)) for route in routes]


def test_choices_follow_you_between_pages_and_into_the_url():
    app = _open()
    app.number_input(key="cap").set_value(16).run()
    app.button_group(key="route").set_value("safe").run()
    _go(app, "progress")
    app.button(key="all_1").click().run()
    assert app.title[0].value == "Llevas 6 de 61 materias"
    assert _param(app, "t") == ["16"]
    assert _param(app, "a") == ["BA172", "BU101", "CB1B3", "IS105", "IS142", "IS193"]
    _go(app, "semesters")
    assert "Ruta Segura" in _html(app)
    _go(app, "routes")
    assert app.number_input(key="cap").value == 16
    assert app.title[0].value.startswith("Ruta Segura: ") and " semestres más. " in app.title[0].value

    reloaded = _open(**dict(app.query_params))
    assert reloaded.number_input(key="cap").value == 16
    assert reloaded.title[0].value == app.title[0].value


def test_manipulated_url_opens_a_working_page():
    app = _open(a=[EVIL, "CB1B3"], t="1e9", p="-4", r=EVIL, f=[f"{EVIL}:50", "IS105:999"], w="0", plan="../../secrets")
    assert not app.exception
    assert not app.query_params
    app = _open(a=[EVIL, "CB1B3"], f=["IS105:999"], t="1")
    assert not app.exception
    assert _param(app, "a") == ["CB1B3"] and _param(app, "f") == ["IS105:95"]
    assert "alert" not in _html(app)


def test_impossible_plan_explains_what_to_change():
    plan = {"courses": [
        {"code": "A", "name": "Uno", "credits": 10, "min_completed_credits": 50}, {"code": "B", "name": "Dos", "credits": 10},
    ]}
    text = json.dumps(plan)
    state._shared_plans().add("pimposible", text, "prueba")
    for page in PAGES:
        app = _open(page, plan="pimposible")
        assert not app.exception
        if page in ("routes", "semesters"):
            assert app.title[0].value == "No encontramos una ruta con estos datos"
            assert "50 créditos aprobados" in app.error[0].value


def test_finished_plan_is_not_an_error():
    graph = state.load_plan(state.UTP)
    done = [code for code, course in graph.courses.items() if course.required or course.elective_group]
    for page in ("routes", "semesters"):
        app = _open(page, a=done)
        assert not app.exception
        assert app.title[0].value == "Ya completaste el plan"
    assert _open("progress", a=done).title[0].value == "Llevas 61 de 61 materias"


@pytest.mark.parametrize("route_id, grows", [("fast", True), ("balanced", False), ("safe", True)])
def test_repeat_message_agrees_with_the_replanned_route(route_id, grows):
    app = _open("semesters", r=route_id)
    assert len(app.info) == 1
    text = app.info[0].value
    graph = state.load_plan(state.UTP)
    route = next(r for r in compute_routes(graph, credit_cap=21) if r.id == route_id)
    code = route.semesters[0].key_courses[0].code
    planned, repeated = len(route.semesters), len(simulate_repeat(graph, route, code, credit_cap=21).semesters)
    assert graph.courses[code].name in text
    assert (repeated > planned) == grows
    assert (f"pasa de {planned} a {repeated} semestres" if grows else f"cabe en {planned} semestres") in text


def test_program_survives_more_electives_in_a_loaded_semester():
    app = _open("program")
    app.number_input(key="rule_1").set_value(3).run()
    assert not app.exception
    assert _param(app, "plan")
    assert "cupo 3" in _html(app)


def test_failure_can_be_edited_per_course_and_reset():
    app = _open("semesters")
    app.number_input(key="risk_IS105").set_value(40).run()
    assert _param(app, "f") == ["IS105:40"]
    assert "40 %" in _html(app)
    _button(app, "Volver a 10 % en todas las materias").click().run()
    assert _param(app, "f") == []


def test_changing_semester_opens_it():
    app = _open("semesters")
    app.button_group(key="semester").set_value(4).run()
    assert app.title[0].value.startswith("Semestre 4:")


def test_elective_is_chosen_once_and_then_marked_as_passed():
    graph = state.load_plan(state.UTP)
    group = sorted(graph.elective_groups).index("Deportes II (electiva deportiva)")
    first, second = (code for code, course in graph.courses.items() if course.name in ("Voleibol", "Ajedrez"))
    app = _open("progress", a=["IS105"])
    app.button_group(key=f"elective_{group}").set_value([first, second]).run()
    assert (set(_param(app, "e")), _param(app, "a")) == ({first, second}, ["IS105"])
    app.button_group(key=f"elective_done_{group}").set_value([first]).run()
    assert (_param(app, "e"), set(_param(app, "a"))) == ([second], {"IS105", first})
    assert set(app.button_group(key=f"elective_{group}").value) == {first, second}
    app.button_group(key=f"elective_done_{group}").set_value([]).run()
    assert (set(_param(app, "e")), _param(app, "a")) == ({first, second}, ["IS105"])
    app.button_group(key=f"elective_{group}").set_value([]).run()
    assert (_param(app, "e"), _param(app, "a")) == ([], ["IS105"])


def test_semesters_are_counted_from_the_next_one_once_there_is_progress():
    graph = state.load_plan(state.UTP)
    done = [code for code, course in graph.courses.items() if course.required and (course.semester or 99) <= 4]
    app = _open("routes", a=done)
    assert app.title[0].value == "Ruta Equilibrada: lo realista es terminar en 8 o 9 semestres más. Lo más rápido posible, 6."
    assert "8 o 9 semestres más 7 si apruebas todo" in _table(_html(app), "pf-compare")["Lo realista"]
    assert "contados desde el próximo" in _html(app)
    _go(app, "semesters")
    assert app.title[0].value.startswith("Próximo semestre: ")
    app.button_group(key="semester").set_value(3).run()
    assert app.title[0].value.startswith("Semestre 3 de los 7 que te faltan: ")
    assert _open("semesters").title[0].value.startswith("Semestre 1, el próximo: ")


def test_missing_requisites_are_offered():
    app = _open("progress", a=["CB334"])
    assert "Física II" in app.warning[0].value
    next(b for b in app.button if b.label.startswith("Marcar también")).click().run()
    assert not app.warning
    assert {"CB334", "CB234"} <= set(_param(app, "a"))


def test_clearing_progress_asks_first():
    app = _open("progress", a=["IS105"])
    _button(app, "Borrar avance").click().run()
    assert app.session_state.choices.completed == ("IS105",)
    # AppTest repite la página entera, no el diálogo: hay que pulsar los dos botones en la misma ejecución.
    for button in [b for b in app.button if b.label == "Borrar avance"]:
        button.click()
    app.run()
    assert app.session_state.choices.completed == ()


def test_returning_to_a_plan_restores_its_progress():
    app = _open("program", a=["IS105"])
    app.selectbox(key="example").select("psicologia").run()
    assert app.title[0].value == "Psicología"
    assert _param(app, "plan") == ["psicologia"] and _param(app, "a") == []
    _button(app, "Volver al plan de la UTP").click().run()
    assert _param(app, "a") == ["IS105"]


@pytest.mark.parametrize("page", PAGES)
def test_uploaded_text_never_becomes_markup(page):
    text = json.dumps(_evil_plan())
    graph = PrereqGraph.from_dict(state.parse_plan(text.encode()))
    plan_id = "p" + hashlib.sha256(text.encode()).hexdigest()[:16]
    state._shared_plans().add(plan_id, text, "prueba")
    app = _open(page, plan=plan_id)
    assert not app.exception
    assert app.session_state.plan_id == plan_id
    assert "<img" not in _html(app) and "<script>alert" not in _html(app)
    for item in [*app.title, *app.header, *app.subheader, *app.markdown, *app.info, *app.warning, *app.caption]:
        assert "<img" not in item.value.replace("\\<", "")
    route = compute_routes(graph, credit_cap=18, runs=50)[1]
    document = route_document(graph, route, state.Choices(18), f"Archivo {EVIL}", date(2026, 1, 2))
    assert "<img" not in document and "<script" not in document and 'onmouseover="' not in document
    assert all(url.startswith("https://") and '"' not in url for _, url in sources(graph, False))
    assert {name for name, _ in sources(graph, False)} == {"Fuente declarada en el archivo"}


def test_editing_opens_a_copy_and_leaves_the_files_alone():
    before = {path: path.read_bytes() for path in state.PLAN_FILES.values()}
    app = _open("program", a=["IS105"])
    app.number_input(key="rule_0").set_value(2).run()
    assert not app.exception
    assert "con tus cambios" in " ".join(item.value for item in app.markdown)
    assert _param(app, "a") == ["IS105"]
    assert state.load_plan(state.UTP).elective_groups["Deportes II (electiva deportiva)"].required == 1
    assert {path: path.read_bytes() for path in state.PLAN_FILES.values()} == before


@pytest.mark.parametrize("page, expected", [("semesters", "<!doctype html>"), ("program", '"courses"')])
def test_downloads_are_built_without_the_session(page, expected, monkeypatch):
    built = []
    monkeypatch.setattr("streamlit.download_button", lambda label, data, **options: built.append(data))
    _open(page)
    assert [expected in data() for data in built] == [True]


def test_document_carries_route_reasons_assumptions_and_sources():
    graph = state.load_plan(state.UTP)
    route = compute_routes(graph, credit_cap=21)[1]
    choices = state.Choices(21, failure=(("IS105", 35),))
    document = route_document(graph, route, choices, "Plan", date(2026, 12, 26))
    assert document.count('<th scope="row">Semestre') == len(route.semesters)
    for semester in route.semesters:
        for key in semester.key_courses:
            assert key.reasons[0] in document
    for expected in ("26 de diciembre de 2026", "Programación I: 35 %", "Decreto 1330", "supuesto", "ingenierias.utp.edu.co"):
        assert expected in document
    assert f"<h1>Tu ruta Equilibrada: lo realista es terminar en {realistic(route)}</h1>" in document
    assert "21 es lo que suma el semestre más cargado del plan, no un límite oficial" in document
    assert "pasa a 13 %" in document and state.LOAD_ORIGIN in document
    changed = route_document(graph, route, state.Choices(20, load_effect=0), "Plan", date(2026, 12, 26))
    assert "Tope de créditos por semestre: 20, elegido por ti." in changed
    assert "La carga del semestre no influye" in changed


HAND_PLAN = {"program": "Plan a mano", "courses": [
    {"code": code, "name": f"Materia {code}", "credits": credits, "semester": 1}
    for code, credits in (("A", 4), ("B", 2), ("C", 3), ("D", 3))
]}


def _hand_route(route_id, semesters, graduation, median, likely, repeated, proven=True):
    """Ruta escrita a mano; cada semestre es (materias, créditos, horas, créditos que repite, limpio)."""
    plans = tuple(
        SemesterPlan(number, tuple(codes), credits, hours, danger, clean, ())
        for number, (codes, credits, hours, danger, clean) in enumerate(semesters, start=1)
    )
    return Route(
        id=route_id, semesters=plans, minimum_semesters=2, proven_minimum=proven, graduation=graduation,
        median_semesters=median, likely_semesters=likely, on_plan_probability=0.123,
        peak_weekly_hours=max(plan.weekly_hours for plan in plans), credit_cap=9, expected_repeated_credits=repeated,
    )


FAST = _hand_route(
    "fast", [("ABC", 9, 30.0, 1.0, 0.6), ("D", 3, 9.0, 0.3, 0.9)],
    {2: 0.3, 3: 0.5, 4: 0.12, 5: 0.05, 6: 0.03}, 3, 4, 7.5,
)
BALANCED = _hand_route(
    "balanced", [("AB", 6, 20.0, 1.2, 0.64), ("C", 3, 15.0, 0.9, 0.86), ("D", 3, 10.0, 0.6, 0.9)],
    {3: 0.2, 4: 0.35, 5: 0.37, 6: 0.08}, 4, 5, 6.0,
)
SAFE = _hand_route(
    "safe", [("A", 4, 12.5, 0.4, 0.9), ("B", 2, 6.5, 0.2, 0.9), ("C", 3, 9.5, 0.3, 0.9), ("D", 3, 9.5, 0.3, 0.9)],
    {4: 0.35, 5: 0.4, 6: 0.25}, 5, 6, 3.0,
)


def _open_by_hand(monkeypatch, *routes, page="routes", **params):
    monkeypatch.setattr(state, "routes", lambda: routes)
    state._shared_plans().add("pmano", json.dumps(HAND_PLAN), "prueba")
    app = _open(page, plan="pmano", **params)
    assert not app.exception
    return app


def test_every_figure_of_the_comparison(monkeypatch):
    app = _open_by_hand(monkeypatch, FAST, BALANCED, SAFE)
    assert app.title[0].value == "Ruta Equilibrada: lo realista es terminar en 4 o 5 semestres. Lo más rápido posible, 2."
    assert "esta ruta toma 3 semestres; 2 es el mínimo posible con 18 créditos por semestre" in _html(app)
    table = _table(_html(app), "pf-compare")
    assert table.pop("Forma de la ruta") == ["", "", ""]
    assert table == {
        "Lo realista": ["3 o 4 semestres 2 si apruebas todo", "4 o 5 semestres 3 si apruebas todo", "5 o 6 semestres 4 si apruebas todo"],
        "Terminar en 5 semestres o menos": ["97 %", "92 %", "75 %"],
        "Créditos que repites": ["7,5", "6", "3"],
        "Qué ganas": [
            "Rápida. Terminas antes: 3 o 4 semestres, frente a 5 o 6 en la Segura.",
            "Equilibrada. Repites menos: 6 créditos en promedio, frente a 7,5 en la Rápida. "
            "Menos carga: 20 horas por semana en el semestre más exigente, frente a 30 en la Rápida.",
            "Segura. Repites menos: 3 créditos en promedio, frente a 7,5 en la Rápida. "
            "Menos carga: 12,5 horas por semana en el semestre más exigente, frente a 30 en la Rápida.",
        ],
        "Qué cedes": [
            "Rápida. Repites más: 7,5 créditos en promedio, frente a 3 en la Segura. "
            "Más carga: 30 horas por semana en el semestre más exigente, frente a 12,5 en la Segura.",
            "Equilibrada. Terminas después: 4 o 5 semestres, frente a 3 o 4 en la Rápida.",
            "Segura. Terminas después: 5 o 6 semestres, frente a 3 o 4 en la Rápida.",
        ],
        "Horas por semana": ["19,5", "15", "9,5"],
        "Semestre más exigente": ["30 h Semestre 1, 3 materias", "20 h Semestre 1, 2 materias", "12,5 h Semestre 1, 1 materia"],
        "Semestres limpios": ["1,5 de 2", "2,4 de 3", "3,6 de 4"],
    }
    # 4,5 créditos menos, con materias de 3 créditos en promedio.
    assert app.markdown[-1].value == (
        "La Rápida termina antes, aunque tropieces: 97 % de probabilidad de graduarte en 5 semestres o menos, frente a "
        "75 % con la Segura. Con la Segura repites más o menos una materia y media menos en toda la ruta y estudias "
        "17,5 horas menos por semana en el semestre más exigente."
    )
    assert _table(_html(app), "pf-dist") == {
        "Rápida": ["30 %", "50 %", "12 %", "5 %", "3 %"],
        "Equilibrada, tu ruta": ["", "20 %", "35 %", "37 %", "8 %"],
        "Segura": ["", "", "35 %", "40 %", "25 %"],
    }


def test_headline_does_not_call_minimum_what_is_not_proven(monkeypatch):
    fast = replace(FAST, proven_minimum=False)
    app = _open_by_hand(monkeypatch, fast, BALANCED, SAFE, r="fast")
    assert app.title[0].value == "Ruta Rápida: lo realista es terminar en 3 o 4 semestres. Lo más rápido que encontramos, 2."
    assert "toma 2 semestres: es lo más corto que encontramos" in _html(app) and "mínimo posible" not in _html(app)
    sure = replace(FAST, graduation={2: 1.0}, median_semesters=2, likely_semesters=2)
    app = _open_by_hand(monkeypatch, sure, BALANCED, SAFE, r="fast")
    assert app.title[0].value == "Ruta Rápida: lo realista es terminar en 2 semestres. Es lo más rápido posible."


def test_a_loss_is_never_presented_as_a_gain(monkeypatch):
    worse = replace(BALANCED, expected_repeated_credits=9.0, peak_weekly_hours=33.0)
    table = _table(_html(_open_by_hand(monkeypatch, FAST, worse, SAFE)), "pf-compare")
    assert table["Qué ganas"][1] == "Equilibrada. Nada frente a la Rápida."
    assert all(text in table["Qué cedes"][1] for text in ("Terminas después", "Repites más: 9 ", "Más carga: 33 "))
    tied = replace(BALANCED, expected_repeated_credits=7.0, median_semesters=3, likely_semesters=4)
    table = _table(_html(_open_by_hand(monkeypatch, FAST, tied, SAFE)), "pf-compare")
    assert "Terminas" not in table["Qué ganas"][1]
    assert table["Qué cedes"][1] == (
        "Equilibrada. Terminas después: 92 % de probabilidad de lograrlo en 5 semestres o menos, frente a 97 % en la Rápida."
    )
    level = replace(tied, graduation=FAST.graduation)
    table = _table(_html(_open_by_hand(monkeypatch, FAST, level, SAFE)), "pf-compare")
    assert table["Qué cedes"][1] == "Equilibrada. Nada frente a la Rápida."


def test_safe_route_that_also_finishes_first_says_so(monkeypatch):
    quick = replace(SAFE, graduation={4: 1.0}, median_semesters=4, likely_semesters=4)
    slow = replace(FAST, graduation={4: 0.2, 5: 0.8}, median_semesters=5, likely_semesters=5)
    app = _open_by_hand(monkeypatch, slow, replace(BALANCED, median_semesters=4), quick)
    assert "Terminas antes: 4 semestres, frente a 5 en la Rápida." in _table(_html(app), "pf-compare")["Qué ganas"][2]
    assert "te dan lo mismo en tiempo: 100 %" in app.markdown[-1].value
    slow = replace(slow, graduation={4: 0.2, 5: 0.4, 6: 0.4})
    app = _open_by_hand(monkeypatch, slow, replace(BALANCED, median_semesters=4), quick)
    assert app.markdown[-1].value.startswith("Con estos supuestos la Segura termina antes: 100 % ")
    assert "frente a 60 % con la Rápida" in app.markdown[-1].value


@pytest.mark.parametrize("routes, message, repeated", [
    ((FAST, BALANCED, BALANCED), "la Equilibrada y la Segura son la misma ruta", {2: "Equilibrada"}),
    ((FAST, BALANCED, FAST), "la Rápida y la Segura son la misma ruta: la que termina antes también", {2: "Rápida"}),
    ((FAST, FAST, SAFE), "la Rápida y la Equilibrada son la misma ruta", {1: "Rápida"}),
    ((FAST, FAST, FAST), "las tres rutas son la misma", {1: "Rápida", 2: "Rápida"}),
])
def test_routes_that_coincide_are_not_sold_as_different(monkeypatch, routes, message, repeated):
    routes = [replace(route, id=name) for route, name in zip(routes, state.ROUTE_NAMES)]
    app = _open_by_hand(monkeypatch, *routes)
    assert message in app.info[0].value
    gains = _table(_html(app), "pf-compare")["Qué ganas"]
    assert {i: name for i in range(3) for name in state.ROUTE_NAMES.values() if f"Es la misma ruta que la {name}." in gains[i]} == repeated


def test_distribution_groups_long_tails(monkeypatch):
    def header(app):
        return [re.sub("<.*?>", "", cell) for cell in re.findall(r'<th role="columnheader" scope="col">(\d.*?)</th>', _html(app))]

    long = {t: 0.025 for t in range(30, 70)}
    app = _open_by_hand(monkeypatch, *(replace(route, graduation=long) for route in (FAST, BALANCED, SAFE)))
    assert header(app) == [f"{t} a {t + 3}" for t in range(30, 70, 4)]
    assert _table(_html(app), "pf-dist")["Rápida"] == ["10 %"] * 10
    tails = {9: 0.004, 10: 0.506, 11: 0.486, 12: 0.004}
    app = _open_by_hand(monkeypatch, *(replace(route, graduation=tails) for route in (FAST, BALANCED, SAFE)))
    assert header(app) == ["10 o menos", "11 o más"]
    assert _table(_html(app), "pf-dist")["Segura"] == ["51 %", "49 %"]


def test_every_figure_of_a_semester_and_its_repeat(monkeypatch):
    after = _hand_route(
        "balanced", [("AB", 6, 20.0, 1.2, 0.64), ("A", 4, 15.0, 0.9, 0.86), ("C", 3, 15.0, 0.9, 0.8), ("D", 3, 10.0, 0.6, 0.9)],
        {4: 0.5, 5: 0.17, 6: 0.33}, 4, 6, 6.0,
    )
    monkeypatch.setattr(state, "repeat", lambda code: after)
    app = _open_by_hand(monkeypatch, FAST, BALANCED, SAFE, page="semesters")
    seen = {}
    for semester in (1, 2, 3):
        app.button_group(key="semester").set_value(semester).run()
        seen[semester] = re.findall(r"<dd>(.*?)</dd>", _html(app))
    assert "Ruta Equilibrada: lo realista es terminar en 4 o 5 semestres; 3 si apruebas todo" in _html(app)
    assert app.title[0].value == "Semestre 3: 1 materia, 10 horas por semana"
    assert seen == {
        1: ["6", "20 h por semana", "Por encima del promedio", "64 %", "1,2 créditos"],
        2: ["3", "15 h por semana", "Como el promedio", "86 %", "0,9 créditos"],
        3: ["3", "10 h por semana", "Por debajo del promedio", "90 %", "0,6 créditos"],
    }
    app.button_group(key="semester").set_value(1).run()
    # Grado medio: 4,33 semestres sin repetir y 4,83 repitiendo.
    assert app.info[0].value == (
        "Si repites Materia A, la cursas de nuevo en el semestre 2 y se corren Materia C y Materia D. "
        "Si apruebas todo lo demás, **tu ruta pasa de 3 a 4 semestres.** "
        "Contando los demás tropiezos que supones, tu grado llega 0,5 semestres después, en promedio."
    )


def test_every_figure_of_the_document():
    graph = PrereqGraph.from_dict(HAND_PLAN)
    document = route_document(graph, BALANCED, state.Choices(18), "Plan", date(2026, 1, 2))
    assert re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", document) == [
        ("Lo realista", "4 o 5 semestres"), ("Si apruebas todo", "3 semestres"), ("Repites en promedio", "6 créditos"),
        ("Semestre más exigente", "20 h por semana"), ("Tope", "18 créditos"),
    ]
    assert re.findall(r'<th scope="row">Semestre (\d)<span>(.*?)</span><span>(.*?)</span>', document) == [
        ("1", "6 créditos", "20 h por semana"), ("2", "3 créditos", "15 h por semana"), ("3", "3 créditos", "10 h por semana"),
    ]


def test_load_is_an_editable_assumption_that_travels_in_the_url():
    app = _open()
    assert any("pasa a 13 %" in item.value and "no es una estimación" in item.value for item in app.markdown)
    assert "no un límite oficial de matrícula" in app.number_input(key="cap").help
    assert "algo más en semestres de más de 15 créditos" in _html(app)
    app.number_input(key="load").set_value(0).run()
    app.number_input(key="comfortable").set_value(12).run()
    assert (_param(app, "i"), _param(app, "c")) == (["0"], ["12"])
    assert any("no influye en la probabilidad de reprobar" in item.value for item in app.markdown)
    assert "algo más en semestres" not in _html(app)
    expected = compute_routes(state.load_plan(state.UTP), credit_cap=21, assumptions=app.session_state.choices.assumptions())
    assert _table(_html(app), "pf-compare")["Créditos que repites"] == [number(r.expected_repeated_credits) for r in expected]


def test_loaded_semester_shows_the_risk_it_adds():
    app = _open("semesters", r="fast")
    assert "Con los 21 créditos de este semestre, un 10 % sube a 13 %." in _html(app)
    assert "de este semestre, un 10 %" not in _html(_open("semesters", r="fast", i="0"))


def test_endless_career_says_what_to_change():
    app = _open(p="95")
    assert app.title[0].value == "No encontramos una ruta con estos datos"
    assert "puede pasar de 100 semestres" in app.error[0].value
    app.number_input(key="risk").set_value(10).run()
    assert not app.error and app.title[0].value.startswith("Ruta Equilibrada: ")
    app = _open(i="100", p="50")
    assert "riesgo extra por carga" in " ".join(item.value for item in app.markdown)


def test_shared_link_hides_the_file_name():
    state._shared_plans().add("pmano", json.dumps(HAND_PLAN), "prueba")
    assert "Plan compartido por enlace. " in " ".join(item.value for item in _open("program", plan="pmano").markdown)


def test_program_warns_that_the_brochure_counts_differently():
    app = _open("program")
    text = " ".join(item.value for item in app.caption)
    assert "57 asignaturas y 183 créditos" in text
    assert "Para graduarte: 61 materias y 184 créditos" in " ".join(item.value for item in app.markdown)
    assert "asignaturas" not in " ".join(item.value for item in _open("program", plan="psicologia").caption)


@pytest.mark.parametrize("page", ["routes", "semesters"])
def test_edited_risks_can_be_undone_when_there_is_no_route(page):
    app = _open(page, p="95", f="IS105:50")
    assert app.title[0].value == "No encontramos una ruta con estos datos"
    next(button for button in app.button if button.label.startswith("Volver a 95 %")).click().run()
    assert not app.session_state.choices.failure


def test_a_repeat_without_a_route_is_explained_and_does_not_break_the_page(monkeypatch):
    def fail(_):
        raise ValueError("puede pasar de 100 semestres")

    monkeypatch.setattr(state, "repeat", fail)
    app = _open("semesters")
    assert not app.exception and "puede pasar de 100 semestres" in app.error[0].value


def test_a_difference_within_the_simulation_error_has_no_winner(monkeypatch):
    fast = replace(FAST, graduation={4: 0.5, 5: 0.303, 6: 0.197}, median_semesters=4, likely_semesters=6)
    safe = replace(SAFE, graduation={4: 0.49, 5: 0.316, 6: 0.194}, median_semesters=5, likely_semesters=6)
    text = " ".join(item.value for item in _open_by_hand(monkeypatch, fast, BALANCED, safe).markdown)
    assert "casi lo mismo en tiempo: 80 % y 81 %" in text and "termina antes" not in text
