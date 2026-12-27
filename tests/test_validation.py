import json
import unittest

from prereqflow.uploader import _process_json_upload
from prereqflow.validation import validate_curriculum


def _course(code, semester, credits=3, **extra):
    return {"code": code, "name": code, "credits": credits, "semester": semester, **extra}


class TestValidateCurriculum(unittest.TestCase):
    def test_valid_curriculum_has_no_errors(self):
        data = {
            "courses": [_course("A", 1), _course("B", 2), _course("L", 2, credits=1)],
            "prerequisites": [{"course": "B", "prereq": "A"}],
            "co_requisites": [{"course": "B", "co_req": "L"}],
        }
        self.assertEqual(validate_curriculum(data), [])

    def test_prerequisite_in_same_or_later_semester(self):
        data = {
            "courses": [_course("A", 2), _course("B", 2), _course("C", 1)],
            "prerequisites": [{"course": "B", "prereq": "A"}, {"course": "C", "prereq": "A"}],
        }
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 2)
        self.assertIn("A (semestre 2) es prerrequisito de B (semestre 2)", errors[0])
        self.assertIn("A (semestre 2) es prerrequisito de C (semestre 1)", errors[1])

    def test_missing_semester_skips_order_check(self):
        data = {
            "courses": [_course("A", None), _course("B", 1)],
            "prerequisites": [{"course": "B", "prereq": "A"}],
        }
        self.assertEqual(validate_curriculum(data), [])

    def test_co_requisites_in_different_semesters(self):
        data = {
            "courses": [_course("A", 1, co_requisites=["B"]), _course("B", 2)],
            "co_requisites": [{"course": "B", "co_req": "A"}],
        }
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 1)
        self.assertIn("mismo semestre", errors[0])

    def test_unknown_codes(self):
        data = {
            "courses": [_course("A", 1, co_requisites=["ZZ"])],
            "prerequisites": [{"course": "A", "prereq": "X1"}],
        }
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 2)
        self.assertIn("código desconocido X1", errors[0])
        self.assertIn("código desconocido ZZ", errors[1])

    def test_non_positive_and_non_numeric_credits(self):
        data = {"courses": [_course("A", 1, credits=0), _course("B", 1, credits=-2), _course("C", 1, credits="x")]}
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 3)
        self.assertIn("A: los créditos deben ser mayores que 0 (tiene 0)", errors[0])
        self.assertIn("B: los créditos deben ser mayores que 0 (tiene -2)", errors[1])
        self.assertIn("C: créditos no numéricos", errors[2])

    def test_cycle_reported_with_path(self):
        data = {
            "courses": [_course("A", None), _course("B", None)],
            "prerequisites": [{"course": "B", "prereq": "A"}, {"course": "A", "prereq": "B"}],
        }
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 1)
        self.assertIn("Ciclo de prerrequisitos", errors[0])

    def test_invalid_offering_and_duplicates(self):
        data = {"courses": [_course("A", 1, semester_offered="impar"), _course("A", 1)]}
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 2)
        self.assertIn("semester_offered inválido", errors[0])
        self.assertIn("código duplicado", errors[1])


class TestUploaderValidation(unittest.TestCase):
    def test_upload_rejects_invalid_curriculum_with_all_messages(self):
        data = {
            "courses": [_course("A", 2), _course("B", 1, credits=0)],
            "prerequisites": [{"course": "B", "prereq": "A"}],
        }
        with self.assertRaises(ValueError) as ctx:
            _process_json_upload(json.dumps(data).encode("utf-8"), "bad.json")
        message = str(ctx.exception)
        self.assertIn("2 error(es)", message)
        self.assertIn("- B: los créditos deben ser mayores que 0", message)
        self.assertIn("- A (semestre 2) es prerrequisito de B (semestre 1)", message)
