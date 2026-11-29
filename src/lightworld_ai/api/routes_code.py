"""Lumi Code workspace endpoints (DIRECTIVE 007 Task 3).

Tenant-scoped, authenticated. Every response separates REAL deterministic
capabilities (labelled methods) from PROVIDER-GATED interfaces (honest
refusals with concrete reasons). No endpoint ever simulates a model, an
execution or a GitHub capability it does not have.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.lumi_code import diffs as diffs_module
from lightworld_ai.lumi_code import execution as execution_module
from lightworld_ai.lumi_code import github as github_module
from lightworld_ai.lumi_code import scaffolds as scaffolds_module
from lightworld_ai.lumi_code import service as code_service
from lightworld_ai.lumi_code import static_checks as checks_module
from lightworld_ai.lumi_code.languages import detect_language
from lightworld_ai.models import CodeFileModel, CodeProjectModel

router = APIRouter(prefix="/code", tags=["lumi-code"])


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)


class ProjectPublic(BaseModel):
    project_id: str
    name: str
    description: str
    primary_language: str
    file_count: int
    created_at: str
    updated_at: str


class FileWrite(BaseModel):
    content: str = Field(max_length=600_000)
    language: str = Field(default="", max_length=32)


class FilePublic(BaseModel):
    path: str
    language: str
    language_evidence: str
    revision: int
    size_bytes: int
    updated_at: str


class DiffRequest(BaseModel):
    base_revision: int | None = None


class ExplainRequest(BaseModel):
    path: str = Field(min_length=1, max_length=255)


class StaticCheckRequest(BaseModel):
    path: str = Field(min_length=1, max_length=255)


class ScaffoldRequest(BaseModel):
    path: str = Field(min_length=1, max_length=255)
    module_name: str = Field(default="module", max_length=128)


class ExecuteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=255)
    timeout_seconds: float = Field(default=10.0, gt=0, le=30)


class GitHubImportRequest(BaseModel):
    repo: str = Field(min_length=1, max_length=200)


def _public_project(
    project: CodeProjectModel, files: list[CodeFileModel]
) -> ProjectPublic:
    return ProjectPublic(
        project_id=project.id,
        name=project.name,
        description=project.description,
        primary_language=project.primary_language or "",
        file_count=len(files),
        created_at=project.created_at.isoformat() if project.created_at else "",
        updated_at=project.updated_at.isoformat() if project.updated_at else "",
    )


def _public_file(row: CodeFileModel) -> FilePublic:
    detection = detect_language(row.path, row.content or "")
    return FilePublic(
        path=row.path,
        language=row.language,
        language_evidence=detection.evidence,
        revision=row.revision,
        size_bytes=row.size_bytes,
        updated_at=row.updated_at.isoformat() if row.updated_at else "",
    )


async def _load_project(
    session: AsyncSession, tenant_id: str, project_id: str
) -> CodeProjectModel:
    try:
        return await code_service.tenant_project(session, tenant_id, project_id)
    except code_service.CodeProjectNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except code_service.CodeProjectError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


async def _load_file(
    session: AsyncSession, project: CodeProjectModel, path: str
) -> CodeFileModel:
    try:
        return await code_service.tenant_file(session, project, path)
    except code_service.CodeFileNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except code_service.CodeProjectError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/projects", response_model=ProjectPublic,
             status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ProjectPublic:
    try:
        project = await code_service.create_project(
            session,
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            actor_email=user.email,
            name=body.name,
            description=body.description,
        )
    except code_service.CodeProjectError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return _public_project(project, [])


@router.get("/projects", response_model=list[ProjectPublic])
async def list_projects(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[ProjectPublic]:
    projects = await code_service.tenant_projects(session, user.tenant_id)
    result: list[ProjectPublic] = []
    for project in projects:
        files = await code_service.project_files(session, project)
        result.append(_public_project(project, files))
    return result


@router.get("/projects/{project_id}", response_model=ProjectPublic)
async def project_detail(
    project_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ProjectPublic:
    project = await _load_project(session, user.tenant_id, project_id)
    files = await code_service.project_files(session, project)
    return _public_project(project, files)


@router.get("/projects/{project_id}/files", response_model=list[FilePublic])
async def list_files(
    project_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[FilePublic]:
    project = await _load_project(session, user.tenant_id, project_id)
    files = await code_service.project_files(session, project)
    return [_public_file(row) for row in files]


@router.get("/projects/{project_id}/files/content")
async def read_file(
    project_id: str,
    path: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, path)
    return {
        "path": row.path,
        "language": row.language,
        "revision": row.revision,
        "content": row.content,
    }


@router.put("/projects/{project_id}/files")
async def write_file(
    project_id: str,
    path: str,
    body: FileWrite,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> FilePublic:
    project = await _load_project(session, user.tenant_id, project_id)
    try:
        row = await code_service.write_file(
            session,
            project=project,
            path=path,
            content=body.content,
            actor_email=user.email,
            declared_language=body.language,
        )
    except code_service.CodeProjectError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return _public_file(row)


@router.delete("/projects/{project_id}/files")
async def delete_file(
    project_id: str,
    path: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, path)
    await session.delete(row)
    await session.commit()
    return {"status": "deleted", "path": row.path}


@router.get("/projects/{project_id}/files/history")
async def file_history(
    project_id: str,
    path: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    project = await _load_project(session, user.tenant_id, project_id)
    history = await code_service.file_history(session, project, path)
    return {"path": path, "revisions": [{"revision": r, "created_at": t} for r, t in history]}


@router.post("/projects/{project_id}/files/diff")
async def file_diff(
    project_id: str,
    path: str,
    body: DiffRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Diff preview between a stored revision (or empty) and the current
    content - deterministic difflib output."""
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, path)
    if body.base_revision is None:
        base_content = ""
        from_label = "(empty)"
    else:
        try:
            base_content = await code_service.revision_content(
                session, project, path, body.base_revision
            )
        except code_service.CodeFileNotFound as exc:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        from_label = f"revision {body.base_revision}"
    result = diffs_module.unified_diff(
        base_content, row.content, fromfile=from_label, tofile=f"revision {row.revision}"
    )
    return {"path": row.path, "current_revision": row.revision, **result}


@router.post("/projects/{project_id}/static-checks")
async def run_static_checks(
    project_id: str,
    body: StaticCheckRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic static validation (parse-level, never executes)."""
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, body.path)
    return {
        "path": row.path,
        **checks_module.run_static_checks(row.language, row.content or ""),
    }


@router.post("/projects/{project_id}/tests/scaffold")
async def test_scaffold(
    project_id: str,
    body: ScaffoldRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic test scaffolding (Python AST / JS heuristic)."""
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, body.path)
    return {
        "path": row.path,
        **scaffolds_module.generate_test_scaffold(
            row.language, row.content or "", body.module_name
        ),
    }


@router.post("/projects/{project_id}/explain")
async def explain_code(
    project_id: str,
    body: ExplainRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Model-gated code explanation interface: refuses honestly.

    No code-capable model provider is wired on this deployment, so no
    explanation is generated - the deterministic static checks are offered
    instead.
    """
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, body.path)
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail=(
            "model code explanation is not available: no code-capable model "
            "provider is configured. The file was loaded "
            f"({row.path}, language {row.language}); deterministic static "
            "checks and test scaffolding are available instead."
        ),
    )


@router.post("/projects/{project_id}/generate")
async def generate_code(
    project_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Model-gated code generation interface: refuses honestly."""
    await _load_project(session, user.tenant_id, project_id)
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        detail=(
            "model code generation is not available: no code-capable model "
            "provider is configured. Project persistence, diff previews, "
            "static checks and scaffolding remain available."
        ),
    )


@router.post("/projects/{project_id}/execute")
async def execute_file(
    request: Request,
    project_id: str,
    body: ExecuteRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Sandboxed execution interface - external sandbox only.

    The platform NEVER runs tenant code in its own process. Without an
    operator-configured, operator-verified sandbox the request refuses
    with a concrete reason.
    """
    project = await _load_project(session, user.tenant_id, project_id)
    row = await _load_file(session, project, body.path)
    settings = request.app.state.settings
    executor = execution_module.build_code_executor(
        sandbox_url=getattr(settings, "code_sandbox_url", None),
        sandbox_verified=bool(getattr(settings, "code_sandbox_verified", False)),
        sandbox_api_key=str(getattr(settings, "code_sandbox_api_key", "") or ""),
    )
    execution_request = execution_module.SandboxedExecutionRequest(
        language=row.language,
        source=row.content or "",
        timeout_seconds=body.timeout_seconds,
    )
    try:
        result = await executor.execute(execution_request)
    except execution_module.ExecutionUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.reason) from exc
    return {"path": row.path, "language": row.language, **result}


@router.post("/projects/{project_id}/github/import")
async def github_import(
    request: Request,
    project_id: str,
    body: GitHubImportRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Read-only public GitHub metadata import (disabled by default)."""
    await _load_project(session, user.tenant_id, project_id)
    settings = request.app.state.settings
    if not bool(getattr(settings, "github_integration_enabled", False)):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "GitHub integration is disabled on this deployment. When an "
                "operator enables it, the interface performs credential-free "
                "READ-ONLY public metadata imports only."
            ),
        )
    try:
        metadata = await github_module.fetch_public_repo_metadata(body.repo)
    except github_module.GitHubIntegrationUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.reason) from exc
    return metadata


@router.get("/projects/{project_id}/patch")
async def export_patch(
    project_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic git-style patch export of the whole project."""
    project = await _load_project(session, user.tenant_id, project_id)
    files = await code_service.project_files(session, project)
    return github_module.export_project_patch(
        [(row.path, row.content or "") for row in files]
    )


@router.post("/detect-language")
async def detect_language_endpoint(
    body: FileWrite,
    path: str = "snippet.txt",
) -> dict[str, object]:
    """Standalone language detection on arbitrary text (bounded)."""
    content = body.content[:100_000]
    detection = detect_language(path, content)
    return {
        "path": path,
        "language": detection.language,
        "evidence": detection.evidence,
        "method": "extension+heuristic-detection-v1",
    }
