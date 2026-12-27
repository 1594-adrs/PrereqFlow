import json
import unittest
from pathlib import Path

from prereqflow.graph import PrereqGraph
from prereqflow.io import load_graph_from_json
from prereqflow.models import ElectiveRule
from prereqflow.validation import curriculum_warnings, validate_curriculum

ROOT = Path(__file__).resolve().parent.parent
UTP_JSON = ROOT / "data" / "utp_sistemas.json"


class TestIO(unittest.TestCase):
    def test_load_utp_curriculum_json(self):
        graph = load_graph_from_json(str(UTP_JSON))
        self.assertEqual(len(graph.courses), 81)
        self.assertEqual(sum(len(p) for p in graph.prerequisites.values()), 45)
        self.assertEqual(graph.courses["CB1B3"].semester, 1)
        self.assertEqual(graph.courses["IS066"].semester, 10)
        self.assertEqual(graph.courses["IS503"].min_completed_credits, 60)
        self.assertIn("plan_page", graph.source)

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
