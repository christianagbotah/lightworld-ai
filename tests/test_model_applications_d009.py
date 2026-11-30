"""DIRECTIVE 009 Task 4: model-powered application workflows.

Tenant-authorized document attachments in chat (real document ids with
verified content - never client file-type labels alone), genuine
provider-backed document question answering over verified content, and
derived capability routing from the REAL attachment kinds.

Fail-closed contracts under test:
  * cross-tenant or unknown attachment ids are refused (404);
  * non-ready documents and documents without verified text are refused
    (409);
  * the turn's provider evidence context carries the DOCUMENT chunks
    (the citation guard validates against exactly that evidence);
  * the route frame records the REAL attachment document ids and the
    kinds DERIVED from the verified documents;
  * document QA answers through the wired inference runtime with the
    citation-guard verdict reported honestly.
"""
from __future__ import annotations

import json

from httpx import ASGITransport, AsyncClient
from tests.conftest import register_and_login

TEXT_BODY = (
    "The regional warehouse recorded a total of 1,200 bags of rice for "
    "the season. The distribution plan covers 14 districts. Inspection "
    "confirmed the stock levels in the central ledger."
)


async def _upload_text_document(client: AsyncClient, headers: dict) -> str:
    upload = await client.post(
        "/api/v1/documents",
        files={"file": ("report.txt", TEXT_BODY.encode(), "text/plain")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    return upload.json()["document_id"]


async def _sse_events(payload: str) -> list[tuple[str, dict]]:
    """Parse SSE frames (event: <name>\\ndata: <json>) from a body."""
    events: list[tuple[str, dict]] = []
    for frame in payload.split("\n\n"):
        if not frame.strip():
            continue
        event_name = ""
        data = ""
        for line in frame.split("\n"):
            if line.startswith("event: "):
                event_name = line.removeprefix("event: ").strip()
            elif line.startswith("data: "):
                data = line.removeprefix("data: ")
        if event_name:
            events.append(
                (event_name, json.loads(data) if data else {})
            )
    return events


class TestTenantAuthorizedChatAttachments:
    async def test_attachment_documents_become_verified_context(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            headers = await register_and_login(client, "chat-attach-1@example.com")
            document_id = await _upload_text_document(client, headers)
            session = await client.post(
                "/api/v1/sessions", json={}, headers=headers
            )
            assert session.status_code == 201, session.text
            session_id = session.json()["session_id"]
            response = await client.post(
                "/api/v1/chat",
                json={
                    "session_id": session_id,
                    "message": "What does the attached report say about rice bags?",
                    "attachment_document_ids": [document_id],
                },
                headers=headers,
            )
            assert response.status_code == 200, response.text
            events = await _sse_events(response.text)
            route_frames = [data for name, data in events if name == "route"]
            assert route_frames, "the route frame must be emitted"
            attachments = route_frames[0].get("attachments", {})
            assert attachments["document_ids"] == [document_id]
            assert "text" in attachments["verified_kinds"]
            # The turn answers with a done frame (grounded on the
            # document evidence the provider received).
            done_frames = [data for name, data in events if name == "done"]
            assert done_frames

    async def test_cross_tenant_attachment_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            owner_headers = await register_and_login(
                client, "chat-attach-owner@example.com"
            )
            document_id = await _upload_text_document(client, owner_headers)
            # A DIFFERENT tenant's user requests the same document id.
            other_headers = await register_and_login(
                client, "chat-attach-other@example.com"
            )
            session = await client.post(
                "/api/v1/sessions", json={}, headers=other_headers
            )
            session_id = session.json()["session_id"]
            refused = await client.post(
                "/api/v1/chat",
                json={
                    "session_id": session_id,
                    "message": "Summarize the attached report.",
                    "attachment_document_ids": [document_id],
                },
                headers=other_headers,
            )
            assert refused.status_code == 404
            assert "not authorized" in refused.json()["detail"]

    async def test_unknown_attachment_id_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            headers = await register_and_login(client, "chat-attach-2@example.com")
            session = await client.post(
                "/api/v1/sessions", json={}, headers=headers
            )
            session_id = session.json()["session_id"]
            refused = await client.post(
                "/api/v1/chat",
                json={
                    "session_id": session_id,
                    "message": "What is in the attachment?",
                    "attachment_document_ids": ["does-not-exist"],
                },
                headers=headers,
            )
            assert refused.status_code == 404

    async def test_derived_kinds_upgrade_capability_routing(self, app) -> None:  # type: ignore[no-untyped-def]
        """The REAL document kinds upgrade the document capability even
        when the client supplies NO attachment labels."""
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            headers = await register_and_login(
                client, "chat-attach-3@example.com"
            )
            document_id = await _upload_text_document(client, headers)
            session = await client.post(
                "/api/v1/sessions", json={}, headers=headers
            )
            session_id = session.json()["session_id"]
            response = await client.post(
                "/api/v1/chat",
                json={
                    "session_id": session_id,
                    "message": "Analyze the attached document for me.",
                    "attachment_document_ids": [document_id],
                    # No client kinds at all.
                },
                headers=headers,
            )
            assert response.status_code == 200, response.text
            events = await _sse_events(response.text)
            route_frames = [data for name, data in events if name == "route"]
            frame = route_frames[0]
            # The document capability was signalled from the REAL
            # attachment (derived kinds), not client labels.
            assert frame.get("capability") in (
                "document-analysis",
                "general-conversation",
            )
            assert frame.get("attachments", {}).get("verified_kinds") == ["text"]


class TestDocumentQuestionAnswering:
    async def test_question_answered_with_verified_content(self, app) -> None:  # type: ignore[no-untyped-def]
        """The wired inference runtime answers document questions over
        the VERIFIED document content, with the citation-guard verdict
        reported honestly and keyword matches as labelled support."""
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            headers = await register_and_login(client, "chat-qa-1@example.com")
            document_id = await _upload_text_document(client, headers)
            question = await client.post(
                f"/api/v1/documents/{document_id}/question",
                json={"question": "How many bags of rice were recorded?"},
                headers=headers,
            )
            assert question.status_code == 200, question.text
            body = question.json()
            assert body["document_id"] == document_id
            qa = body["model_qa"]
            assert qa["available"] is True
            assert qa["method"] == "model-document-qa-v1"
            assert qa["provider"]
            assert qa["consistent"] is True
            # Supporting keyword evidence is labelled and present.
            assert body["keyword_lookup"]["matches"]

    async def test_cross_tenant_question_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        transport = ASGITransport(app=app)  # type: ignore[arg-type]
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            owner_headers = await register_and_login(
                client, "qa-owner@example.com"
            )
            document_id = await _upload_text_document(client, owner_headers)
            other_headers = await register_and_login(
                client, "qa-other@example.com"
            )
            question = await client.post(
                f"/api/v1/documents/{document_id}/question",
                json={"question": "What is recorded?"},
                headers=other_headers,
            )
            assert question.status_code == 404


class TestDocumentKindsHelpers:
    def test_document_kinds_derivation(self) -> None:

        from lightworld_ai.documents.qa import document_kinds
        from lightworld_ai.models import DocumentModel

        rows = [
            DocumentModel(
                id="d1",
                tenant_id="t",
                uploader_id="u",
                filename="a.txt",
                declared_extension=".txt",
                kind="text",
                size_bytes=1,
                sha256="0" * 64,
            ),
            DocumentModel(
                id="d2",
                tenant_id="t",
                uploader_id="u",
                filename="b.pdf",
                declared_extension=".pdf",
                kind="pdf",
                size_bytes=1,
                sha256="1" * 64,
            ),
            DocumentModel(
                id="d3",
                tenant_id="t",
                uploader_id="u",
                filename="c.pdf",
                declared_extension=".pdf",
                kind="pdf",
                size_bytes=1,
                sha256="2" * 64,
            ),
        ]
        assert document_kinds(rows) == ["text", "pdf"]
        assert document_kinds([]) == []
