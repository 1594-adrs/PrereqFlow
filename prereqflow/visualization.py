"""Visualización interactiva de grafos de prerrequisitos.

Genera representaciones HTML interactivas del grafo de asignaturas
utilizando PyVis (wrapper de vis-network). Los nodos se colorean por
área académica o, si se entrega la holgura de un plan, por holgura; las
aristas sólidas representan prerrequisitos y las punteadas corequisitos.
También genera el diagrama Mermaid de las cadenas críticas.
"""

from typing import Any, Dict, Iterable, List, Optional, Tuple

from .critical_path import CriticalPathReport
from .graph import PrereqGraph

try:
    from pyvis.network import Network
except ImportError:
    Network = None

SLACK_LEVELS = ("critical", "tight", "loose", "none")
SLACK_COLORS = {
    "critical": "#fb8500",
    "tight": "#ffb703",
    "loose": "#8ecae6",
    "none": "#d5dde2",
}
SLACK_LABELS = {
    "critical": "Crítica (holgura 0): reprobarla retrasa tu grado",
    "tight": "Holgura de 1 semestre",
    "loose": "Holgura de 2 o más semestres",
    "none": "Aprobada o fuera del plan",
}


def slack_level(slack: Optional[int]) -> str:
    """Clasifica una holgura en 'critical', 'tight', 'loose' o 'none'."""
    if slack is None:
        return "none"
    if slack <= 0:
        return "critical"
    return "tight" if slack == 1 else "loose"


def slack_text(slack: Optional[int]) -> str:
    """Texto corto de la holgura para etiquetas (no depende del color)."""
    if slack is None:
        return "fuera del plan"
    if slack <= 0:
        return "crítica"
    return f"holgura {slack}"


def _area_color(area: Optional[str]) -> str:
    """Asigna un color hexadecimal según el área académica del curso.

    Mapea palabras clave del área a colores predefinidos. Si el área
    no coincide con ningún token conocido, retorna el color por defecto.

    Args:
        area: Nombre del área académica o None.

    Returns:
        Código hexadecimal de color (ej. '#8ecae6').
    """
    mapping = {
        "matemáticas": "#8ecae6",
        "programación": "#219ebc",
        "sistemas": "#fb8500",
        "redes": "#ffb703",
        "seguridad": "#023047",
        "inteligencia": "#219ebc",
        "proyecto": "#6a4c93",
        None: "#8ecae6",
    }
    if not area:
        return mapping[None]
    key = area.lower()
    for token, color in mapping.items():
        if token is not None and token in key:
            return color
    return mapping[None]


def _layout_options(hierarchical: bool, dark: bool) -> Dict[str, Any]:
    options: Dict[str, Any] = {
        "nodes": {"shape": "box", "margin": 8, "font": {"color": "#023047", "face": "sans-serif", "size": 16}},
        "edges": {"color": {"color": "#8aa4b1" if dark else "#073b4c"}, "width": 1},
        "interaction": {"hover": True, "keyboard": True},
    }
    if hierarchical:
        options["layout"] = {
            "hierarchical": {
                "enabled": True,
                "direction": "LR",
                "levelSeparation": 130,
                "nodeSpacing": 64,
                "treeSpacing": 64,
            }
        }
        options["physics"] = {"enabled": False}
        options["edges"]["smooth"] = {"type": "cubicBezier", "forceDirection": "horizontal"}
    else:
        options["physics"] = {"enabled": True}
    return options


def build_pyvis_network(
    graph: PrereqGraph,
    height: str = "650px",
    width: str = "100%",
    slack: Optional[Dict[str, int]] = None,
    levels: Optional[Dict[str, int]] = None,
    dark: bool = False,
) -> Any:
    """Construye una red interactiva de PyVis a partir del grafo.

    Sin ``slack`` los nodos se colorean por área; con ``slack`` se
    colorean por holgura y la etiqueta repite el nivel en texto. Con
    ``levels`` (curso → semestre) se usa un diseño jerárquico de
    izquierda a derecha por semestre.

    Args:
        graph: Grafo de prerrequisitos a visualizar.
        height: Altura del contenedor (ej. '650px').
        width: Ancho del contenedor (ej. '100%').
        slack: Holgura por curso planeado (ver ``plan_slack``).
        levels: Semestre por curso para el diseño jerárquico.
        dark: Usa fondo oscuro.

    Returns:
        Objeto Network de PyVis listo para renderizar.

    Raises:
        ImportError: Si pyvis no está instalado.
    """
    if Network is None:
        raise ImportError(
            "pyvis is required to build the prerequisite graph visualization. "
            "Install it with `pip install pyvis`."
        )
    net = Network(
        height=height,
        width=width,
        directed=True,
        bgcolor="#0e1a22" if dark else "#ffffff",
        cdn_resources="in_line",
    )
    for course in sorted(graph.courses.values(), key=lambda item: item.code):
        label = course.code if levels is not None else f"{course.code}\n{course.name}"
        title = f"{course.code} {course.name} ({course.credits} cr)"
        if not course.required:
            title += " - Electiva"
        extra: Dict[str, Any] = {}
        if slack is None:
            color: Any = _area_color(course.area)
        else:
            value = slack.get(course.code)
            level = slack_level(value)
            label += f"\n{slack_text(value)}"
            title += f" - {SLACK_LABELS[level]}"
            border = "#023047" if level == "critical" else SLACK_COLORS[level]
            color = {"background": SLACK_COLORS[level], "border": border}
            extra["borderWidth"] = 3 if level == "critical" else 1
        if levels is not None:
            extra["level"] = levels.get(course.code, 0)
            extra["shape"] = "box"
        net.add_node(course.code, label=label, title=title, color=color, **extra)
    for course_code, prereqs in graph.prerequisites.items():
        for prereq_code in prereqs:
            net.add_edge(prereq_code, course_code, arrows="to")
    for course_code, co_reqs in graph.co_requisites.items():
        for co_req_code in co_reqs:
            if course_code < co_req_code:
                net.add_edge(
                    course_code,
                    co_req_code,
                    color="#fb8500",
                    dashes=True,
                    title="Co-requisito",
                )
    net.options = _layout_options(levels is not None, dark)
    return net


def render_graph(
    graph: PrereqGraph,
    height: str = "650px",
    width: str = "100%",
    slack: Optional[Dict[str, int]] = None,
    levels: Optional[Dict[str, int]] = None,
    dark: bool = False,
) -> str:
    """Renderiza el grafo como HTML autocontenido (sin escribir archivos).

    Args:
        graph: Grafo de prerrequisitos a renderizar.
        height: Altura del visor.
        width: Ancho del visor.
        slack: Holgura por curso; activa el color por holgura.
        levels: Semestre por curso; activa el diseño por semestre.
        dark: Usa fondo oscuro.

    Returns:
        HTML completo del grafo interactivo, o un mensaje de error si
        pyvis no está instalado.
    """
    try:
        net = build_pyvis_network(graph, height, width, slack, levels, dark)
    except ImportError as exc:
        return (
            "<div style='padding: 1rem; font-family: sans-serif; color: #b00020;'>"
            f"<strong>Gráfico no disponible:</strong> {exc}</div>"
        )
    background = "#0e1a22" if dark else "#ffffff"
    frame_css = (
        f"<style>html,body{{margin:0;background:{background}}}"
        "center:has(h1:empty){display:none}.card{border:0!important}"
        "#mynetwork{border:0!important}</style>"
    )
    return net.generate_html().replace("</head>", frame_css + "</head>", 1)


def _chain_edges(chains: Iterable[List[str]]) -> List[Tuple[str, str]]:
    edges: List[Tuple[str, str]] = []
    for chain in chains:
        for pair in zip(chain, chain[1:]):
            if pair not in edges:
                edges.append(pair)
    return edges


def critical_chain_mermaid(
    graph: PrereqGraph,
    report: CriticalPathReport,
    semesters: Optional[Dict[str, int]] = None,
) -> str:
    """Diagrama Mermaid (flowchart LR) de las cadenas críticas.

    Incluye cada curso de ``report.chains``, las aristas de prerrequisito
    entre cursos consecutivos de una cadena y, punteados, los
    corequisitos entre cursos críticos.

    Args:
        graph: Grafo de prerrequisitos.
        report: Resultado de ``critical_path``.
        semesters: Semestre a mostrar por curso; por defecto ES.

    Returns:
        Código Mermaid listo para un bloque ```mermaid.
    """
    semesters = semesters or report.earliest
    nodes = sorted(
        {code for chain in report.chains for code in chain},
        key=lambda code: (report.earliest[code], code),
    )
    lines = ["flowchart LR"]
    for code in nodes:
        name = graph.courses[code].name.replace('"', "'")
        lines.append(f'    {code}["{code} {name}<br/>S{semesters.get(code, "?")}"]')
    for prereq, course in _chain_edges(report.chains):
        lines.append(f"    {prereq} --> {course}")
    critical = set(nodes)
    for code in nodes:
        for partner in sorted(graph.get_co_requisites(code)):
            if partner in critical and code < partner:
                lines.append(f"    {code} -.- {partner}")
    if nodes:
        lines.append("    classDef critical fill:#fff1e0,stroke:#fb8500,stroke-width:2px,color:#023047")
        lines.append(f"    class {','.join(nodes)} critical")
    return "\n".join(lines)
