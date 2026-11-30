# Multimodal open-weight model research (DIRECTIVE 008 Task 5)

Research date: 2026-11-30. Sources: public model cards, GitHub/Hugging Face
repositories and license pages retrieved via web search (links recorded per
section). Purpose: identify COMMERCIALLY USABLE open-weight models for the
platform's six media capabilities and implement appropriate runtime
adapters. Nothing was downloaded, activated or paid for during this research.

Selection rules applied:

1. The model WEIGHTS license must permit commercial use (Apache-2.0, MIT,
   CC-BY 4.0 with attribution, or equivalent permissive terms).
2. Non-commercial licenses are EXCLUDED and recorded as excluded (they are
   a real research finding, not a hidden option).
3. Deployment is LOCAL ONLY: adapters bind to operator-provisioned local
   weight directories (the same immutable-artifact discipline as the model
   serving runtime). No large models are downloaded onto the shared
   production VPS, and no paid service is activated.
4. Licensing claims below are as-of-research-date and must be re-verified
   against the live model card before any production activation.

## OCR

| Candidate | License | Size class | Notes | Source |
|---|---|---|---|---|
| PaddleOCR (PP-OCRv6) | Apache-2.0 | tiny/small/medium (1.5M-34.5M) | 100+ languages; document/scene OCR; CPU-friendly | github.com/PaddlePaddle/PaddleOCR (Apache-2.0) |
| Tesseract 5.x | Apache-2.0 | engine + language packs | Offline classic engine, 100+ languages, clean-print accuracy | tesseractocr.org; github repo |
| Qwen2.5-VL-3B/7B | Apache-2.0 (3B/7B) | 3B/7B | VLM with strong document OCR; heavier | Qwen release pages |

## Image understanding

| Candidate | License | Size class | Notes | Source |
|---|---|---|---|---|
| SmolVLM / SmolVLM2 | Apache-2.0 | 256M-2.2B | "fully open-source ... Apache 2.0", commercial use OK | HuggingFaceTB model cards + release blog |
| Qwen2.5-VL-3B/7B | Apache-2.0 (3B/7B) | 3B/7B | Strong general image understanding | Qwen release pages |

## Image generation

| Candidate | License | Size class | Notes | Source |
|---|---|---|---|---|
| FLUX.1-schnell | Apache-2.0 | 12B | Fast distilled variant; commercial use OK | FLUX release / computeprices.com listing |
| EXCLUDED: FLUX.1-dev | Non-Commercial License | 12B | Repo governed by FLUX.1 [dev] Non-Commercial License | huggingface.co/farpluto/flux-weights LICENSE |
| Stable Diffusion family (SDXL/SD1.5) | OpenRAIL variants | various | Use-restriction licenses (allowed commercial use with Acceptable Use Policy) | model cards |

## Speech recognition (ASR)

| Candidate | License | Notes | Source |
|---|---|---|---|
| Whisper (OpenAI open weights) | MIT | Robust multilingual ASR | assemblyai/micdrop license roundups |
| faster-whisper | MIT | Faster re-implementation | same |
| Moonshine | MIT (current models) | Very low latency; English + several languages | github.com/moonshine-ai/moonshine |
| Qwen3-ASR 0.6B/1.7B | Apache-2.0 | 52 languages/dialects incl. Chinese dialects | Qwen3-ASR release + model cards |

## Speech synthesis (TTS)

| Candidate | License | Notes | Source |
|---|---|---|---|
| Kokoro 82M | Apache-2.0 (weights + library) | Simplest license story; permissive commercial use | cartesia.ai/cekura license roundups |
| Magpie TTS (NVIDIA) | Apache-2.0 | Multilingual | cartesia roundup |
| Piper | MIT (code); voice licenses vary | CPU/RPi-class engine; per-voice licenses require verification | piper docs + roundups (one source claims GPL-3.0-or-later for the engine - must be re-verified before activation) |

## Translation

| Candidate | License | Notes | Source |
|---|---|---|---|
| MADLAD-400 (3B/10B) | Apache-2.0 | T5-based, 400+ languages incl. low-resource; primary commercial candidate | huggingface.co/google/madlad400-* + smartling license guide |
| M2M-100 (418M/1.2B) | MIT | 100 languages | community license notes |
| Opus-MT (Helsinki-NLP) | CC-BY 4.0 | Commercial use with attribution | smartling guide |
| Aya 101 | Apache-2.0 | 101 languages (African-language coverage incl. Akan/Twi listed in card - verify exact codes before activation) | Cohere model card |
| EXCLUDED: NLLB-200 | CC-BY-NC 4.0 | Non-commercial | huggingface card + picovoice guide |
| EXCLUDED: Tower/TowerInstruct | CC-BY-NC | Non-commercial | eurokommerz + smartling |

## Ghanaian-language gaps (honest)

ASR/TTS for Twi, Ewe, Ga, Dagbani and Ghanaian English has NO verified
commercially-usable open-weight model yet: Whisper's African-language
performance is unverified for these codes, and the promising candidates
(MADLAD-400, Aya, Qwen3-ASR) list language coverage that must be tested
per-language before any accuracy claim. Hausa is better covered (ASR and
MT candidates list it). The ghanaian-voice capability therefore stays
UNAVAILABLE with its honest refusal intact; any future activation is
gated on per-language evaluation evidence (the platform's evaluation
harness and language registry remain the measurement path).

## Runtime adapters implemented (this task)

`src/lightworld_ai/media/adapters.py` implements LOCAL, operator-provisioned
runtime adapters for the researched candidates:

| Adapter | Capability | Engine requirements | Default state |
|---|---|---|---|
| TransformersVisionAdapter | image-understanding, ocr | transformers + torch + local weights dir (SmolVLM/Qwen2.5-VL class) | NOT activated |
| TesseractOcrAdapter | ocr | tesseract binary + pytesseract | NOT activated |
| DiffusersImageAdapter | text-to-image | diffusers + torch + local FLUX.1-schnell weights | NOT activated |
| WhisperAsrAdapter | speech-recognition | transformers + torch + local whisper weights | NOT activated |
| KokoroTtsAdapter | text-to-speech | kokoro + local weights | NOT activated |
| MadladTranslationAdapter | speech-translation (text) | transformers + torch + local MADLAD weights | NOT activated |

Adapter contract (identical fail-closed discipline to the serving and
training runtimes):

* every adapter REFUSES to construct without its engine libraries (no
  silent substitution);
* every adapter binds to a LOCAL model directory provisioned by the
  operator through the same immutable-artifact workflow as the chat model
  serving runtime - the adapter records the directory's combined sha256
  into job provenance;
* NOTHING auto-downloads; no paid provider is activated; the media
  provider registry stays EMPTY by default and job submission still
  refuses honestly until an operator wires an adapter explicitly.
