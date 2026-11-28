"""Fail-closed source permission contract; not a legal determination."""
from dataclasses import dataclass
from enum import Enum

class Use(str, Enum):
    RETRIEVAL = "retrieval"
    TRAINING = "training"
    REDISTRIBUTION = "redistribution"

@dataclass(frozen=True)
class SourceApproval:
    source_id: str
    license_reference: str
    reviewer: str
    approved_uses: frozenset[Use] = frozenset()

    def permits(self, purpose: Use) -> bool:
        return bool(
            self.source_id.strip()
            and self.license_reference.strip()
            and self.reviewer.strip()
            and isinstance(purpose, Use)
            and purpose in self.approved_uses
        )
