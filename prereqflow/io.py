"""Persistencia de datos del grafo de prerrequisitos.

Proporciona funciones para serializar y deserializar el grafo de
asignaturas en formato JSON. Permite guardar y cargar planes
de estudio completos con todas sus relaciones.
"""

import json
import os
from pathlib import Path
from uuid import uuid4

from .graph import PrereqGraph


def save_graph_to_json(graph: PrereqGraph, path: str) -> None:
    """Guarda el grafo completo en un archivo JSON, de forma atómica.

    Escribe un archivo temporal en la misma carpeta y luego reemplaza el
    destino: si algo falla, el archivo anterior queda intacto.

    Args:
        graph: Grafo de prerrequisitos a guardar.
        path: Ruta del archivo JSON de salida.

    Complejidad: O(V + E log E).
    """
    text = json.dumps(graph.to_dict(), indent=2, ensure_ascii=False)
    target = Path(path)
    temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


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
