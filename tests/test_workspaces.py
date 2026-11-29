"""DIRECTIVE 006 Task 3: workspace registry regressions.

The contract under test: eight modular Lumi workspaces with HONEST
availability. Unimplemented workspaces are returned as unavailable with
their concrete reason - never simulated as working services.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from tests.conftest import register_and_login

EXPECTED_IDS = {
    "chat",
    "documents",
    "research",
    "code",
    "vision",
    "studio",
    "voice",
    "agents",
}

UNAVAILABLE_IDS = {"vision", "studio", "voice", "agents"}


def _by_id(workspaces: list[dict]) -> dict[str, dict]:
    return {workspace["id"]: workspace for workspace in workspaces}


@pytest.fixture
async def workspaces(client: AsyncClient) -> list[dict]:
    headers = await register_and_login(client, "ws-1@example.com")
    response = await client.get("/api/v1/workspaces", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


class TestWorkspaceRegistry:
    def test_all_eight_workspaces_present(self, workspaces: list[dict]) -> None:
        ids = {workspace["id"] for workspace in workspaces}
        assert ids == EXPECTED_IDS

    def test_chat_is_available(self, workspaces: list[dict]) -> None:
        chat = next(workspace for workspace in workspaces if workspace["id"] == "chat")
        assert chat["availability"] == "available"
        combined = (chat["tagline"] + chat["availability_label"]).lower()
        assert "grounded" in combined or "implemented" in combined

    def test_documents_and_research_are_partially_honest(
        self, workspaces: list[dict]
    ) -> None:
        documents = next(ws for ws in workspaces if ws["id"] == "documents")
        research = next(ws for ws in workspaces if ws["id"] == "research")
        assert documents["availability"] == "partial"
        # The honest label states what IS available AND what is NOT.
        assert "not yet available" in documents["availability_label"].lower()
        assert research["availability"] == "partial"
        assert "not yet available" in research["availability_label"].lower()

    def test_code_is_partial_after_directive_007(self, workspaces: list[dict]) -> None:
        """DIRECTIVE 007 Task 3: Lumi Code becomes partial - real
        deterministic capabilities exist, provider-gated interfaces refuse
        honestly."""
        code = _by_id(workspaces)["code"]
        assert code["availability"] == "partial"
        label = code["availability_label"].lower()
        assert "revision" in label
        assert "diff" in label
        assert "never runs tenant code in its own process" in label
        assert "refuse honestly" in label

    def test_unimplemented_are_unavailable_with_reasons(
        self, workspaces: list[dict]
    ) -> None:
        by_id = _by_id(workspaces)
        for workspace_id in UNAVAILABLE_IDS:
            workspace = by_id[workspace_id]
            assert workspace["availability"] == "unavailable", workspace_id
            # Every unavailable workspace carries a CONCRETE reason.
            assert len(workspace["availability_label"]) > 40, workspace_id
            assert workspace["availability_label"].rstrip().endswith(".")

    def test_no_unavailable_workspace_claims_availability(
        self, workspaces: list[dict]
    ) -> None:
        for workspace in workspaces:
            if workspace["availability"] == "unavailable":
                label = workspace["availability_label"].lower()
                assert "available:" not in label
                assert "fully implemented" not in label

    async def test_workspaces_require_authentication(self, client: AsyncClient) -> None:
        response = await client.get("/api/v1/workspaces")
        assert response.status_code == 401
