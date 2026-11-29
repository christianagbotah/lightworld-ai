"""Ghanaian language architecture (DIRECTIVE 006 Task 5).

Modular, extensible language registry with HONEST capability metadata for:

    English | Twi | Ewe | Ga | Fante | Dagbani | extensible further

Design rules:

  * The registry is DATA + INTERFACES, not claims. Every language carries
    per-capability status computed from what is actually wired; a Ghanaian
    language without verified corpora is ``corpus-pending``, never
    ``supported``.
  * NO native-language accuracy results are fabricated anywhere: language
    evaluation is contract-based and refuses to produce numbers without
    verified benchmark items (see ``evaluation``).
  * Speech recognition / synthesis are declared interfaces with an honest
    no-engine default (see ``speech``).
"""
