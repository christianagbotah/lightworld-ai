"""Genuine local model-serving runtime (DIRECTIVE 008 Task 1).

An ISOLATED, standalone serving runtime that the verified
:class:`~lightworld_ai.gateway.local.LocalOpenWeightGateway` can point at.
It provides the OpenAI-compatible HTTP surface (``/v1/models``,
``/v1/chat/completions`` streaming, ``/v1/tokenizer``) plus Lightworld's
``/v1/identity`` endpoint - the LIVE PROOF OF LOADED WEIGHTS that model-name
verification can never provide.
"""
