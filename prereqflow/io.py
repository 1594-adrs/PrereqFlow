"""Lectura de planes de estudio en JSON."""

import json

from .graph import PrereqGraph


def load_graph_from_json(path: str) -> PrereqGraph:
    """Construye el grafo de un archivo JSON con el formato de ``PrereqGraph.to_dict``."""
    with open(path, "r", encoding="utf-8") as handle:
        return PrereqGraph.from_dict(json.load(handle))
