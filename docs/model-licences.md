# Tara model and component licence audit

Checked 2026-12-29 against primary sources (model cards, LICENSE files,
official terms). **Not legal advice.** Uncertain means the primary text
is silent, gated, or ambiguous; do not rely on it without written
clarification. Scope: Raj sells Tara; end users post outputs on monetised
YouTube/Instagram. Runtime registry: `tara/model_licences.py` (single
source of truth, served at `/api/models/licences`).

Policy implemented in Tara:

1. Default/bundled/recommended models are commercial-safe only
   (FLUX.2 Klein 4B, Z-Image-Turbo, Qwen-Image-Edit-2511, Apache Qwen
   planner checkpoints, Qwen3-TTS, ACE-Step 1.5, faster-whisper).
2. Bring-your-own-model with licence detection from local files or user
   declaration, plain-language notice, explicit acceptance recorded with
   timestamp and licence hash. Restricted models never auto-installed;
   unknown licence = restricted.
3. In-app licence notice per model: badge, notice text, licence link,
   acceptance state, monetised-output warning where applicable.
4. This audit; blockers below must be decided before selling Tara.

Generic duties: Apache-2.0/MIT/MIT-CMU = include licence text, retain
copyright/attribution notices, mark modified files (Apache), reproduce
any NOTICE file, no trademark rights.

## Registry (generated from tara/model_licences.py)

| Model | Licence | Badge | Commercial use | Monetised outputs | Threshold / conditions | Bundle | Gated | Notes |
|---|---|---|---|---|---|---|---|---|
| FLUX.2 Klein 4B | Apache License 2.0 (https://github.com/black-forest-labs/flux2) | Commercial OK | allowed | allowed |  | allowed | no | Tara's current scene/character image model (mflux). |
| Z-Image-Turbo | Apache License 2.0 (https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) | Commercial OK | allowed | allowed |  | allowed | no | Commercial-safe image option; runtime adapter not yet wired. |
| Qwen-Image-Edit-2511 | Apache License 2.0 (https://huggingface.co/Qwen/Qwen-Image-Edit-2511) | Commercial OK | allowed | allowed |  | allowed | no | Commercial-safe editing option; heavy on 24 GB, adapter not yet wired. |
| FLUX.2 Klein 9B | FLUX Non-Commercial License (https://huggingface.co/black-forest-labs/FLUX.2-klein-9b) | Non-commercial | not_allowed | not_allowed | Non-commercial purpose excludes direct/indirect payment, revenue-generating activity and end-user impact. Monetised YouTube/Instagram use needs a paid Black Forest Labs licence. | not_allowed | yes | Bring-your-own only; never a Tara default or auto-install. |
| Qwen-Image-2.1 | Qwen Research License (https://huggingface.co/Qwen/Qwen-Image-2.1) | Non-commercial | not_allowed | not_allowed | Research/evaluation only; commercial use needs a separate Qwen licence. | not_allowed | yes | Bring-your-own only; never a Tara default or auto-install. |
| LTX-2.3 MLX Q4 | LTX-2 Community License (https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2) | Conditional | conditional | conditional | Free for entities under US $10M annual revenue Paid Commercial Use Agreement at/above US $10M entity revenue. No use in a product directly competing with Lightricks without a separate licence. Pass licence terms to recipients. Keep AI-disclosure/watermark features; disclose machine-generated content. | conditional | yes | Conditional: usable in sold Tara only under the community terms. |
| LTX-2.5 MLX int8 | LTX-2.x Community License (https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x) | Conditional | conditional | conditional | Free for entities under US $10M annual revenue Paid Commercial Use Agreement at/above US $10M entity revenue. No use in a product directly competing with Lightricks without a separate licence. Pass licence terms to recipients. Keep AI-disclosure/watermark features; disclose machine-generated content. | conditional | yes | Conditional: usable in sold Tara only under the community terms. |
| LTX LipDub IC-LoRA (DubIt) | LTX-2 Community License (https://huggingface.co/Lightricks/LTX-2.3-22b-IC-LoRA-DubIt) | Conditional | conditional | conditional | Free for entities under US $10M annual revenue Derivative of LTX-2; same community terms and competing-product clause. Keep AI-disclosure/watermark features; disclose machine-generated content. | conditional | yes | Gated download; user accepts licence on Hugging Face. |
| Wan 2.1 MLX | Apache License 2.0 (https://huggingface.co/Wan-AI/Wan2.1-T2V-14B) | Commercial OK | allowed | allowed |  | allowed | no | Placeholder only; no compatible pipeline installed yet. |
| Gemma 3 12B IT 4-bit | Gemma Terms of Use (https://ai.google.dev/gemma/terms) | Conditional | conditional | conditional | Use and redistribution subject to Gemma Terms of Use and Prohibited Use Policy; pass terms to recipients and include required notices. Mark AI-generated content where the terms require it. | conditional | yes | LTX-2.3 text encoder. |
| Gemma 4 bundled with LTX-2.5 | Apache License 2.0 (https://ai.google.dev/gemma/docs/gemma_4_license) | Commercial OK | allowed | allowed |  | allowed | no | Gemma 4 is Apache-2.0; Gemma Terms do not cover Gemma 4. |
| t5gemma text encoder | Gemma Terms of Use (https://ai.google.dev/gemma/terms) | Conditional | conditional | conditional | Use and redistribution subject to Gemma Terms of Use and Prohibited Use Policy; pass terms to recipients and include required notices. | conditional | yes | Encoder inside Stable Audio 3; ship Gemma Notice alongside. |
| qwen3.5:4b | Apache License 2.0 (https://ollama.com/library/qwen3.5) | Commercial OK | allowed | allowed |  | allowed | no |  |
| qwen3.5:9b | Apache License 2.0 (https://ollama.com/library/qwen3.5) | Commercial OK | allowed | allowed |  | allowed | no |  |
| qwen4:35b-a3b | Apache License 2.0 (https://huggingface.co/Qwen/Qwen4-35B-A3B) | Commercial OK | allowed | allowed |  | allowed | no |  |
| Qwen4 35B-A3B UD-IQ4_XS GGUF | Apache License 2.0 (https://huggingface.co/Qwen/Qwen4-35B-A3B) | Commercial OK | allowed | allowed |  | allowed | no | Unsloth quant of an Apache-2.0 base; verify quant repo terms. |
| Qwen4 35B-A3B UD-IQ3_XXS GGUF | Apache License 2.0 (https://huggingface.co/Qwen/Qwen4-35B-A3B) | Commercial OK | allowed | allowed |  | allowed | no | Unsloth quant of an Apache-2.0 base; verify quant repo terms. |
| Qwen3-TTS | Apache License 2.0 (https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) | Commercial OK | allowed | allowed | Voice cloning: only clone voices with the speaker's consent; disclose synthetic voice where required. | allowed | no | Verify exact checkpoint licence; some Qwen releases differ. |
| ACE-Step 1.5 turbo | MIT License (https://huggingface.co/ACE-Music/Ace-Step1.5) | Commercial OK | allowed | allowed |  | allowed | no | MIT code and weights; bundled Qwen components Apache-2.0. |
| faster-whisper | MIT License (https://github.com/SYSTRAN/faster-whisper) | Commercial OK | allowed | allowed |  | allowed | no |  |
| Whisper small.en weights | MIT License (https://github.com/openai/whisper) | Commercial OK | allowed | allowed |  | allowed | no |  |
| Stable Audio 3 Small SFX | Stability AI Community License (https://stability.ai/license) | Conditional | conditional | conditional | Free commercial use only under US $1M aggregate annual revenue; register with Stability AI Register with Stability AI before commercial use; display 'Powered by Stability AI' prominently; ship agreement and attribution; above US $1M revenue licence terminates, Enterprise licence required. Includes a t5gemma encoder under Gemma Terms. | conditional | yes | Conditional; never auto-install without acceptance. |
| macOS system voices | Apple macOS terms (system component) (https://www.apple.com/legal/sla/) | Conditional | conditional | not_allowed | macOS SLA: System Voices only while running macOS, for personal non-commercial original content. Recording, publishing or redistributing in profit, public-sharing or commercial contexts is not permitted. | not_allowed | no | Personal preview only; export voice must be Qwen3-TTS or another commercial-cleared voice. Never bundle voices. |
| Ollama runtime | MIT License (https://github.com/ollama/ollama) | Commercial OK | allowed | allowed |  | allowed | no | Runtime licence does not cover models pulled through it. |
| llama.cpp runtime | MIT License (https://github.com/ggml-org/llama.cpp) | Commercial OK | allowed | allowed |  | allowed | no |  |
| mflux runtime | MIT License (https://github.com/filipstrand/mflux) | Commercial OK | allowed | allowed |  | allowed | no | Runtime licence does not cover FLUX weights. |
| MLX framework | MIT License (https://github.com/ml-explore/mlx) | Commercial OK | allowed | allowed |  | allowed | no |  |
| FFmpeg | LGPL-2.1-or-later or GPL (depends on build) (https://ffmpeg.org/legal.html) | Conditional | conditional | allowed | Selling Tara with bundled FFmpeg: use an LGPL build without GPL-only components (e.g. libx264/libx265) or comply with GPL source-offer duties. Verify the exact shipped build. | conditional | no | Blocker check before sale: record buildconf of shipped build. |
| Tauri | MIT OR Apache-2.0 (https://github.com/tauri-apps/tauri) | Commercial OK | allowed | allowed |  | allowed | no |  |
| React / React DOM | MIT License (https://github.com/facebook/react) | Commercial OK | allowed | allowed |  | allowed | no |  |
| Pillow | MIT-CMU (HPND) (https://github.com/python-pillow/Pillow) | Commercial OK | allowed | allowed |  | allowed | no |  |
| certifi | MPL-2.0 (https://github.com/certifi/python-certifi) | Conditional | conditional | allowed | File-level copyleft: keep certifi source/licence available; unmodified use in a sold app is permitted. | conditional | no |  |


## Audit findings and blockers before selling Tara

1. FLUX.2 Klein 9B and Qwen-Image-2.1: non-commercial/research only.
   Excluded from defaults, recommendations and auto-install; BYOM only
   behind non-commercial acknowledgement. Done in registry/UI.
   Secondary claims of a commercial-output carve-out for Klein 9B are
   uncertain; the licence definition excludes payment/revenue/end-user
   use. Do not rely on them.
2. macOS say voices: Apple SLA allows System Voices only while running
   macOS for personal non-commercial original content; recording,
   publishing or redistributing in profit, public-sharing or commercial
   contexts is not permitted. Personal preview only, clearly labelled.
   Export voice must be Qwen3-TTS or another commercial-cleared voice.
   Registry marks monetised outputs not allowed; export-path
   enforcement remains a product decision for Raj.
3. LTX-2.3/2.5/LipDub: free under US$10M entity revenue, but
   Attachment A para 20 bars use in a product directly competing with
   Lightricks commercial products without a separate licence, at any
   revenue. Tara is an AI video app; whether it directly competes is
   uncertain and is the biggest open risk. Get written clarification
   or a commercial licence before selling Tara with LTX as a headline
   feature. Also: licence flow-down, in-app licence copy, AI disclosure
   on exports, provenance preservation, US$10M revenue tripwire.
4. Stable Audio 3 Small SFX: register with Stability AI before
   commercial use, display Powered by Stability AI prominently, ship
   agreement + attribution + Gemma t5gemma notices. Above US$1M
   aggregate annual revenue the licence terminates; Enterprise licence
   or replace (procedural soundscape / ACE-Step / own SFX).
5. FFmpeg: LGPL by default, GPL if built with GPL components such as
   libx264/libx265, unredistributable if nonfree. Tara currently calls
   user/Homebrew FFmpeg (GPL build) as a separate process and encodes
   libx264; distributing nothing avoids most duties, uncertain
   long-term. Never bundle a GPL/nonfree build; choose user-installed
   FFmpeg documented, or bundled LGPL-only build with
   h264_videotoolbox/OpenH264 plus licence/source compliance.
   H.264/HEVC/AAC patent licensing is separate and uncertain.
6. Gemma 3/t5gemma duties: acceptance, use-restriction flow-down,
   terms copy, Notice file, modification notices. Gemma 4 (LTX-2.5)
   is Apache-2.0 and avoids this. t5gemma hides inside Stable Audio.
7. Never pre-bundle or mirror gated weights in a way that bypasses
   gate/acceptance (Klein 9B, LTX, Gemma 3/t5gemma, Stable Audio).
8. Qwen checkpoint warning: only the pinned Apache checkpoints are
   commercial defaults. Other Qwen releases use Community/Research
   licences; re-check every variant added.
9. Separate risks not covered by model licences: voice/likeness
   consent for cloning, training-data/IP claims in outputs, codec
   patents, trademark use of model names in marketing, and
   YouTube/Instagram AI-content disclosure rules. Label AI-generated
   exports by default.

Commercial-safe default stack: Klein 4B / Z-Image-Turbo /
Qwen-Image-Edit-2511 (image), Apache Qwen checkpoints (planner),
Qwen3-TTS (voice), ACE-Step 1.5 (singing), faster-whisper
(verification), Gemma 4 encoder path; LTX and Stable Audio conditional;
Klein 9B, Qwen-Image-2.1 and macOS voices excluded from commercial use.
