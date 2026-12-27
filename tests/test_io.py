import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json, save_graph_to_json
from prereqflow.models import Course, ElectiveRule
from prereqflow.validation import curriculum_warnings, validate_curriculum

ROOT = Path(__file__).resolve().parent.parent
UTP_JSON = ROOT / "data" / "utp_sistemas.json"


class TestIO(unittest.TestCase):
    def test_save_and_load_graph_to_json(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            graph = PrereqGraph()
            graph.add_course(Course(code="CS101", name="Intro", credits=3))
            graph.add_course(Course(code="CS102", name="Next", credits=3, area="Matemáticas"))
            graph.add_prerequisite("CS102", "CS101")

            json_path = tmp_path / "graph.json"
            save_graph_to_json(graph, str(json_path))
            loaded = load_graph_from_json(str(json_path))

            self.assertIn("CS101", loaded.courses)
            self.assertIn("CS102", loaded.courses)
            self.assertEqual(loaded.get_prerequisites("CS102"), {"CS101"})
            self.assertEqual(loaded.courses["CS102"].area, "Matemáticas")

    def test_load_utp_curriculum_json(self):
        graph = load_graph_from_json(str(UTP_JSON))
        self.assertEqual(len(graph.courses), 81)
        self.assertEqual(sum(len(p) for p in graph.prerequisites.values()), 45)
        self.assertEqual(graph.courses["CB1B3"].semester, 1)
        self.assertEqual(graph.courses["IS066"].semester, 10)
        self.assertEqual(graph.courses["IS503"].min_completed_credits, 60)
        self.assertIn("plan_page", graph.source)
        self.assertFalse(graph.detect_cycle())

    def test_utp_curriculum_is_valid_and_marks_its_assumptions(self):
        with open(UTP_JSON, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(validate_curriculum(data), [])
        warnings = curriculum_warnings(data)
        self.assertEqual(len(warnings), 1)
        self.assertIn("IS962 (semestre 9) exige aprobar antes IS873 (semestre 9)", warnings[0])
        graph = PrereqGraph.from_dict(data)
        self.assertEqual(graph.program, "Ingeniería de Sistemas y Computación")
        self.assertEqual(graph.credit_cap, 21)
        self.assertEqual(graph.assumed_prerequisites, {("IS066", "IS962")})
        self.assertEqual(
            graph.elective_groups,
            {
                "Deportes II (electiva deportiva)": ElectiveRule(1, True),
                "Electiva A1 (Base)": ElectiveRule(2, True),
                "Electiva A2 (Base)": ElectiveRule(2, True),
            },
        )

    def test_every_distributed_plan_loads_and_round_trips(self):
        paths = [UTP_JSON, *sorted((ROOT / "examples").glob("*.json"))]
        self.assertEqual(len(paths), 12)
        for path in paths:
            with self.subTest(path=path.name):
                with open(path, encoding="utf-8") as handle:
                    raw = json.load(handle)
                self.assertEqual(validate_curriculum(raw), [])
                self.assertFalse([w for w in curriculum_warnings(raw) if "electivas" in w])
                self.assertTrue(raw["program"])
                self.assertTrue(raw["source"])
                graph = PrereqGraph.from_dict(raw)
                once = graph.to_dict()
                self.assertEqual(PrereqGraph.from_dict(json.loads(json.dumps(once))).to_dict(), once)
                self.assertEqual(validate_curriculum(once), [])
                self.assertEqual(
                    {(e["course"], e["prereq"]) for e in raw["prerequisites"]},
                    {(e["course"], e["prereq"]) for e in once["prerequisites"]},
                )

    def test_save_keeps_accents_readable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "graph.json"
            graph = PrereqGraph()
            graph.add_course(Course(code="SEÑ101", name="Señales y Sistemas"))
            save_graph_to_json(graph, str(path))
            self.assertIn("Señales y Sistemas", path.read_text(encoding="utf-8"))

    def test_failed_save_keeps_the_previous_file(self):
        def half_write(self, text, encoding=None):
            with open(self, "w", encoding=encoding) as handle:
                handle.write(text[:10])
            raise OSError("disk full")

        graph = PrereqGraph()
        graph.add_course(Course(code="A", name="A"))
        for target, replacement in (
            ("prereqflow.io.Path.write_text", half_write),
            ("prereqflow.io.os.replace", mock.Mock(side_effect=OSError("locked"))),
        ):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as temp_dir:
                path = Path(temp_dir) / "graph.json"
                path.write_text("original", encoding="utf-8")
                with mock.patch(target, replacement), self.assertRaises(OSError):
                    save_graph_to_json(graph, str(path))
                self.assertEqual(path.read_text(encoding="utf-8"), "original")
                self.assertEqual([p.name for p in Path(temp_dir).iterdir()], ["graph.json"])

    def test_source_metadata_survives_save(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "graph.json"
            graph = PrereqGraph.from_dict(
                {"source": {"plan_page": "https://example.edu"}, "courses": [{"code": "A", "name": "A"}]}
            )
            save_graph_to_json(graph, str(path))
            self.assertEqual(load_graph_from_json(str(path)).source, {"plan_page": "https://example.edu"})
            plain = PrereqGraph()
            save_graph_to_json(plain, str(path))
            with open(path, encoding="utf-8") as handle:
                self.assertNotIn("source", json.load(handle))
