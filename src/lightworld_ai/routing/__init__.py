"""Lumi intelligence routing (DIRECTIVE 008 Task 2).

Capability-specific routing in front of the chat stack: every incoming
request is classified into one of the seven platform capabilities and
routed to that capability's REAL handler. Unsupported capabilities
refuse honestly instead of being simulated.
"""
