import json
import unittest

from prereqflow.graph import PrereqGraph
from prereqflow.models import Course
from prereqflow.uploader import _process_json_upload


class TestUploaderJSON(unittest.TestCase):
    def test_process_json_upload_valid(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="CS101", name="Intro", credits=3))
        graph.add_course(Course(code="CS102", name="Next", credits=3))
        graph.add_prerequisite("CS102", "CS101")
        data = graph.to_dict()
        content = json.dumps(data).encode("utf-8")
        result = _process_json_upload(content, "test.json")
        self.assertIsNotNone(result)
        self.assertIn("CS101", result.courses)
        self.assertIn("CS102", result.courses)
        self.assertEqual(result.get_prerequisites("CS102"), {"CS101"})

    def test_process_json_upload_missing_courses_key(self):
        content = json.dumps({"name": "no courses"}).encode("utf-8")
        with self.assertRaises(ValueError):
            _process_json_upload(content, "bad.json")

    def test_process_json_upload_invalid_json(self):
        content = b"not json"
        with self.assertRaises(json.JSONDecodeError):
            _process_json_upload(content, "bad.json")

    def test_process_json_upload_empty(self):
        content = json.dumps({"courses": {}, "prerequisites": {}}).encode("utf-8")
        result = _process_json_upload(content, "empty.json")
        self.assertIsNotNone(result)
        self.assertEqual(len(result.courses), 0)

    def test_process_json_upload_with_prereqs(self):
        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="Alpha", credits=2))
        graph.add_course(Course(code="B", name="Beta", credits=2))
        graph.add_prerequisite("B", "A")
        data = graph.to_dict()
        content = json.dumps(data).encode("utf-8")
        result = _process_json_upload(content, "prereqs.json")
        self.assertEqual(result.get_prerequisites("B"), {"A"})
