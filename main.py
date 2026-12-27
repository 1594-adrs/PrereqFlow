"""Punto de entrada de la aplicación PrereqFlow.

Define la interfaz de usuario con Streamlit, integrando cuatro modos
de operación (Planificador, Editor, Carga de Archivos y Seguimiento)
que se cargan dinámicamente desde ``prereqflow/modes/``.

Carga el currículo oficial de Ingeniería de Sistemas y Computación de
la UTP desde ``data/utp_sistemas.json`` (fuentes en su clave ``source``).
"""

from pathlib import Path

import streamlit as st

from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.modes.planner_ui import render_planner_mode
from prereqflow.modes.editor_ui import render_editor_mode
from prereqflow.modes.uploader_ui import render_uploader_mode
from prereqflow.modes.tracker_ui import render_tracker_mode

PROGRAM_NAME = "UTP Ingeniería de Sistemas y Computación"
DATA_FILE = Path(__file__).resolve().parent / "data" / "utp_sistemas.json"


def load_data_graph() -> PrereqGraph:
    """Carga el currículo oficial UTP desde ``DATA_FILE``."""
    return load_graph_from_json(str(DATA_FILE))


def main() -> None:
    """Punto de entrada principal de la aplicación Streamlit."""
    st.set_page_config(page_title=f"PrereqFlow - {PROGRAM_NAME}", layout="wide")

    if "graph" not in st.session_state:
        st.session_state.graph = load_data_graph()
    if "data_source" not in st.session_state:
        st.session_state.data_source = "plan oficial UTP (data/utp_sistemas.json)"

    st.sidebar.title("PrereqFlow")
    st.sidebar.subheader(PROGRAM_NAME)

    app_mode = st.sidebar.radio(
        "Modo de la aplicación",
        ["Planificador", "Editor de cursos", "Cargar archivo", "Seguimiento"],
        index=0,
    )

    if app_mode == "Cargar archivo":
        render_uploader_mode()
        return

    graph = st.session_state.graph

    if app_mode == "Planificador":
        render_planner_mode(graph, st.session_state.data_source, PROGRAM_NAME)
    elif app_mode == "Editor de cursos":
        render_editor_mode(graph, DATA_FILE)
    elif app_mode == "Seguimiento":
        render_tracker_mode(graph)


if __name__ == "__main__":
    main()
