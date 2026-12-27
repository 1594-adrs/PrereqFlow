import json
import unittest

from prereqflow.state import parse_plan
from prereqflow.validation import (
    MAX_COURSES,
    MAX_ERRORS,
    MAX_RELATIONS,
    curriculum_warnings,
    validate_curriculum,
)


def _course(code, semester=None, credits=3, **extra):
    return {"code": code, "name": code, "credits": credits, "semester": semester, **extra}


def _prereqs(*pairs):
    return [{"course": course, "prereq": prereq} for course, prereq in pairs]


def _co_reqs(*pairs):
    return [{"course": course, "co_req": co_req} for course, co_req in pairs]


class TestValidateCurriculum(unittest.TestCase):
    def assert_single_error(self, data, *fragments):
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 1, errors)
        for fragment in fragments:
            self.assertIn(fragment, errors[0])
        self.assertNotRegex(errors[0], r"\b(None|True|False|inf|nan)\b|[{\[]'|\b(\w+) y \2 van")
        self.assertEqual(curriculum_warnings(data), [])

    def test_valid_curriculum_has_no_errors(self):
        data = {
            "program": "Biología",
            "credit_cap": 21,
            "elective_groups": [{"name": "G", "required": 1, "assumed": True}],
            "courses": [
                _course("A", 1),
                _course("B", 2, area=None, elective_group=None, min_completed_credits=None, semester_offered=None),
                _course("L", 2, credits=1, semester_offered="even", metadata={"nota": None}),
                _course("E", 3, required=False, elective_group="G", semester_offered=[1, 2]),
            ],
            "prerequisites": [{"course": "B", "prereq": "A", "assumed": True}],
            "co_requisites": _co_reqs("BL"),
        }
        self.assertEqual(validate_curriculum(data), [])
        self.assertEqual(curriculum_warnings(data), [])

    def test_wrong_field_values(self):
        cases = [
            ('"semester": "3"', "semestre sugerido", 'pusiste "3"'),
            ('"semester": 15', "de 1 a 14"),
            ('"semester": 0', "de 1 a 14"),
            ('"semester": 1.5', "pusiste 1.5"),
            ('"credits": 13', "de 1 a 12"),
            ('"credits": 0', "de 1 a 12"),
            ('"credits": 2.7', "pusiste 2.7"),
            ('"credits": true', "pusiste true"),
            ('"credits": null', "está vacío"),
            ('"credits": Infinity', "pusiste Infinity"),
            ('"min_completed_credits": 301', "de 0 a 300"),
            ('"semester_offered": [3]', "impares"),
            ('"semester_offered": []', "impares"),
            ('"semester_offered": "impar"', 'pusiste "impar"'),
            ('"required": null', "«required»"),
            ('"required": "no"', "«required»"),
            ('"metadata": null', "«metadata»"),
            ('"co_requisites": null', "«co_requisites»"),
            ('"co_requisites": [null]', "«co_requisites»"),
            ('"name": " "', "nombre"),
            ('"area": 3', "«area»"),
            ('"elective_group": ["G"]', "«elective_group»", "una lista"),
        ]
        for field, *fragments in cases:
            with self.subTest(field=field):
                course = _course("A") | json.loads("{" + field + "}")
                self.assert_single_error({"courses": [course]}, "A: ", *fragments)

    def test_missing_credits_or_name(self):
        self.assert_single_error({"courses": [{"code": "A", "name": "A"}]}, "créditos")
        self.assert_single_error({"courses": [{"code": "A", "credits": 3}]}, "nombre")

    def test_wrong_structure(self):
        cases = [
            ([1], "«courses»"),
            ({}, "«courses»"),
            ({"courses": None}, "«courses»", "está vacío"),
            ({"courses": [], "prerequisites": None}, "«prerequisites»"),
            ({"courses": [], "co_requisites": "A"}, "«co_requisites»"),
            ({"courses": [], "elective_groups": 1}, "«elective_groups»"),
            ({"courses": [3]}, "Materia #1"),
            ({"courses": [{"name": "A", "credits": 3}]}, "Materia #1", "código"),
            ({"courses": [_course("A"), _course(" a ")]}, "repetido"),
            ({"courses": [], "program": 1}, "«program»"),
            ({"courses": [], "source": []}, "«source»"),
            ({"courses": [], "credit_cap": float("inf")}, "«credit_cap»", "Infinity"),
            ({"courses": [], "credit_cap": 0}, "«credit_cap»"),
            ({"courses": [_course("A")], "prerequisites": [None]}, "Prerrequisito #1"),
            ({"courses": [_course("A")], "co_requisites": [{"course": "A"}]}, "Corequisito #1", "«co_req»"),
            (
                {"courses": [_course("A"), _course("B")],
                 "prerequisites": [{"course": "B", "prereq": "A", "assumed": 1}]},
                "«assumed»",
            ),
        ]
        for data, *fragments in cases:
            with self.subTest(data=data):
                self.assert_single_error(data, *fragments)

    def test_size_limits(self):
        courses = [_course(f"C{i}") for i in range(MAX_COURSES)]
        edges = _prereqs(*[("C1", "C0")] * MAX_RELATIONS)
        self.assertEqual(validate_curriculum({"courses": courses, "prerequisites": edges}), [])
        self.assert_single_error({"courses": [*courses, _course("X")]}, "501 materias", "500")
        courses[2]["co_requisites"] = ["C3"]
        self.assert_single_error({"courses": courses, "prerequisites": edges}, "3001 relaciones", "3000")

    def test_long_texts_are_rejected_without_being_quoted_in_full(self):
        long_code, long_text = "Z" * 41, "Z" * 201
        plans = [
            {"courses": [_course(long_code) | {"name": "A"}]},
            {"courses": [_course("A") | {"name": long_text}]},
            {"courses": [_course("A", area=long_text)]},
            {"courses": [_course("A", elective_group=long_text)]},
            {"courses": [_course("A", co_requisites=[long_code])]},
            {"courses": [_course("A")], "prerequisites": _prereqs(("A", long_code))},
            {"courses": [_course("A")], "co_requisites": _co_reqs((long_code, "A"))},
            {"courses": [], "elective_groups": [{"name": long_text, "required": 1}]},
            {"courses": [], "program": long_text},
        ]
        for data in plans:
            with self.subTest(data=data):
                self.assert_single_error(data, "el máximo es")
                self.assertLess(len(validate_curriculum(data)[0]), 150)

    def test_error_list_is_capped(self):
        data = {"courses": [_course("A", co_requisites=[f"X{i}" for i in range(MAX_RELATIONS)])]}
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), MAX_ERRORS + 1)
        self.assertIn(f"{MAX_RELATIONS - MAX_ERRORS} errores más", errors[-1])

    def test_unknown_codes_and_self_references(self):
        data = {
            "courses": [_course("A", 1, co_requisites=["ZZ"])],
            "prerequisites": _prereqs(("A", "X1")),
        }
        errors = validate_curriculum(data)
        self.assertEqual(len(errors), 2)
        self.assertIn("código X1", errors[0])
        self.assertIn("código ZZ", errors[1])
        self.assert_single_error({"courses": [_course("A")], "prerequisites": _prereqs("AA")}, "sí misma")

    def test_cycle_reported_with_path(self):
        data = {
            "courses": [_course(code) for code in "ABC"],
            "prerequisites": _prereqs("BA", "CB", "AC"),
        }
        self.assert_single_error(data, "en círculo: A → B → C → A")

    def test_long_chain_and_long_cycle_do_not_overflow(self):
        codes = [f"C{i:03d}" for i in range(MAX_COURSES)]
        data = {
            "courses": [_course(code) for code in reversed(codes)],
            "prerequisites": _prereqs(*zip(codes, codes[1:])),
        }
        self.assertEqual(validate_curriculum(data), [])
        data["prerequisites"] += _prereqs((codes[-1], codes[0]))
        self.assert_single_error(data, "en círculo")

    def test_prerequisite_contradicts_co_requisite(self):
        courses = [_course(code) for code in "ABCD"]
        cases = [
            (_prereqs("BA"), _co_reqs("AB"), ("A y B van en el mismo semestre", "B también exige aprobar A")),
            (_prereqs("CA"), _co_reqs("AB", "BC"), ("A y C van en el mismo semestre", "C también exige aprobar A")),
            (_prereqs("CA", "BC"), _co_reqs("AB"), ("C exige aprobar A", "B exige aprobar C", "A y B van")),
            (_prereqs("CA", "BD"), _co_reqs("AB", "CD"), ("se contradicen", "A y B van", "C y D van")),
        ]
        for prerequisites, co_requisites, fragments in cases:
            with self.subTest(prerequisites=prerequisites):
                self.assert_single_error(
                    {"courses": courses, "prerequisites": prerequisites, "co_requisites": co_requisites},
                    *fragments,
                )
        declared = [_course("A", co_requisites=["B"]), _course("B")]
        self.assert_single_error({"courses": declared, "prerequisites": _prereqs("BA")}, "B también exige")

    def test_elective_rules(self):
        options = [_course(code, required=False, elective_group="G") for code in "AB"]
        cases = [
            ([{"name": "G", "required": 3}], ("pide elegir 3 y solo tiene 2",)),
            ([{"name": "H", "required": 1}], ("«H»", "solo tiene 0")),
            ([{"name": "G", "required": 0}], ("«G»", "desde 1")),
            ([{"name": "G", "required": None}], ("«G»", "está vacío")),
            ([{"name": "G", "required": 1, "assumed": "sí"}], ("«assumed»",)),
            ([{"required": 1}], ("#1", "«name»")),
            ([{"name": "G", "required": 1}] * 2, ("repetido",)),
        ]
        for rules, fragments in cases:
            with self.subTest(rules=rules):
                self.assert_single_error({"courses": options, "elective_groups": rules}, *fragments)
        self.assertEqual(
            validate_curriculum({"courses": options, "elective_groups": [{"name": "G", "required": 2}]}), []
        )
        options[0]["required"] = True
        self.assert_single_error(
            {"courses": options, "elective_groups": [{"name": "G", "required": 2}]}, "solo tiene 1"
        )


class TestCurriculumWarnings(unittest.TestCase):
    def assert_only_warning(self, data, *fragments):
        self.assertEqual(validate_curriculum(data), [])
        warnings = curriculum_warnings(data)
        self.assertEqual(len(warnings), 1, warnings)
        for fragment in fragments:
            self.assertIn(fragment, warnings[0])

    def test_prerequisite_in_same_or_later_semester(self):
        for semester in (1, 2):
            self.assert_only_warning(
                {"courses": [_course("A", 2), _course("B", semester)], "prerequisites": _prereqs("BA")},
                f"B (semestre {semester}) exige aprobar antes A (semestre 2)",
            )

    def test_missing_semester_skips_order_check(self):
        data = {
            "courses": [_course("A"), _course("B", 1), _course("C", 2)],
            "prerequisites": _prereqs("BA"),
            "co_requisites": _co_reqs("AC"),
        }
        self.assertEqual(curriculum_warnings(data), [])

    def test_co_requisites_in_different_semesters_reported_once(self):
        self.assert_only_warning(
            {"courses": [_course("A", 1, co_requisites=["B"]), _course("B", 2)], "co_requisites": _co_reqs("BA")},
            "A y B van en el mismo semestre",
        )

    def test_elective_group_without_rule(self):
        self.assert_only_warning(
            {"courses": [_course(code, required=False, elective_group="G") for code in "AB"]},
            "«G» no dice cuántas",
        )

    def test_required_course_inside_an_elective_group(self):
        self.assert_only_warning({"courses": [_course("A", elective_group="G")]}, "obligatoria")

    def test_empty_plan(self):
        self.assert_only_warning({"courses": []}, "no tiene materias")


class TestUploadedPlan(unittest.TestCase):
    def test_rejection_lists_every_error_in_its_own_line(self):
        data = {"courses": [_course("A", "2"), _course("B", 1, credits=0)]}
        with self.assertRaises(ValueError) as ctx:
            parse_plan(json.dumps(data).encode("utf-8"))
        lines = str(ctx.exception).splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("A: revisa el semestre sugerido", lines[0])
        self.assertIn("B: revisa los créditos", lines[1])
