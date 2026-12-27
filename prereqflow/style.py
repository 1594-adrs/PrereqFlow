"""Estilos y piezas de presentación comunes a las páginas.

Los nombres de materias vienen de archivos ajenos: en HTML pasan por
``escape`` y en textos con formato, por ``md``.
"""

import re
from typing import Dict, Iterable, List

from .diagnosis import SOURCED_STATUS
from .graph import PrereqGraph
from .routes import Route, SemesterPlan, unit_label

CSS = """<style>
:root {
  --ink: light-dark(#023047, #e6eef2);
  --soft: light-dark(#3d5b69, #a9bec8);
  --petrol: light-dark(#126782, #5bb8d4);
  --block: light-dark(#5f8fa1, #5a8b9e);
  --mist: light-dark(#eef5f8, #172832);
  --line: light-dark(#c9dbe3, #2b4250);
  --marker: #ffd23f;
  --marker-ink: #1f1a00;
}
[data-testid="stMainBlockContainer"] { max-width: 76rem; padding-top: 5rem; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * { color: var(--soft); opacity: 1; }
[data-testid="stMainBlockContainer"] [data-testid="stPageLink"] a { padding-left: 0; padding-right: 0; background: none; }
[data-testid="stMainBlockContainer"] [data-testid="stPageLink"] p { color: var(--petrol); text-decoration: underline; text-underline-offset: .2em; }
[data-testid="stMainBlockContainer"] button[data-selected] { background: var(--petrol) !important; border-color: var(--petrol) !important; }
[data-testid="stMainBlockContainer"] button[data-selected] p { color: light-dark(#ffffff, #0e1a22); }
:where([data-testid="stApp"]) :is(a, summary, iframe):focus-visible { outline: 3px solid var(--petrol) !important; outline-offset: 2px; }
.pf { color: var(--ink); line-height: 1.5; }
.pf p, .pf ul, .pf ol { margin: 0; }
.pf-context { color: var(--soft); }
.pf-lead { font-size: 1.125rem; max-width: 44rem; }
.pf mark { background: var(--marker); color: var(--marker-ink); padding: 0 .25em; border-radius: 2px; box-decoration-break: clone; -webkit-box-decoration-break: clone; }
.pf-soft { color: var(--soft); font-size: .875rem; }

.pf table { border-collapse: collapse; width: 100%; }
.pf th, .pf td { border: 0; text-align: left; vertical-align: top; font-weight: 400; }
.pf caption { text-align: left; color: var(--soft); font-size: .875rem; padding-bottom: .5rem; }

.pf-compare { table-layout: fixed; }
.pf-compare th[scope=row] { width: 19%; padding: .75rem 1rem .75rem 0; border-top: 1px solid var(--line); }
.pf-compare thead td { width: 19%; }
.pf-compare td { padding: .75rem 1rem; border-top: 1px solid var(--line); }
.pf-compare thead td { border-top: 0; }
.pf-compare thead th { padding: .75rem 1rem; font-weight: 700; font-size: 1.25rem; border-top: 4px solid transparent; }
.pf-compare .on { background: var(--mist); }
.pf-compare thead .on { border-top-color: var(--petrol); }
.pf-compare .pf-value { font-weight: 700; font-size: 1.25rem; font-variant-numeric: tabular-nums; }
.pf-compare thead .pf-soft { font-weight: 400; }
.pf-compare .pf-who { display: none; font-weight: 700; }
.pf-yours { float: right; font-size: .875rem; line-height: 1.875rem; font-weight: 400; color: var(--petrol); }
.pf-shape { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: 3px; align-items: end; height: 8rem; border-bottom: 1px solid var(--ink); }
.pf-shape span { display: flex; flex-direction: column-reverse; gap: 2px; }
.pf-shape i { background: var(--block); border-radius: 1px; min-height: 0; }
.pf-shape .key { background: var(--marker); outline: 1.5px solid light-dark(#023047, #ffd23f); outline-offset: -1.5px; }

.pf-dist { table-layout: fixed; max-width: 62rem; }
.pf-dist th[scope=row], .pf-dist thead td { width: 11rem; }
.pf-dist th[scope=row] { padding-right: 1rem; vertical-align: bottom; }
.pf-dist tbody td, .pf-dist thead th { text-align: center; padding: .25rem .125rem 0; vertical-align: bottom; font-variant-numeric: tabular-nums; }
.pf-dist tbody th, .pf-dist tbody td { border-bottom: 1px solid var(--line); }
.pf-dist .bar { display: block; margin: .125rem auto 0; width: 70%; max-width: 3rem; background: var(--block); border-radius: 4px 4px 0 0; }
.pf-dist .on .bar { background: var(--petrol); }
.pf-dist .on th, .pf-dist .on td { font-weight: 700; }

.pf .pf-keys { display: grid; gap: 1.25rem; margin: 0; padding: 0; list-style: none; }
.pf .pf-keys li { max-width: 40rem; margin: 0; padding: 0; }
.pf-keys strong { font-size: 1.125rem; }
.pf-list td, .pf-list th { padding: .5rem .75rem .5rem 0; border-top: 1px solid var(--line); }
.pf-list thead th { color: var(--soft); font-size: .875rem; border-top: 0; }
.pf-list .n { text-align: right; font-variant-numeric: tabular-nums; width: 5.5rem; }

.pf.pf-facts { display: flex; flex-wrap: wrap; gap: 1rem 2.5rem; margin: 0; padding: 0; }
.pf-facts dt { color: var(--soft); font-size: .875rem; }
.pf-facts dd { margin: 0; font-weight: 700; font-size: 1.25rem; }
.pf-findings h3 { font-size: 1.125rem; margin: 0; padding: 0; }
.pf-findings ul, ul.pf-findings { padding-left: 1.25rem; margin: .25rem 0 1.25rem; max-width: 52rem; }
.pf-findings li { margin: 0 0 .5rem; }
.pf-findings a { color: var(--petrol); overflow-wrap: anywhere; }
.pf-findings summary { cursor: pointer; color: var(--petrol); }

@media (max-width: 40rem) {
  [data-testid="stMainBlockContainer"] { padding-left: 1rem; padding-right: 1rem; }
  .pf-compare tr { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .pf-compare thead td, .pf-dist thead td { display: none; }
  .pf-compare th[scope=row] { grid-column: 1 / -1; width: auto; padding: .75rem 0 .25rem; }
  .pf-compare td { padding: .25rem .5rem .75rem; border-top: 0; }
  .pf-compare thead th { padding: .5rem; font-size: clamp(.9375rem, 4.5vw, 1.0625rem); }
  .pf-compare .pf-value { font-size: 1.125rem; }
  .pf-compare .prose td { grid-column: 1 / -1; padding: .5rem; }
  .pf-compare .pf-who { display: inline; }
  .pf-compare thead th { display: flex; flex-direction: column; }
  .pf-yours { order: 1; line-height: 1.5; }
  .pf-shape { height: 6rem; gap: 2px; }
  .pf-dist tr { display: grid; grid-template-columns: repeat(var(--columns), minmax(0, 1fr)); align-items: end; }
  .pf-dist tbody th[scope=row], .pf-dist tbody td { border-bottom: 0; }
  .pf-dist tbody tr { grid-template-rows: auto auto; border-bottom: 1px solid var(--line); padding-top: .75rem; }
  .pf-dist th[scope=row] { grid-column: 1 / -1; grid-row: 1; width: auto; }
  .pf-dist tbody td { grid-row: 2; }
  .pf-dist .bar { width: 80%; }
  .pf-many :is(thead th, tbody td) { font-size: .75rem; padding-left: 0; padding-right: 0; }
}
</style>"""


def md(text: str) -> str:
    """Texto ajeno dentro de un componente que interpreta Markdown."""
    # Streamlit convierte en enlace las direcciones sueltas aunque estén escapadas; el carácter invisible las corta.
    text = re.sub(r"(https?:|www|@)(?=[/.\w])", "\\1\N{WORD JOINER}", text, flags=re.IGNORECASE)
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~$:])", r"\\\1", text)


def number(value: float) -> str:
    """Una cifra decimal como máximo, con coma."""
    return f"{value:.1f}".removesuffix(".0").replace(".", ",")


def percent(value: float) -> str:
    if 0 < value < 0.01:
        return "menos de 1 %"
    if 0.99 < value < 1:
        return "más de 99 %"
    return f"{value:.0%}".replace("%", " %")


def count(value: int, one: str, many: str) -> str:
    return f"{value} {one if value == 1 else many}"


def semesters(value: int) -> str:
    return count(value, "semestre", "semestres")


def courses(value: int) -> str:
    return count(value, "materia", "materias")


def credits(value: int) -> str:
    return count(value, "crédito", "créditos")


def span(low: int, high: int) -> str:
    """Un semestre o un rango corto: ``10``, ``10 u 11``, ``10 a 12``."""
    if low == high:
        return str(low)
    if high > low + 1:
        return f"{low} a {high}"
    return f"{low} {'u' if high in (8, 11) else 'o'} {high}"


def realistic(route: Route) -> str:
    """En cuántos semestres se gradúa la mitad de las simulaciones y en cuántos, 9 de cada 10."""
    return f"{span(route.median_semesters, route.likely_semesters)} {'semestre' if route.likely_semesters == 1 else 'semestres'}"


def semester_name(position: int, left: int = 0) -> str:
    """Nombre del semestre; con materias ya aprobadas, dice que se cuenta entre los `left` que faltan."""
    if not left:
        return f"Semestre {position}"
    return "Próximo semestre" if position == 1 else f"Semestre {position} de los {left} que te faltan"


def some_names(graph: PrereqGraph, codes: Iterable[str]) -> str:
    """Enumeración corta: tres nombres y cuántos más."""
    names = [unit_label(graph, code) for code in codes]
    if len(names) > 3:
        names = names[:3] + [f"{len(names) - 3} más"]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} y {names[-1]}"


def unit_credits(graph: PrereqGraph, semester: SemesterPlan) -> Dict[str, float]:
    """Créditos por materia; los cupos de electiva se reparten lo que falta para el total."""
    known = {code: graph.courses[code].credits for code in semester.courses if code in graph.courses}
    slots = [code for code in semester.courses if code not in known]
    return {code: known.get(code, (semester.credits - sum(known.values())) / max(len(slots), 1)) for code in semester.courses}


def labelled(graph: PrereqGraph, code: str) -> str:
    """Nombre y código, con el nombre primero porque es lo que se busca."""
    name = unit_label(graph, code)
    return f"{name} ({code})" if code in graph.courses else name


def notes(graph: PrereqGraph, code: str) -> List[str]:
    """Lo que conviene saber sobre los datos de una materia, en frases cortas."""
    if code not in graph.courses:
        return ["electiva por elegir"]
    result = [
        f"exigir {graph.courses[prereq].name} antes es un supuesto"
        for prereq in sorted(graph.get_prerequisites(code)) if (code, prereq) in graph.assumed_prerequisites
    ]
    status = graph.courses[code].metadata.get("requisite_status")
    if status and status != SOURCED_STATUS:
        result.append("requisitos sin confirmar")
    return result


def route_shape(graph: PrereqGraph, route: Route, total: int, cap: int) -> str:
    """La ruta en miniatura: una columna por semestre y un bloque por materia, tan alto como sus créditos."""
    columns = ""
    for semester in route.semesters:
        keys = {item.code for item in semester.key_courses}
        heights = unit_credits(graph, semester)
        blocks = "".join(
            f'<i{" class=key" if code in keys else ""} style="flex:{heights[code]:.2f}"></i>'
            for code in sorted(semester.courses, key=lambda unit: unit not in keys)
        )
        columns += f'<span style="height:{semester.credits / cap:.0%}">{blocks}</span>'
    columns += "<span></span>" * (total - len(route.semesters))
    low, high = min(s.credits for s in route.semesters), max(s.credits for s in route.semesters)
    return (
        f'<div class="pf-shape" role="img" aria-label="{semesters(len(route.semesters))}, de {low} a {credits(high)}">'
        f"{columns}</div>"
    )
