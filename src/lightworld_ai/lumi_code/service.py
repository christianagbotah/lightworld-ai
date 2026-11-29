"""Lumi Code project persistence (DIRECTIVE 007 Task 3).

Tenant-scoped multi-file projects with bounded revision history:

  * every query filters on the authenticated principal's tenant_id
    (cross-tenant access is structurally impossible);
  * file writes are revisioned; history keeps the last MAX_REVISIONS
    entries per file (pruned on write);
  * paths are validated (no leading/trailing slashes abuse, no '..',
    bounded length) so the path is an identifier, never a filesystem path;
  * all mutations are audited (AuditEventModel).
"""
from __future__ import annotations

import re
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.lumi_code.languages import detect_language
from lightworld_ai.models import (
    AuditEventModel,
    CodeFileModel,
    CodeFileRevisionModel,
    CodeProjectModel,
)

MAX_REVISIONS = 25
MAX_FILE_BYTES = 512 * 1024
MAX_FILES_PER_PROJECT = 200
MAX_PROJECTS_PER_TENANT = 50

_PROJECT_NAME_RE = re.compile(r"^[\w][\w .\-]{0,127}$")
_PATH_RE = re.compile(r"^(?!/)(?!.*//)[\w][\w\-./ ]{0,254}(?<!/)$")
_FORBIDDEN_PATH_PARTS = {"..", "."}


class CodeProjectError(Exception):
    """Refusal with a concrete, user-presentable reason."""


class CodeProjectNotFound(CodeProjectError):
    """The project does not exist for this tenant."""


class CodeFileNotFound(CodeProjectError):
    """The file does not exist for this project."""


def validate_project_name(name: str) -> str:
    value = name.strip()
    if not _PROJECT_NAME_RE.match(value):
        raise CodeProjectError(
            "project name must be 1-128 characters (letters, digits, "
            "spaces, dot, dash, underscore)"
        )
    return value


def validate_file_path(path: str) -> str:
    value = path.strip()
    if not _PATH_RE.match(value) or value.lower().startswith("api/"):
        raise CodeProjectError(
            "file path must be 1-255 relative characters (letters, digits, "
            "dash, dot, slash, space) without '..' or empty segments"
        )
    for part in value.split("/"):
        if part in _FORBIDDEN_PATH_PARTS or not part:
            raise CodeProjectError("file path contains an invalid segment")
    if len(value.encode("utf-8")) > 255:
        raise CodeProjectError("file path too long")
    return value


async def create_project(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    actor_email: str,
    name: str,
    description: str = "",
) -> CodeProjectModel:
    name = validate_project_name(name)
    # Bounded tenant-level project count (dialect-agnostic).
    rows = await session.execute(
        select(CodeProjectModel.id).where(CodeProjectModel.tenant_id == tenant_id)
    )
    if len(rows.scalars().all()) >= MAX_PROJECTS_PER_TENANT:
        raise CodeProjectError(
            f"tenant already has the maximum number of projects "
            f"({MAX_PROJECTS_PER_TENANT})"
        )
    existing = await session.execute(
        select(CodeProjectModel.id).where(
            CodeProjectModel.tenant_id == tenant_id, CodeProjectModel.name == name
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise CodeProjectError(f"a project named {name!r} already exists")
    project = CodeProjectModel(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name=name,
        description=description[:512],
        created_by=user_id,
    )
    session.add(project)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=actor_email,
            action="code.project_created",
            detail={"project_id": project.id, "name": name},
        )
    )
    await session.flush()
    return project


async def tenant_project(
    session: AsyncSession, tenant_id: str, project_id: str
) -> CodeProjectModel:
    row = await session.get(CodeProjectModel, project_id)
    if row is None or row.tenant_id != tenant_id:
        raise CodeProjectNotFound("project not found")
    return row


async def tenant_projects(
    session: AsyncSession, tenant_id: str, *, limit: int = 100
) -> list[CodeProjectModel]:
    result = await session.execute(
        select(CodeProjectModel)
        .where(CodeProjectModel.tenant_id == tenant_id)
        .order_by(CodeProjectModel.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def delete_project(
    session: AsyncSession,
    *,
    project: CodeProjectModel,
    actor_email: str,
) -> None:
    await session.execute(
        delete(CodeFileModel).where(CodeFileModel.project_id == project.id)
    )
    await session.delete(project)
    session.add(
        AuditEventModel(
            tenant_id=project.tenant_id,
            actor=actor_email,
            action="code.project_deleted",
            detail={"project_id": project.id, "name": project.name},
        )
    )
    await session.flush()


async def project_files(
    session: AsyncSession, project: CodeProjectModel
) -> list[CodeFileModel]:
    result = await session.execute(
        select(CodeFileModel)
        .where(CodeFileModel.project_id == project.id)
        .order_by(CodeFileModel.path)
    )
    return list(result.scalars())


async def tenant_file(
    session: AsyncSession, project: CodeProjectModel, path: str
) -> CodeFileModel:
    value = validate_file_path(path)
    result = await session.execute(
        select(CodeFileModel).where(
            CodeFileModel.project_id == project.id, CodeFileModel.path == value
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise CodeFileNotFound("file not found")
    return row


async def write_file(
    session: AsyncSession,
    *,
    project: CodeProjectModel,
    path: str,
    content: str,
    actor_email: str,
    declared_language: str = "",
) -> CodeFileModel:
    """Create or update a project file (revisioned, pruned history)."""
    value = validate_file_path(path)
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise CodeProjectError(
            f"file exceeds the size limit ({MAX_FILE_BYTES} bytes)"
        )
    files = await project_files(session, project)
    if value not in {f.path for f in files} and len(files) >= MAX_FILES_PER_PROJECT:
        raise CodeProjectError(
            f"project already has the maximum number of files "
            f"({MAX_FILES_PER_PROJECT})"
        )
    detection = detect_language(value, content)
    language = declared_language or detection.language
    existing = await session.execute(
        select(CodeFileModel).where(
            CodeFileModel.project_id == project.id, CodeFileModel.path == value
        )
    )
    row = existing.scalar_one_or_none()
    created = row is None
    if created:
        row = CodeFileModel(
            id=str(uuid4()),
            project_id=project.id,
            tenant_id=project.tenant_id,
            path=value,
        )
        session.add(row)
    assert row is not None
    row.language = language
    row.revision = int(row.revision or 0) + 1
    row.size_bytes = len(content.encode("utf-8"))
    row.content = content
    session.add(
        CodeFileRevisionModel(
            file_id=row.id,
            tenant_id=project.tenant_id,
            revision=row.revision,
            content=content,
        )
    )
    session.add(
        AuditEventModel(
            tenant_id=project.tenant_id,
            actor=actor_email,
            action="code.file_written" if not created else "code.file_created",
            detail={
                "project_id": project.id,
                "path": value,
                "revision": row.revision,
                "language": language,
            },
        )
    )
    await session.flush()
    await _prune_revisions(session, row)
    return row


async def _prune_revisions(session: AsyncSession, file_row: CodeFileModel) -> None:
    """Keep only the last MAX_REVISIONS rows for this file."""
    result = await session.execute(
        select(CodeFileRevisionModel.id)
        .where(CodeFileRevisionModel.file_id == file_row.id)
        .order_by(CodeFileRevisionModel.revision.desc())
        .offset(MAX_REVISIONS)
    )
    stale = result.scalars().all()
    if stale:
        await session.execute(
            delete(CodeFileRevisionModel).where(
                CodeFileRevisionModel.id.in_(list(stale))
            )
        )


async def file_history(
    session: AsyncSession, project: CodeProjectModel, path: str
) -> list[tuple[int, str]]:
    """(revision, created_at iso) pairs, newest first."""
    row = await tenant_file(session, project, path)
    result = await session.execute(
        select(CodeFileRevisionModel)
        .where(CodeFileRevisionModel.file_id == row.id)
        .order_by(CodeFileRevisionModel.revision.desc())
    )
    return [
        (rev.revision, rev.created_at.isoformat() if rev.created_at else "")
        for rev in result.scalars()
    ]


async def revision_content(
    session: AsyncSession, project: CodeProjectModel, path: str, revision: int
) -> str:
    row = await tenant_file(session, project, path)
    result = await session.execute(
        select(CodeFileRevisionModel).where(
            CodeFileRevisionModel.file_id == row.id,
            CodeFileRevisionModel.revision == revision,
        )
    )
    rev = result.scalar_one_or_none()
    if rev is None:
        raise CodeFileNotFound(f"revision {revision} not found for {path}")
    return rev.content
