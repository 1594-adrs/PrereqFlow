"""Persistencia de datos del grafo de prerrequisitos.

Proporciona funciones para serializar y deserializar el grafo de
asignaturas en formato JSON. Permite guardar y cargar planes
de estudio completos con todas sus relaciones.
"""

import json
from pathlib import Path

from .graph import PrereqGraph


def save_graph_to_json(graph: PrereqGraph, path: str) -> None:
    """Guarda el grafo completo en un archivo JSON.

    Serializa cursos, prerrequisitos y corequisitos en formato JSON
    con indentación para legibilidad.

    Args:
        graph: Grafo de prerrequisitos a guardar.
        path: Ruta del archivo JSON de salida.

    Complejidad: O(V + E).
    """
    data = graph.to_dict()
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def load_graph_from_json(path: str) -> PrereqGraph:
    """Carga un grafo desde un archivo JSON.

    Lee el archivo JSON generado por save_graph_to_json y reconstruye
    el grafo completo con todas sus relaciones.

    Args:
        path: Ruta del archivo JSON de entrada.

    Returns:
        Grafo de prerrequisitos reconstruido.

    Complejidad: O(V + E).
    """
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return PrereqGraph.from_dict(data)
