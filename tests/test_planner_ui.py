import unittest

from prereqflow.critical_path import FailureImpact
from prereqflow.models import Course
from prereqflow.modes.planner_ui import (
    comparison_rows,
    legend_html,
    plan_error_message,
    plan_lanes_html,
)


def _c(code, credits=3, name=None):
    return Course(code=code, name=name or f"Curso {code}", credits=credits)


class TestComparisonRows(unittest.TestCase):
    def test_rows_follow_mode_order_and_mark_selected(self):
        stats = {
            "balanced": {"semesters": 4, "credit_variance": 4.0},
            "fast": {"semesters": None, "credit_variance": None},
            "low_risk": {"semesters": 4, "credit_variance": 0.0},
            "optimal": {"semesters": 3, "credit_variance": 2.25, "optimal": True, "fallback": None},
        }
        rows = comparison_rows(stats, "balanced", 8)
        self.assertEqual(
            [r["Modo"] for r in rows],
            ["Óptimo (ILP)", "Balanceado (en pantalla)", "Rápido", "Bajo riesgo"],
        )
        self.assertEqual(rows[0]["Resultado"], "Óptimo demostrado")
        self.assertEqual(rows[0]["Desviación de créditos"], 1.5)
        self.assertEqual(rows[2]["Resultado"], "Sin plan en 8 semestres")
        self.assertIsNone(rows[2]["Desviación de créditos"])

    def test_unproven_optimal_names_the_fallback(self):
        stats = {"optimal": {"semesters": 5, "credit_variance": 1.0, "optimal": False, "fallback": "low_risk"}}
        self.assertEqual(comparison_rows(stats, "optimal", 8)[0]["Resultado"], "Sin demostrar: muestra Bajo riesgo")


class TestPlanLanes(unittest.TestCase):
    def test_slack_text_and_level_class_per_course(self):
        page = plan_lanes_html([[_c("A"), _c("D")], [_c("B")]], {"A": 0, "B": 0, "D": 1}, 18)
        self.assertIn("Semestre 1", page)
        self.assertIn("6 créditos", page)
        self.assertIn('class="pf-chip critical"', page)
        self.assertIn("<b>crítica</b>", page)
        self.assertIn('class="pf-chip tight"', page)
        self.assertIn("<b>holgura 1</b>", page)

    def test_failure_annotations_new_semester_and_overload(self):
        a, b, c = _c("A", 5), _c("B", 4), _c("C", 2)
        impact = FailureImpact(original_graduation=2, graduation=3, delayed={"A": (1, 2), "B": (2, 3)})
        page = plan_lanes_html([[a], [b, c]], {"A": 0, "B": 0, "C": 1}, 6, impact, "A")
        self.assertIn("pf-chip critical failed", page)
        self.assertIn("Reprobada: la repites en S2", page)
        self.assertIn("Se corre a S3", page)
        self.assertIn('class="pf-load over">6 créditos, 7 si repruebas', page)
        self.assertIn('class="pf-load">5 créditos</span>', page)
        self.assertIn("Semestre 3", page)
        self.assertIn("Llegan aquí: B", page)

    def test_escapes_course_names(self):
        page = plan_lanes_html([[_c("A", name="<script>x</script>")]], {"A": 2}, 18)
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)

    def test_empty_semester_is_explained(self):
        self.assertIn("Ninguna materia pendiente", plan_lanes_html([[], [_c("A")]], {"A": 0}, 18))

    def test_legend_states_meaning_in_text(self):
        legend = legend_html()
        self.assertIn("reprobarla retrasa tu grado", legend)
        self.assertIn("Holgura de 1 semestre", legend)


class TestPlanErrorMessage(unittest.TestCase):
    def test_semester_limit_suggests_a_fix(self):
        msg = plan_error_message("No feasible study plan could be completed within the semester limit", 18, 12)
        self.assertIn("12 semestres con 18 créditos", msg)

    def test_credit_limit_and_unknown(self):
        self.assertIn("más de 9 créditos", plan_error_message("Courses exceed the maximum credit limit: X", 9, 12))
        self.assertEqual(plan_error_message("boom", 18, 12), "No se pudo generar el plan: boom")
