"""Las cuatro páginas de punta a punta con AppTest, sobre los datos reales."""

import hashlib
import json
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from prereqflow import state
from prereqflow.graph import PrereqGraph
from prereqflow.pages.document import route_document, sources
from prereqflow.routes import compute_routes, simulate_repeat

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


def test_first_answer_is_how_many_semesters():
    app = _open()
    routes = compute_routes(state.load_plan(state.UTP), credit_cap=21)
    assert app.title[0].value.startswith(f"Puedes terminar en {len(routes[0].semesters)} semestres")
    html = _html(app)
    for route in routes:
        assert f"{len(route.semesters)} semestres si apruebas todo" in html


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
    assert app.title[0].value.startswith("Te faltan")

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
        {"code": "A", "name": "Uno", "credits": 10, "co_requisites": ["B"]}, {"code": "B", "name": "Dos", "credits": 10},
    ]}
    text = json.dumps(plan)
    state._shared_plans()["pimposible"] = ("Archivo", text)
    for page in PAGES:
        app = _open(page, plan="pimposible")
        assert not app.exception
        if page in ("routes", "semesters"):
            assert "Sube el tope a 20" in app.error[0].value
    app = _open(plan="pimposible")
    app.number_input(key="cap").set_value(20).run()
    assert app.title[0].value.startswith("Puedes terminar en 1 semestre")


def test_finished_plan_is_not_an_error():
    graph = state.load_plan(state.UTP)
    done = [code for code, course in graph.courses.items() if course.required or course.elective_group]
    for page in ("routes", "semesters"):
        app = _open(page, a=done)
        assert not app.exception
        assert app.title[0].value == "Ya completaste el plan"
    assert _open("progress", a=done).title[0].value == "Llevas 61 de 61 materias"


@pytest.mark.parametrize("route_id, grows", [("fast", True), ("balanced", False), ("safe", False)])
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
    assert app.title[0].value == "Te faltan 6 semestres si apruebas todo. Lo realista son 7."
    assert "Te faltan 7 semestres si apruebas todo" in _html(app) and "contados desde el próximo" in _html(app)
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
    state._shared_plans()[plan_id] = (f"Archivo {EVIL}", text)
    app = _open(page, plan=plan_id)
    assert not app.exception
    assert app.session_state.plan_id == plan_id
    assert "<img" not in _html(app) and "<script>alert" not in _html(app)
    for item in [*app.title, *app.header, *app.subheader, *app.markdown, *app.info, *app.warning, *app.caption]:
        assert "<img" not in item.value.replace("\\<", "")
    route = compute_routes(graph, credit_cap=18, runs=50)[1]
    document = route_document(graph, route, state.Choices(18), f"Archivo {EVIL}", date(2026, 1, 2))
    assert "<img" not in document and "<script" not in document and 'onmouseover="' not in document
    assert all(url.startswith("https://") and '"' not in url for _, url in sources(graph))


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
