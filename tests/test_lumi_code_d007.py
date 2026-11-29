"""DIRECTIVE 007 Task 3: Lumi Code workspace regressions.

Covers:
  * multi-file project CRUD with strict tenant isolation (404 for foreign
    tenants, never a leak);
  * bounded revision history with real diff previews between revisions;
  * language detection (extension + content heuristics);
  * static checks: real Python AST validation, bracket-balance scanner;
  * deterministic test scaffolding (Python AST; JS heuristic);
  * the honesty contract: model generation/explanation, sandboxed
    execution and GitHub import refuse with concrete reasons;
  * git-style patch export;
  * input validation (project names, file paths, sizes, counts).
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from tests.conftest import register_and_login

PYTHON_SAMPLE = '''\
def aggregate_regions(rows):
    total = 0
    for row in rows:
        total += row.get("output", 0)
    return total


class RegionReport:
    def __init__(self, region):
        self.region = region
'''


async def _create_project(
    client: AsyncClient, headers: dict, name: str = "cocoa-yields"
) -> dict:
    response = await client.post(
        "/api/v1/code/projects",
        json={"name": name, "description": "Agri analytics"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


class TestProjectLifecycle:
    async def test_create_list_and_detail(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-1@example.com")
        project = await _create_project(client, headers)
        assert project["name"] == "cocoa-yields"

        listed = await client.get("/api/v1/code/projects", headers=headers)
        assert listed.status_code == 200
        assert [p["project_id"] for p in listed.json()] == [project["project_id"]]

        detail = await client.get(
            f"/api/v1/code/projects/{project['project_id']}", headers=headers
        )
        assert detail.status_code == 200
        assert detail.json()["file_count"] == 0

    async def test_duplicate_name_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-2@example.com")
        await _create_project(client, headers)
        again = await client.post(
            "/api/v1/code/projects", json={"name": "cocoa-yields"}, headers=headers
        )
        assert again.status_code == 400
        assert "already exists" in again.json()["detail"]

    async def test_invalid_name_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-3@example.com")
        response = await client.post(
            "/api/v1/code/projects", json={"name": "../evil"}, headers=headers
        )
        assert response.status_code == 400

    async def test_tenant_isolation(self, client: AsyncClient) -> None:
        owner = await register_and_login(client, "code-owner@example.com")
        project = await _create_project(client, owner)
        intruder = await register_and_login(client, "code-intruder@example.com")
        detail = await client.get(
            f"/api/v1/code/projects/{project['project_id']}", headers=intruder
        )
        listed = await client.get("/api/v1/code/projects", headers=intruder)
        write = await client.put(
            f"/api/v1/code/projects/{project['project_id']}/files?path=main.py",
            json={"content": "x = 1"},
            headers=intruder,
        )
        assert detail.status_code == 404
        assert listed.status_code == 200
        assert listed.json() == []
        assert write.status_code == 404


class TestFilesAndRevisions:
    async def test_write_read_and_language_detection(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-4@example.com")
        project = await _create_project(client, headers, "multi-file")
        pid = project["project_id"]
        write = await client.put(
            f"/api/v1/code/projects/{pid}/files?path=src/aggregate.py",
            json={"content": PYTHON_SAMPLE},
            headers=headers,
        )
        assert write.status_code == 200, write.text
        body = write.json()
        assert body["language"] == "python"
        assert body["language_evidence"] == "extension"
        assert body["revision"] == 1

        read = await client.get(
            f"/api/v1/code/projects/{pid}/files/content?path=src/aggregate.py",
            headers=headers,
        )
        assert read.status_code == 200
        assert read.json()["content"] == PYTHON_SAMPLE

    async def test_revision_history_and_diffs(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-5@example.com")
        pid = (await _create_project(client, headers, "history"))["project_id"]
        path = "main.py"
        first = await client.put(
            f"/api/v1/code/projects/{pid}/files?path={path}",
            json={"content": "total = 1\n"},
            headers=headers,
        )
        assert first.status_code == 200
        second = await client.put(
            f"/api/v1/code/projects/{pid}/files?path={path}",
            json={"content": "total = 1\ntotal += 2\n"},
            headers=headers,
        )
        assert second.json()["revision"] == 2

        history = await client.get(
            f"/api/v1/code/projects/{pid}/files/history?path={path}",
            headers=headers,
        )
        revisions = [entry["revision"] for entry in history.json()["revisions"]]
        assert revisions == [2, 1]

        diff = await client.post(
            f"/api/v1/code/projects/{pid}/files/diff?path={path}",
            json={"base_revision": 1},
            headers=headers,
        )
        assert diff.status_code == 200, diff.text
        body = diff.json()
        assert body["changed"] is True
        assert body["additions"] == 1
        assert "@@" in body["patch"]

    async def test_invalid_path_and_oversize_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-6@example.com")
        pid = (await _create_project(client, headers, "guards"))["project_id"]
        traversal = await client.put(
            f"/api/v1/code/projects/{pid}/files?path=../../etc/passwd",
            json={"content": "x"},
            headers=headers,
        )
        assert traversal.status_code == 400
        oversize = await client.put(
            f"/api/v1/code/projects/{pid}/files?path=big.py",
            # 550k chars: passes the pydantic request cap (600k) but exceeds
            # the service-level 512 KiB file limit -> 400 with a reason.
            json={"content": "x" * 550_000},
            headers=headers,
        )
        assert oversize.status_code == 400

    async def test_delete_file(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-7@example.com")
        pid = (await _create_project(client, headers, "deletions"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=tmp.py",
            json={"content": "x = 1"},
            headers=headers,
        )
        removed = await client.delete(
            f"/api/v1/code/projects/{pid}/files?path=tmp.py", headers=headers
        )
        assert removed.status_code == 200
        missing = await client.get(
            f"/api/v1/code/projects/{pid}/files/content?path=tmp.py",
            headers=headers,
        )
        assert missing.status_code == 404


class TestDeterministicAnalysis:
    async def test_static_checks_pass_and_fail(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-8@example.com")
        pid = (await _create_project(client, headers, "checks"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=good.py",
            json={"content": PYTHON_SAMPLE},
            headers=headers,
        )
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=bad.py",
            json={"content": "def broken(:\n    pass"},
            headers=headers,
        )
        good = await client.post(
            f"/api/v1/code/projects/{pid}/static-checks",
            json={"path": "good.py"},
            headers=headers,
        )
        assert good.status_code == 200
        assert good.json()["passed"] is True
        bad = await client.post(
            f"/api/v1/code/projects/{pid}/static-checks",
            json={"path": "bad.py"},
            headers=headers,
        )
        assert bad.json()["passed"] is False
        assert bad.json()["checks"][0]["line"] == 1

    async def test_bracket_balance_check(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-9@example.com")
        pid = (await _create_project(client, headers, "brackets"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=app.js",
            json={"content": "function run() { return [1, 2; }\n"},
            headers=headers,
        )
        result = await client.post(
            f"/api/v1/code/projects/{pid}/static-checks",
            json={"path": "app.js"},
            headers=headers,
        )
        assert result.json()["passed"] is False

    async def test_python_test_scaffold(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-10@example.com")
        pid = (await _create_project(client, headers, "scaffold"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=report.py",
            json={"content": PYTHON_SAMPLE},
            headers=headers,
        )
        result = await client.post(
            f"/api/v1/code/projects/{pid}/tests/scaffold",
            json={"path": "report.py", "module_name": "report"},
            headers=headers,
        )
        body = result.json()
        assert body["generated"] is True
        assert body["method"] == "python-ast-scaffold-v1"
        assert "aggregate_regions" in body["functions"]
        assert "def test_aggregate_regions_scaffold" in body["scaffold"]
        assert "TODO" in body["scaffold"]

    async def test_scaffold_invalid_python_is_honest(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-11@example.com")
        pid = (await _create_project(client, headers, "scaffold2"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=broken.py",
            json={"content": "def oops(:\n  pass"},
            headers=headers,
        )
        result = await client.post(
            f"/api/v1/code/projects/{pid}/tests/scaffold",
            json={"path": "broken.py"},
            headers=headers,
        )
        assert result.json()["generated"] is False
        assert "not valid Python syntax" in result.json()["reason"]

    async def test_patch_export(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-12@example.com")
        pid = (await _create_project(client, headers, "export"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=run.py",
            json={"content": "print('hi')\n"},
            headers=headers,
        )
        patch = await client.get(
            f"/api/v1/code/projects/{pid}/patch", headers=headers
        )
        body = patch.json()
        assert body["method"] == "git-style-patch-export-v1"
        assert "diff --git a/run.py b/run.py" in body["patch"]
        assert body["files"] == 1

    async def test_detect_language_endpoint(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-13@example.com")
        response = await client.post(
            "/api/v1/code/detect-language?path=snippet.go",
            json={"content": "package main\n\nfunc main() {}\n"},
            headers=headers,
        )
        body = response.json()
        assert body["language"] == "go"
        assert body["evidence"] == "extension"


class TestHonestInterfaces:
    async def test_generation_and_explanation_refuse(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-14@example.com")
        pid = (await _create_project(client, headers, "gates"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=util.py",
            json={"content": "x = 1\n"},
            headers=headers,
        )
        explain = await client.post(
            f"/api/v1/code/projects/{pid}/explain",
            json={"path": "util.py"},
            headers=headers,
        )
        assert explain.status_code == 409
        assert "not available" in explain.json()["detail"]
        generate = await client.post(
            f"/api/v1/code/projects/{pid}/generate", headers=headers
        )
        assert generate.status_code == 409
        assert "not available" in generate.json()["detail"]

    async def test_execution_refuses_without_sandbox(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-15@example.com")
        pid = (await _create_project(client, headers, "sandbox"))["project_id"]
        await client.put(
            f"/api/v1/code/projects/{pid}/files?path=run.py",
            json={"content": "print('hello')\n"},
            headers=headers,
        )
        result = await client.post(
            f"/api/v1/code/projects/{pid}/execute",
            json={"path": "run.py"},
            headers=headers,
        )
        assert result.status_code == 409
        assert "no sandbox runtime is configured" in result.json()["detail"]

    async def test_github_import_refuses_when_disabled(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "code-16@example.com")
        pid = (await _create_project(client, headers, "github"))["project_id"]
        result = await client.post(
            f"/api/v1/code/projects/{pid}/github/import",
            json={"repo": "octocat/Hello-World"},
            headers=headers,
        )
        assert result.status_code == 409
        assert "disabled" in result.json()["detail"]


class TestSandboxSettingsContract:
    def test_sandbox_url_without_verification_is_rejected(self) -> None:
        from lightworld_ai.config import Settings

        with pytest.raises(ValueError) as excinfo:
            Settings(
                environment="dev",
                jwt_secret="sandbox-test-secret-0123456789abcdef-012345",
                code_sandbox_url="http://sandbox.internal",
                code_sandbox_verified=False,
            ).validate_runtime()
        assert "not been verified" in str(excinfo.value)

    def test_verified_sandbox_builds_http_executor(self) -> None:
        from lightworld_ai.lumi_code.execution import (
            HttpSandboxExecutor,
            UnavailableExecutor,
            build_code_executor,
        )

        assert isinstance(
            build_code_executor(sandbox_url=None, sandbox_verified=False),
            UnavailableExecutor,
        )
        assert isinstance(
            build_code_executor(
                sandbox_url="http://sandbox.internal", sandbox_verified=True
            ),
            HttpSandboxExecutor,
        )

    async def test_execution_request_validation(self) -> None:
        from lightworld_ai.lumi_code.execution import SandboxedExecutionRequest

        ok, _ = SandboxedExecutionRequest(
            language="python", source="x = 1", timeout_seconds=10
        ).validated()
        assert ok
        bad, reason = SandboxedExecutionRequest(
            language="malbolge", source="x", timeout_seconds=10
        ).validated()
        assert not bad
        assert "not supported" in reason
        bad_timeout, reason2 = SandboxedExecutionRequest(
            language="python", source="x", timeout_seconds=999
        ).validated()
        assert not bad_timeout
        assert "timeout_seconds" in reason2
