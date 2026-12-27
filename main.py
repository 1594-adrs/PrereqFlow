"""Punto de entrada de PrereqFlow: navegación y estado común de las páginas."""

import streamlit as st

from prereqflow import state, style

page = st.navigation(
    [
        st.Page("prereqflow/pages/routes.py", title="Rutas", default=True),
        st.Page("prereqflow/pages/semesters.py", title="Semestre a semestre", url_path="semestres"),
        st.Page("prereqflow/pages/progress.py", title="Avance", url_path="avance"),
        st.Page("prereqflow/pages/program.py", title="Programa", url_path="programa"),
    ],
    position="top",
)
st.set_page_config(page_title=f"{page.title} | PrereqFlow", layout="wide")
st.html(style.CSS)
# Streamlit deja abierto el menú lateral del móvil después de elegir una página.
st.html(
    """<script>
    document.documentElement.lang = "es";
    document.documentElement.onclick = event => {
        if (event.target.closest('[data-testid="stSidebarNavLink"]'))
            document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click();
    };
    </script>""",
    unsafe_allow_javascript=True,
)
state.start()
page.run()
