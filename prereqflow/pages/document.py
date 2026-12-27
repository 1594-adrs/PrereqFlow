"""La ruta como documento HTML imprimible, para entregar a un estudiante."""

import re
from datetime import date
from html import escape
from typing import List, Tuple

from ..diagnosis import SOURCED_STATUS
from ..graph import PrereqGraph
from ..routes import CREDIT_HOURS, CREDIT_HOURS_SOURCE, Route, unit_label
from ..state import ROUTE_NAMES, Choices
from ..style import courses, credits, number, percent, semesters, span

SOURCE_LABELS = {"plan_page": "Página del plan de estudios", "brochure_2021": "Folleto del programa, 2021"}
MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
    "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)

_STYLE = """
@page { size: A4; margin: 14mm; }
* { box-sizing: border-box; }
body { font: 9.5pt/1.4 "Atkinson Hyperlegible Next", "Atkinson Hyperlegible", "Segoe UI", sans-serif; color: #023047; background: #fff; max-width: 190mm; margin: 0 auto; padding: 12px; }
h1 { font-size: 20pt; line-height: 1.15; margin: 0 0 4pt; }
h2 { font-size: 12pt; margin: 12pt 0 4pt; break-after: avoid; }
p, ul { margin: 0 0 4pt; }
ul { padding-left: 14pt; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; vertical-align: top; padding: 4pt 8pt 4pt 0; border-top: 1px solid #9fb9c4; }
thead th { border-top: 0; }
tr { break-inside: avoid; }
th[scope=row] { width: 24mm; }
th span { display: block; font-weight: 400; }
td:last-child { width: 46%; padding-right: 0; }
mark { background: #ffd23f; color: #1f1a00; padding: 0 2pt; font-weight: 700; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
dl { display: flex; flex-wrap: wrap; gap: 4pt 20pt; margin: 8pt 0; }
dd { margin: 0; font-weight: 700; font-size: 12pt; }
a { color: #126782; overflow-wrap: anywhere; }
@media print { body { padding: 0; max-width: none; } }
@media (max-width: 40rem) { body { font-size: 12pt; } tr, th, td { display: block; border: 0; padding: 2pt 0; } td:last-child, th[scope=row] { width: auto; } tbody tr { border-top: 1px solid #9fb9c4; padding: 6pt 0; } thead { display: none; } }
"""


def sources(graph: PrereqGraph) -> List[Tuple[str, str]]:
    """Enlaces a los documentos que declara el plan."""
    return [
        (SOURCE_LABELS.get(key, "Fuente declarada en el archivo"), url.rstrip(".,;)"))
        for key, value in graph.source.items() if isinstance(value, str)
        for url in re.findall(r"https?://[^\s\"'<>]+", value)
    ]


def data_assumptions(graph: PrereqGraph) -> List[str]:
    """Lo que el plan de estudios declara como supuesto o sin fuente."""
    items = [
        f"{graph.courses[code].name} exige {graph.courses[prereq].name}: supuesto, sin fuente oficial."
        for code, prereq in sorted(graph.assumed_prerequisites)
    ]
    items += [
        f"De «{name}» se eligen {rule.required}: supuesto, sin fuente oficial."
        for name, rule in sorted(graph.elective_groups.items()) if rule.assumed
    ]
    unsourced = sum(
        course.metadata.get("requisite_status") not in (None, SOURCED_STATUS) for course in graph.courses.values()
    )
    if unsourced:
        items.append(f"{unsourced} de {len(graph.courses)} materias no tienen confirmados sus requisitos.")
    elif not any(course.metadata.get("requisite_status") for course in graph.courses.values()):
        items.append("El plan no indica de qué documento salen sus requisitos.")
    return items


def _semester_row(graph: PrereqGraph, semester) -> str:
    keys = {key.code for key in semester.key_courses}
    names = []
    for code in semester.courses:
        name = escape(unit_label(graph, code))
        names.append(f"<mark>{name}</mark>" if code in keys else name)
    reasons = "".join(
        f"<p><strong>{escape(unit_label(graph, key.code))}.</strong> {escape(' '.join(key.reasons))}</p>"
        for key in semester.key_courses
    ) or "<p>Ninguna destaca: reparte tu esfuerzo según los créditos.</p>"
    return (
        f'<tr><th scope="row">Semestre {semester.number}<span>{credits(semester.credits)}</span>'
        f"<span>{number(semester.weekly_hours)} h por semana</span></th>"
        f"<td>{', '.join(names)}</td><td>{reasons}</td></tr>"
    )


def route_document(graph: PrereqGraph, route: Route, choices: Choices, label: str, today: date) -> str:
    """Documento autocontenido de una o dos páginas con la ruta, sus supuestos y sus fuentes."""
    program = escape(graph.program or "Plan de estudios")
    start = "Desde el primer semestre."
    if choices.completed:
        start = f"Parte de {courses(len(choices.completed))} ya aprobadas; el semestre 1 es el próximo."
    own = "".join(
        f"<li>{escape(unit_label(graph, code))}: {value} % de probabilidad de reprobarla.</li>" for code, value in choices.failure
    )
    norm = re.search(r"https?://\S+", CREDIT_HOURS_SOURCE).group()
    links = "".join(
        f'<li>{escape(name)}: <a href="{escape(url)}">{escape(url)}</a></li>'
        for name, url in sources(graph) + [("Horas por crédito, Decreto 1330 de 2019", norm)]
    )
    facts = (
        ("Si apruebas todo", semesters(len(route.semesters))),
        ("Grado probable", f"en {span(route.median_semesters, route.likely_semesters)} semestres"),
        ("Cumplir el plazo", percent(route.on_plan_probability)),
        ("Semestre más exigente", f"{number(route.peak_weekly_hours)} h por semana"),
        ("Tope", f"{choices.credit_cap} créditos"),
    )
    return (
        f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>Ruta {ROUTE_NAMES[route.id]}, {program}</title><style>{_STYLE}</style></head><body>"
        f"<h1>Tu ruta {ROUTE_NAMES[route.id]}: {semesters(len(route.semesters))}{' por cursar' if choices.completed else ''}</h1>"
        f"<p>{program}. {escape(label)}. {today.day} de {MONTHS[today.month - 1]} de {today.year}. "
        f"{start}</p>"
        f"<dl>{''.join(f'<div><dt>{name}</dt><dd>{value}</dd></div>' for name, value in facts)}</dl>"
        '<table><thead><tr><th scope="col">Semestre</th><th scope="col">Materias</th>'
        '<th scope="col">Por qué son clave las resaltadas</th></tr></thead>'
        f"<tbody>{''.join(_semester_row(graph, semester) for semester in route.semesters)}</tbody></table>"
        "<h2>Supuestos</h2><ul>"
        f"<li>{choices.default_failure} % de probabilidad de reprobar cada materia. Es un supuesto, no una estadística.</li>{own}"
        f"<li>{CREDIT_HOURS} horas de trabajo por crédito, repartidas en {choices.weeks} semanas.</li>"
        "<li>El grado probable sale de simular la ruta con esos supuestos: en el primer semestre indicado ya terminó "
        "la mitad de las simulaciones y en el segundo, 9 de cada 10.</li>"
        f"{''.join(f'<li>{escape(item)}</li>' for item in data_assumptions(graph))}</ul>"
        f"<h2>Fuentes</h2><ul>{links}</ul>"
        "<p>Hecho con PrereqFlow. Confirma la matrícula con tu programa.</p></body></html>"
    )
