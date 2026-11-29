"""Platform-authored answer framing text (single source of truth).

These are the ONLY sentences the platform itself may inject into answers:

  * the grounding prefix introducing extractive evidence;
  * the mandatory synthetic-data caution;
  * the abstention template used when no approved evidence exists.

The citation guard strips these fragments before checking evidence support,
and the deterministic provider composes answers using them. External
providers are instructed to reproduce the synthetic caution verbatim when
citing synthetic passages.

This module must stay import-free (stdlib only) to avoid import cycles.
"""

GROUNDING_PREFIX = "Based on approved sources:"

SYNTHETIC_CAUTION = (
    "Note: these passages are synthetic fixtures for development and are not "
    "verified Ghanaian data."
)

ABSTENTION_TEMPLATE = (
    "I do not have an approved source to answer that yet. "
    "No grounded answer was produced for this question."
)
