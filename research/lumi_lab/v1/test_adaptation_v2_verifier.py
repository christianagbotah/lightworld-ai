"""Verifier unit fixtures; these are not executed training evidence."""
import unittest

from verify_adaptation_v2 import correct_ids, finite_nonnegative


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.cases = [{"id": "a", "expected": "A"}, {"id": "b", "expected": "B"}]
        self.pred = [{"id": "a", "answer": " a ", "seconds": 0.5},
                     {"id": "b", "answer": "B", "seconds": 0.4}]

    def test_exact_normalization(self):
        self.assertEqual(correct_ids(self.cases, self.pred), {"a", "b"})

    def test_missing_refused(self):
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            correct_ids(self.cases, self.pred[:1])

    def test_duplicate_refused(self):
        with self.assertRaisesRegex(ValueError, "IDs mismatch"):
            correct_ids(self.cases, [self.pred[0], self.pred[0]])

    def test_wrong_answer_detected(self):
        self.pred[0]["answer"] = "unsupported claim"
        self.assertEqual(correct_ids(self.cases, self.pred), {"b"})

    def test_invalid_timing_refused(self):
        self.pred[0]["seconds"] = float("nan")
        with self.assertRaisesRegex(ValueError, "invalid timing"):
            correct_ids(self.cases, self.pred)

    def test_numeric_validation(self):
        for value in (True, -1, float("inf"), float("nan"), "1"):
            self.assertFalse(finite_nonnegative(value))
        self.assertTrue(finite_nonnegative(0.0))


if __name__ == "__main__":
    unittest.main()
