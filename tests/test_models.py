import unittest

from prereqflow.models import Course


class TestSemesterOffered(unittest.TestCase):
    def test_parity_strings_from_dict(self):
        odd = Course.from_dict({"code": "A", "name": "A", "semester_offered": "odd"})
        even = Course.from_dict({"code": "B", "name": "B", "semester_offered": "even"})
        both = Course.from_dict({"code": "C", "name": "C", "semester_offered": None})
        self.assertEqual([odd.is_offered_in_semester(s) for s in (1, 2, 3)], [True, False, True])
        self.assertEqual([even.is_offered_in_semester(s) for s in (1, 2, 3)], [False, True, False])
        self.assertTrue(all(both.is_offered_in_semester(s) for s in (1, 2, 3)))

    def test_parity_string_in_constructor(self):
        course = Course(code="A", name="A", semester_offered="EVEN")
        self.assertEqual(course.semester_offered, [2])

    def test_legacy_list_still_supported(self):
        course = Course.from_dict({"code": "A", "name": "A", "semester_offered": [1, 2]})
        self.assertEqual(course.semester_offered, [1, 2])

    def test_invalid_value_rejected(self):
        with self.assertRaises(ValueError):
            Course(code="A", name="A", semester_offered="impar")
