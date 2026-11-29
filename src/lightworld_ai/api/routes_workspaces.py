"""Workspace registry endpoint (DIRECTIVE 006 Task 3).

GET /workspaces returns the eight Lumi workspaces with HONEST availability
labels computed from live capability state. Unimplemented workspaces are
returned as unavailable with the concrete reason - never simulated.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from lightworld_ai.api.deps import AuthContext, get_current_user
from lightworld_ai.workspaces import Availability, compute_workspaces

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("")
async def list_workspaces(
    _user: AuthContext = Depends(get_current_user),
) -> list[dict[str, str]]:
    """The Lumi workspace registry with honest availability labels."""
    descriptors = compute_workspaces(chat_implemented=True)
    return [
        {
            "id": descriptor.id,
            "name": descriptor.name,
            "tagline": descriptor.tagline,
            "availability": str(descriptor.availability),
            "availability_label": descriptor.availability_label,
        }
        for descriptor in descriptors
    ]


_ = Availability  # re-exported for typing consumers
