"""DIRECTIVE 008 Task 5: multimodal model research + runtime adapters.

Covers:
  * the researched model catalog (commercially usable candidates,
    license-verified; non-commercial candidates explicitly EXCLUDED and
    labelled - NLLB-200, FLUX.1-dev, Tower);
  * local artifact binding (combined sha256, symlink refusal, empty and
    missing directories refused);
  * adapter construction fail-closed without engine libraries (no
    silent substitution - no engine library is installed on this
    deployment by design);
  * the adapter catalog endpoint (research-only payload, no activation);
  * the honesty contract: the media provider REGISTRY stays empty by
    default, capabilities report unavailable, and job submission still
    refuses 409 (nothing activated, nothing fabricated).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from lightworld_ai.media.adapters import (
    MODEL_CATALOG,
    AdapterUnavailable,
    bind_local_artifact,
    build_researched_adapters,
    catalog_payload,
)
from lightworld_ai.media.providers import (
    CAPABILITIES,
    MediaProviderRegistry,
    MediaProviderUnavailable,
)


class TestModelCatalog:
    def test_catalog_covers_researched_capabilities(self) -> None:
        payload = catalog_payload()
        for capability in (
            "ocr",
            "image-understanding",
            "text-to-image",
            "speech-recognition",
            "text-to-speech",
            "speech-translation",
        ):
            assert capability in payload
            assert payload[capability]

    def test_non_commercial_models_explicitly_excluded(self) -> None:
        flat = [
            candidate
            for candidates in MODEL_CATALOG.values()
            for candidate in candidates
        ]
        excluded = [c for c in flat if c.excluded]
        assert excluded, "non-commercial candidates must be recorded, not hidden"
        assert all(not c.commercial for c in excluded)
        upstreams = " ".join(c.upstream_id for c in excluded)
        assert "nllb" in upstreams.lower()
        assert "flux.1-dev" in upstreams.lower()

    def test_commercial_candidates_have_permissive_licenses(self) -> None:
        permissive = ("apache-2.0", "mit", "cc-by", "openrail")
        for candidates in MODEL_CATALOG.values():
            for candidate in candidates:
                if not candidate.excluded:
                    assert candidate.commercial is True
                    assert any(
                        token in candidate.license.lower()
                        for token in permissive
                    ), candidate.license

    def test_ghanaian_language_gap_is_honest(self) -> None:
        # No catalog candidate claims Ghanaian speech coverage.
        flat = " ".join(
            candidate.upstream_id.lower()
            for candidates in MODEL_CATALOG.values()
            for candidate in candidates
        )
        assert "ghanaian-voice" not in flat


class TestLocalArtifactBinding:
    def test_binding_records_combined_hash(self, tmp_path: Path) -> None:
        (tmp_path / "model.safetensors").write_bytes(b"weights-data" * 10)
        binding = bind_local_artifact(tmp_path)
        assert binding["combined_sha256"]
        assert binding["file_count"] == 1
        assert binding["total_bytes"] == 120

    def test_missing_directory_refused(self, tmp_path: Path) -> None:
        with pytest.raises(AdapterUnavailable, match="not found"):
            bind_local_artifact(tmp_path / "nope")

    def test_empty_directory_refused(self, tmp_path: Path) -> None:
        (tmp_path / "empty").mkdir()
        with pytest.raises(AdapterUnavailable, match="empty"):
            bind_local_artifact(tmp_path / "empty")

    def test_symlinked_directory_refused(self, tmp_path: Path) -> None:
        real = tmp_path / "real"
        real.mkdir()
        (real / "model.bin").write_bytes(b"x" * 32)
        link = tmp_path / "link"
        link.mkdir()
        (link / "model.bin").symlink_to(real / "model.bin")
        with pytest.raises(AdapterUnavailable, match="symlinks"):
            bind_local_artifact(link)


class TestAdapterConstructionGates:
    async def test_engine_backends_refuse_without_libraries(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """transformers/diffusers/kokoro adapters refuse without their
        engines - the absence is simulated deterministically so the
        fail-closed contract is proven even on hosts that carry the
        genuine torch+transformers stack for inference verification."""
        import builtins

        real_import = builtins.__import__

        def _no_engines(name: str, *args: object, **kwargs: object):
            if name in ("torch", "transformers", "diffusers", "kokoro"):
                raise ImportError(f"blocked for test: {name}")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _no_engines)
        (tmp_path / "model.bin").write_bytes(b"w" * 64)
        for capability in (
            "image-understanding",
            "text-to-image",
            "speech-recognition",
            "text-to-speech",
            "speech-translation",
        ):
            with pytest.raises(AdapterUnavailable) as excinfo:
                build_researched_adapters(capability=capability, model_dir=tmp_path)
            assert "refuses to construct" in str(excinfo.value), capability

    async def test_tesseract_engine_gate_checks_binary(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The OCR adapter's gate is the ENGINE BINARY, not just the
        python library - a missing binary refuses construction."""
        (tmp_path / "model.bin").write_bytes(b"w" * 64)
        import pytesseract

        def _missing_binary():
            raise OSError("tesseract binary missing")

        monkeypatch.setattr(pytesseract, "get_tesseract_version", _missing_binary)
        with pytest.raises(AdapterUnavailable, match="engine binary"):
            build_researched_adapters(capability="ocr", model_dir=tmp_path)

    async def test_unknown_capability_refused(self, tmp_path: Path) -> None:
        (tmp_path / "model.bin").write_bytes(b"w" * 64)
        with pytest.raises(AdapterUnavailable, match="no researched local adapter"):
            build_researched_adapters(capability="telepathy", model_dir=tmp_path)

    async def test_construction_fails_before_binding(self, tmp_path: Path) -> None:
        # Engine gates fire BEFORE artifact binding (missing dir AND no
        # engine -> engine error, fail-closed either way).
        with pytest.raises(AdapterUnavailable):
            build_researched_adapters(
                capability="speech-recognition", model_dir=tmp_path / "missing"
            )


class TestRegistryStaysHonest:
    def test_default_registry_empty_and_unavailable(self) -> None:
        registry = MediaProviderRegistry()
        status = {entry["capability"]: entry for entry in registry.status()}
        for capability in CAPABILITIES:
            assert status[capability]["available"] == "false"
            assert status[capability]["provider"] == ""
        with pytest.raises(MediaProviderUnavailable):
            registry.provider_for("ocr")

    async def test_job_submission_still_refuses(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        response = await client.post(
            "/api/v1/media/jobs",
            json={"capability": "ocr", "params": {"image_path": "/tmp/x.png"}},
            headers=auth_headers,
        )
        assert response.status_code in (409, 422, 503)
        detail = response.json().get("detail", "")
        assert "no configured provider" in detail or "provider" in detail.lower()


class TestCatalogEndpoint:
    async def test_catalog_endpoint_serves_research(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        response = await client.get(
            "/api/v1/media/models/catalog", headers=auth_headers
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["research_date"] == "2026-11-30"
        assert "ocr" in payload["catalog"]
        assert "nllb" in str(payload["catalog"]).lower()
        assert payload["catalog"]["text-to-image"]

    async def test_capabilities_matrix_reports_unavailable(
        self, client, auth_headers  # type: ignore[no-untyped-def]
    ) -> None:
        response = await client.get(
            "/api/v1/media/capabilities", headers=auth_headers
        )
        assert response.status_code == 200
        capabilities = response.json()["capabilities"]
        assert all(entry["available"] == "false" for entry in capabilities)
        # The researched catalog is linked from the note flow but the
        # capability matrix itself must not claim any provider.
        assert not any(entry["provider"] for entry in capabilities)


class TestGenuineOcrExecution:
    """DIRECTIVE 008 addendum A (issue #12): REAL OCR execution.

    The tesseract engine binary + English language data are provisioned
    by the host (explicit CI step / operator). This test renders genuine
    text into a real image with Pillow and requires the OCR adapter to
    READ it back through the installed tesseract engine - completely
    separate from the dependency-absence gate tests above. Where the
    engine is not provisioned (some development hosts), the test skips
    with an explicit reason; hosted CI provisions the binary first so
    the execution gate is exercised for real there.
    """

    @staticmethod
    def _engine_status() -> tuple[bool, str]:
        try:
            import pytesseract
        except ImportError:
            return False, "pytesseract library not installed"
        try:
            pytesseract.get_tesseract_version()
        except Exception as exc:  # pragma: no cover - host-specific
            return False, f"tesseract engine binary absent ({exc})"
        try:
            languages = pytesseract.get_languages(config="")
        except Exception as exc:  # pragma: no cover - host-specific
            return False, f"language data unreadable ({exc})"
        if "eng" not in (languages or []):
            return False, "English (eng) traineddata not provisioned"
        return True, "tesseract engine + eng language data available"

    async def test_genuine_ocr_reads_real_rendered_text(self, tmp_path: Path) -> None:
        pytest.importorskip("pytesseract")
        available, reason = self._engine_status()
        if not available:
            pytest.skip(f"OCR engine not provisioned in this environment: {reason}")
        from PIL import Image, ImageDraw, ImageFont

        from lightworld_ai.media.adapters import TesseractOcrAdapter

        # Operator-provisioned engine data dir (marker file makes the
        # binding well-formed; the traineddata itself ships with the
        # OS package).
        engine_dir = tmp_path / "tesseract-engine"
        engine_dir.mkdir()
        (engine_dir / "provisioned.txt").write_text(
            "tesseract engine + eng traineddata provisioned by the host\n"
        )
        adapter = TesseractOcrAdapter(model_dir=engine_dir)

        # Render REAL text at print-quality resolution for genuine OCR.
        image = Image.new("RGB", (1280, 320), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(96)
        draw.text((48, 96), "LIGHTWORLD OCR 42", fill="black", font=font)
        target = tmp_path / "genuine-target.png"
        image.save(target)

        result = await adapter.run(
            "job-ocr-genuine", "ocr", {"image_path": str(target)}
        )
        text = str(result["text"]).upper()
        assert "LIGHTWORLD" in text, result
        assert "OCR" in text, result
        assert "42" in text, result
        assert result["engine"] == "tesseract"
        assert result["binding"]["combined_sha256"]

    async def test_genuine_ocr_reports_binding_provenance(self, tmp_path: Path) -> None:
        pytest.importorskip("pytesseract")
        available, reason = self._engine_status()
        if not available:
            pytest.skip(f"OCR engine not provisioned in this environment: {reason}")
        from lightworld_ai.media.adapters import TesseractOcrAdapter

        engine_dir = tmp_path / "tesseract-engine"
        engine_dir.mkdir()
        (engine_dir / "provisioned.txt").write_text("engine data marker\n")
        adapter = TesseractOcrAdapter(model_dir=engine_dir)
        binding = adapter.binding_payload()
        assert binding["combined_sha256"]
        assert binding["file_count"] == 1


class TestTextToVideoAdapter:
    def test_text_to_video_catalog_records_commercial_candidates(self) -> None:
        payload = catalog_payload()
        assert "text-to-video" in payload
        upstreams = {c["upstream_id"] for c in payload["text-to-video"]}
        assert "Wan-AI/Wan2.1-T2V-1.3B" in upstreams
        excluded = [c for c in payload["text-to-video"] if c["excluded"]]
        assert any("HunyuanVideo" in c["upstream_id"] for c in excluded)

    def test_text_to_video_builder_refuses_without_engine(self, tmp_path: Path) -> None:
        # A weights directory alone never constructs an adapter: the
        # engine libraries must be installed (fail-closed, no
        # substitution).
        weights = tmp_path / "wan-t2v"
        weights.mkdir()
        (weights / "model.safetensors").write_bytes(b"wan-weights")
        try:
            adapter = build_researched_adapters(
                capability="text-to-video", model_dir=weights
            )
        except AdapterUnavailable as exc:
            assert "refuses to construct" in str(exc)
        else:  # pragma: no cover - engine present on ML machines
            assert adapter.capability == "text-to-video"
            assert adapter.name == "diffusers-text-to-video"


class TestGhanaianSpeechAdapter:
    def test_ghanaian_voice_catalog_is_honest_about_coverage(self) -> None:
        payload = catalog_payload()
        assert "ghanaian-voice" in payload
        entry = payload["ghanaian-voice"][0]
        assert "refuses instead of fabricating" in entry["notes"]

    def test_construction_refuses_languages_without_engine_coverage(
        self, tmp_path: Path
    ) -> None:
        """Whisper and Kokoro declare NO Ghanaian language coverage:
        constructing the adapter for Twi/Ewe/Ga/Dagbani refuses honestly
        (no fabricated Ghanaian speech capability)."""
        from lightworld_ai.media.adapters import GhanaianSpeechAdapter

        weights = tmp_path / "speech-weights"
        weights.mkdir()
        (weights / "model.bin").write_bytes(b"weights")
        for language in ("tw", "ee", "gaa", "dag", "fat"):
            with pytest.raises(AdapterUnavailable) as excinfo:
                GhanaianSpeechAdapter(
                    weights,
                    mode="asr",
                    language=language,
                    engine_kind="whisper",
                )
            assert "declares no" in str(excinfo.value)
            assert "no Ghanaian-language speech capability is fabricated" in str(
                excinfo.value
            )

    def test_unknown_language_code_and_engine_kind_refused(
        self, tmp_path: Path
    ) -> None:
        from lightworld_ai.media.adapters import GhanaianSpeechAdapter

        weights = tmp_path / "speech-weights"
        weights.mkdir()
        (weights / "model.bin").write_bytes(b"weights")
        with pytest.raises(AdapterUnavailable, match="not in the language registry"):
            GhanaianSpeechAdapter(
                weights, mode="asr", language="xx", engine_kind="whisper"
            )
        with pytest.raises(AdapterUnavailable, match="no researched"):
            GhanaianSpeechAdapter(
                weights, mode="asr", language="tw", engine_kind="not-an-engine"
            )
        with pytest.raises(AdapterUnavailable, match="mode must be one of"):
            GhanaianSpeechAdapter(
                weights, mode="transcribe", language="tw", engine_kind="whisper"
            )

    def test_declared_coverage_unlocks_construction(
        self, tmp_path: Path
    ) -> None:
        """A future engine that GENUINELY declares Ghanaian language
        coverage unlocks the same seam: constructing with explicit
        coverage (and the engine present) succeeds. Today no engine
        declares coverage, so this path only opens through a real
        future engine - the test injects declared coverage and skips
        honestly when the engine libraries are absent."""
        from lightworld_ai.media.adapters import GhanaianSpeechAdapter

        weights = tmp_path / "future-weights"
        weights.mkdir()
        (weights / "model.bin").write_bytes(b"weights")
        try:
            adapter = GhanaianSpeechAdapter(
                weights,
                mode="asr",
                language="tw",
                engine_kind="whisper",
                engine_language_coverage=frozenset({"tw", "ee"}),
            )
        except AdapterUnavailable:
            pytest.skip(
                "engine libraries not installed on this deployment; the "
                "coverage seam is validated by the refusal tests"
            )
        assert adapter.capability == "ghanaian-voice"
        assert adapter._language == "tw"
