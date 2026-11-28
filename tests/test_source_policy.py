import unittest
from lightworld_ai.source_policy import SourceApproval, Use

class SourcePolicyTests(unittest.TestCase):
    def test_default_denies_every_use(self):
        source = SourceApproval("sample", "synthetic fixture", "reviewer")
        for purpose in Use:
            self.assertFalse(source.permits(purpose))

    def test_retrieval_does_not_grant_training_or_redistribution(self):
        source = SourceApproval("sample", "reviewed terms", "reviewer",
                                frozenset({Use.RETRIEVAL}))
        self.assertTrue(source.permits(Use.RETRIEVAL))
        self.assertFalse(source.permits(Use.TRAINING))
        self.assertFalse(source.permits(Use.REDISTRIBUTION))

    def test_missing_evidence_denies_use(self):
        for fields in [("", "terms", "reviewer"), ("id", " ", "reviewer"),
                       ("id", "terms", "")]:
            source = SourceApproval(*fields, frozenset({Use.TRAINING}))
            self.assertFalse(source.permits(Use.TRAINING))

    def test_untyped_purpose_denied(self):
        source = SourceApproval("id", "terms", "reviewer", frozenset({Use.TRAINING}))
        self.assertFalse(source.permits("training"))

if __name__ == "__main__":
    unittest.main()
