"""Regression coverage for document destruction and ambiguous scanner verdicts."""
from httpx import AsyncClient
from tests.conftest import register_and_login

from lightworld_ai.documents.validation import ScanVerdict


async def test_deleting_document_preserves_other_and_shared_blobs(client: AsyncClient) -> None:
    headers = await register_and_login(client, "document-preservation@example.com")
    ids = []
    for filename, payload in (
        ("a.txt", b"shared bytes"),
        ("b.txt", b"shared bytes"),
        ("c.txt", b"different bytes"),
    ):
        result = await client.post(
            "/api/v1/documents", headers=headers,
            files={"file": (filename, payload, "text/plain")},
        )
        assert result.status_code == 201
        ids.append(result.json()["document_id"])
    a, b, c = ids
    base = "/api/v1/documents"
    assert (await client.delete(f"{base}/{a}", headers=headers)).status_code == 200
    assert (await client.get(f"{base}/{b}/blob", headers=headers)).content == b"shared bytes"
    assert (await client.get(f"{base}/{c}/blob", headers=headers)).content == b"different bytes"
    assert (await client.delete(f"{base}/{b}", headers=headers)).status_code == 200
    assert (await client.get(f"{base}/{c}/blob", headers=headers)).content == b"different bytes"


class NoVerdictScanner:
    name = "ambiguous"

    def scan(self, payload: bytes) -> ScanVerdict:
        return ScanVerdict(False, None, self.name, "scanner returned no verdict")


async def test_missing_scan_verdict_quarantines(client: AsyncClient, app) -> None:
    headers = await register_and_login(client, "document-no-verdict@example.com")
    app.state.malware_scanner = NoVerdictScanner()
    result = await client.post(
        "/api/v1/documents", headers=headers,
        files={"file": ("check.txt", b"sample", "text/plain")},
    )
    assert result.status_code == 201
    body = result.json()
    assert body["status"] == "quarantined"
    assert body["extracted_chars"] == 0
    assert (await client.get(
        f"/api/v1/documents/{body['document_id']}/blob", headers=headers
    )).status_code == 403


async def test_staging_never_accepts_unscanned_upload(client: AsyncClient, app) -> None:
    headers = await register_and_login(client, "document-staging-scan@example.com")
    app.state.settings.environment = "staging"
    try:
        result = await client.post(
            "/api/v1/documents", headers=headers,
            files={"file": ("check.txt", b"sample", "text/plain")},
        )
        assert result.status_code == 201
        assert result.json()["status"] == "quarantined"
    finally:
        app.state.settings.environment = "dev"
