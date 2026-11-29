import json
import unittest
from bench import ROOT, read_rows, score, validate


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.cases = read_rows(ROOT / "cases.jsonl")
        self.sources = json.loads((ROOT / "sources.json").read_text())

    def test_catalog(self):
        self.assertEqual(validate(self.cases, self.sources)["approved_sources"], 0)

    def test_approval_fails(self):
        self.sources[0]["approved_uses"] = ["training"]
        with self.assertRaises(ValueError):
            validate(self.cases, self.sources)

    def test_perfect(self):
        rows = [{"id": c["id"], "answer": c["expected"]} for c in self.cases]
        self.assertEqual(score(self.cases, rows)["correct"], len(self.cases))

    def test_missing(self):
        self.assertEqual(score(self.cases, [])["missing"], len(self.cases))

    def test_duplicate(self):
        row = {"id": self.cases[0]["id"], "answer": "96"}
        with self.assertRaises(ValueError):
            score(self.cases, [row, row])

    def test_unknown(self):
        with self.assertRaises(ValueError):
            score(self.cases, [{"id": "unknown", "answer": "96"}])

    def test_wrong(self):
        self.assertEqual(score(self.cases, [{"id": self.cases[0]["id"], "answer": "97"}])["correct"], 0)


if __name__ == "__main__":
    unittest.main()
