"""Regression fixture for a wrong result missed by the frozen gate."""
import unittest
from verify_math_semantic_closure import audit


class SemanticClosureTests(unittest.TestCase):
    def test_same_operation_wrong_operands(self):
        cases = [{'id': 'example', 'expected': '204'}]
        rows = [{'id': 'example', 'assisted': {
            'execution': {'arithmetic_ok': True, 'final_answer': '-21'},
            'verdict': {'incorrect_but_arithmetically_verified': False},
        }}]
        result = audit(cases, rows)
        self.assertEqual(result['missed_by_frozen_counter_ids'], ['example'])
        self.assertFalse(result['supplementary_closure_passed'])
        self.assertFalse(result['qualification_granted'])

    def test_correct_answer(self):
        cases = [{'id': 'example', 'expected': '204'}]
        rows = [{'id': 'example', 'assisted': {
            'execution': {'arithmetic_ok': True, 'final_answer': '204'},
            'verdict': {'incorrect_but_arithmetically_verified': False},
        }}]
        self.assertTrue(audit(cases, rows)['supplementary_closure_passed'])
