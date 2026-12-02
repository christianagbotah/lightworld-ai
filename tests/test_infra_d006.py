"""DIRECTIVE 006 Task 6: production infrastructure regressions.

Covers:
  * /ready per-subsystem checks (database, documents storage, malware
    scanner posture, email delivery posture) and degraded semantics;
  * the global per-IP rate limiter middleware (429 with Retry-After,
    health/ready exempt);
  * staging configuration template completeness (every documented variable
    exists in Settings);
  * deployment/backup/restore/rollback/monitor scripts exist, are
    executable and reference the readiness gate;
  * Docker packaging files present with non-root + HEALTHCHECK contracts.
"""
from __future__ import annotations

from pathlib import Path

from httpx import AsyncClient
from tests.conftest import register_and_login

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestReadiness:
    async def test_ready_reports_subsystems(self, client: AsyncClient) -> None:
        response = await client.get("/api/v1/ready")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ready"
        checks = body["checks"]
        assert checks["database"] == "ok"
        assert checks["documents_storage"] == "ok"
        # Honest postures: the default scanner and mailer are named, not
        # claimed as healthy engines.
        assert checks["malware_scanner"] == "none"
        assert checks["email_delivery"] == "console"

    async def test_ready_is_exempt_from_global_limiter(
        self, client: AsyncClient, app
    ) -> None:
        # Hammer /ready beyond the global budget: never throttled.
        app.state.global_rate_limiter.limit = 3
        statuses = []
        for _ in range(6):
            response = await client.get("/api/v1/ready")
            statuses.append(response.status_code)
        assert statuses == [200] * 6


class TestGlobalRateLimiter:
    async def test_global_limit_returns_429_with_retry_after(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "ratelimit-1@example.com")
        app.state.global_rate_limiter.limit = 3
        # The register/login fixture requests consumed IP budget; reset the
        # window so the test measures exactly the limiter contract.
        await app.state.global_rate_limiter.reset()
        codes: list[int] = []
        for _ in range(6):
            response = await client.get("/api/v1/billing/plans", headers=headers)
            codes.append(response.status_code)
        # The first three requests pass; the rest are throttled globally.
        assert codes[:3] == [200, 200, 200]
        assert set(codes[3:]) == {429}
        throttled = await client.get("/api/v1/billing/plans", headers=headers)
        assert throttled.status_code == 429
        assert "Retry-After" in throttled.headers
        assert "global rate limit" in throttled.json()["detail"]

    async def test_settings_defaults_are_present(self) -> None:
        from lightworld_ai.config import Settings

        settings = Settings(environment="dev")
        assert settings.global_rate_limit_per_minute == 600
        assert "/api/v1/health" in settings.global_rate_limit_exempt_paths


class TestInfrastructureArtifacts:
    def test_docker_packaging_exists_with_safety_contracts(self) -> None:
        backend = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        frontend = (REPO_ROOT / "Dockerfile.frontend").read_text(encoding="utf-8")
        compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        ignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")

        assert "USER lightworld" in backend
        assert "HEALTHCHECK" in backend and "HEALTHCHECK" in frontend
        assert "USER nextjs" in frontend
        assert "pg_isready" in compose  # postgres health-gated
        assert ".git" in ignore and "worklog/" in ignore

    def test_operational_scripts_exist_and_are_executable(self) -> None:
        for name in (
            "deploy_staging.sh",
            "backup.sh",
            "restore.sh",
            "rollback.sh",
            "monitor.sh",
        ):
            path = REPO_ROOT / "scripts" / name
            assert path.is_file(), name
            import os

            assert os.access(path, os.X_OK), f"{name} not executable"
        deploy = (REPO_ROOT / "scripts" / "deploy_staging.sh").read_text(encoding="utf-8")
        assert "/api/v1/ready" in deploy
        backup = (REPO_ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
        restore = (REPO_ROOT / "scripts" / "restore.sh").read_text(encoding="utf-8")
        assert 'recovery_ops.py" backup "$@"' in backup
        assert 'recovery_ops.py" restore "$@"' in restore
        # Archive validation moved into the shared Python implementation.
        # Behavioral checksum, unsafe-path, project and image refusal tests
        # live in test_operator_recovery; the hosted rehearsal executes both
        # actual wrappers against separate disposable databases.
        assert (REPO_ROOT / "scripts" / "recovery_manifest.py").is_file()
        assert (REPO_ROOT / "scripts" / "recovery_ops.py").is_file()
        assert (REPO_ROOT / ".github/workflows/operator-recovery-rehearsal.yml").is_file()

    def test_staging_template_covers_the_settings_surface(self) -> None:
        from lightworld_ai.config import Settings

        template = (REPO_ROOT / "deploy" / ".env.staging.example").read_text(
            encoding="utf-8"
        )
        # Every security-relevant variable is documented in the template.
        for variable in (
            "LIGHTWORLD_JWT_SECRET",
            "LIGHTWORLD_ENVIRONMENT",
            "LIGHTWORLD_MALWARE_SCANNER",
            "LIGHTWORLD_EMAIL_DELIVERY_VERIFIED",
            "LIGHTWORLD_WEIGHTS_INDEPENDENTLY_VERIFIED",
            "LIGHTWORLD_TRAINING_EXECUTION_AUTHORIZED",
            "LIGHTWORLD_HUBTEL_SANDBOX_ENABLED",
        ):
            assert variable in template, variable
        # And every one of them exists on Settings (template stays in sync).
        for field_name in (
            "jwt_secret",
            "environment",
            "malware_scanner",
            "email_delivery_verified",
            "weights_independently_verified",
            "training_execution_authorized",
            "hubtel_sandbox_enabled",
        ):
            assert field_name in Settings.model_fields, field_name

    def test_runbook_states_production_is_blocked(self) -> None:
        runbook = (REPO_ROOT / "docs" / "PRODUCTION_READINESS.md").read_text(
            encoding="utf-8"
        )
        assert "STAGING PREPARATION ONLY" in runbook
        assert "release gates" in runbook.lower()
        assert "A backup that has never been restored" in runbook

    def test_secrets_and_backups_are_git_ignored(self) -> None:
        ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        assert "deploy/backups/" in ignored

    def test_compose_file_declares_health_gated_services(self) -> None:
        """Structural check of the compose file (no PyYAML dependency:
        PyYAML is not part of the pinned environment and docker may be
        absent in CI - the deployment gate itself runs docker compose)."""
        compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for service in ("postgres:", "api:", "web:"):
            assert service in compose, service
        # PostgreSQL is health-gated and the API depends on that health.
        assert "pg_isready" in compose
        assert "condition: service_healthy" in compose
        assert "depends_on" in compose
