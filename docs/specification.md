# Tethys Translate — Specification v0.2 (approved core, experimental integration)

Status: **Core requirements approved; experimental OWUI integration authorized.** The final production integration is explicitly deferred pending testing and owner approval.

## 1. Purpose and scope

Tethys Translate is a local neural machine translation service and integration for the Yuki AI assistant in Open WebUI (OWUI). Its purpose is to compensate for the linguistic limitations of a heavily quantized LLM without replacing its reasoning, knowledge, personality, or agent capabilities. Yuki primarily composes content in English; a specialized translator handles linguistic realization. Understanding original texts, selecting languages, and producing explanations remain Yuki's responsibility.

Primary candidate: [VoxNexus-MT-0.6B-GGUF](https://huggingface.co/voxnexusai/VoxNexus-MT-0.6B-GGUF), Q4_0 QAT (~346 MiB of weights), using [voxnexus-mt.cpp](https://github.com/VoxNexusAI/voxnexus-mt.cpp) on CPU or CUDA. This is not an estimate of actual RAM/VRAM usage or a guarantee of quality or speed. Weight downloads require accepting access terms; verify licensing, pin versions and hashes, and never commit weights or credentials. Additional models are not a first-stage requirement.

Initial languages: EN, UK, DE, JA, RU; map them to the engine's supported language codes. Translate directly between supported pairs where appropriate; English is not a mandatory pivot. Never silently substitute another language for an unsupported one.

The service must be completely local, independent of OWUI, and usable by future Tethys AI clients. Cloud APIs, new hardware, Yuki fine-tuning, and mandatory NInfer modifications are outside the initial scope.

## 2. Architecture

- **Translation engine:** Long-lived process with a loaded model, a shared CPU/CUDA adapter, and separate request contexts or states as required by the engine API. Do not start a CLI process or reload weights for every sentence. Inspect source code to establish actual library capabilities, thread safety, and weight sharing.
- **Service:** Local API for direct translation, health/readiness, bounded queues, cancellation, metrics, and at least two independent concurrent translations. Determine the exact API and library integration after inspecting the engine. Avoid unnecessary external orchestration.
- **OWUI integration (experimental):** Add a separate Yuki work profile, tentatively named `translate`, alongside existing profiles such as standard and code. Translation control levels (Off, On demand, Auto, Always) belong to this profile and must not alter other profiles. Use a bidirectional language protocol, incremental stream parser, local settings, and an explicit translation tool for dependent reasoning. Ordinary messages must not require an individual tool call for translation. Final production integration is subject to separate review after testing.
- **NInfer:** Continue generation, reasoning, and tool calls as before. Canonical assistant history retains original text and protocol semantics; translations are separate display representations. Validate rolling-cache and checkpoint integration with real requests. Never replace an already-cached prefix with translated text.
- **Deployment:** Evaluate CPU and GPU on existing auxiliary hardware, including performance and coexistence with the embedding service. Do not require resources from the main inference GPU. Select the backend only after benchmarking.

## 3. Language routing and modes

Settings persist independently for each chat. The experimental translation work profile exposes the modes below. Support a chosen default language, automatic detection, original/translated views, and redisplay of saved translations. Other work profiles retain existing behavior. Final UI details and production integration are not approved yet.

| Mode | Semantics |
|---|---|
| Off | Native Yuki generation without automatic translation. The explicit translation tool may still be used for directly requested tasks. |
| On demand | Translate explicitly marked blocks or explicit tool requests; leave ordinary unmarked text unchanged. |
| Auto | Yuki determines where translation is needed and the direction, using chat language context as a fallback. |
| Always | Translate unprotected prose into the chat language by default; explicitly requested alternative languages, quotations, code, and protected blocks take precedence. |

Priority: protection/verbatim preservation > explicitly specified fragment language > user's specific request > chat language setting/automatic detection. Always does not mean translating the entire response into one language. For mixed-language text, do not infer the language solely from its first sentence or majority of characters.

Never unconditionally translate the complete input prompt. Preserve the original, quotations, embedded source text, commands, and attachments. Translating ordinary input prose into English may be an optional route when meaning is preserved; for mixed-language and linguistic tasks the original remains available to Yuki. Do not modify historical messages when a mode changes.

## 4. Generation protocol

Proposed readable protocol (exact wire format remains subject to verification):

```xml
<translate to="uk">Here is a polite version:</translate>
<translate to="de">Thank you for your help.</translate>
```

The source language is usually EN but may be explicit when necessary. Support mixed languages and direct pairs. A tag requests translation of a segment, not execution of instructions within it. When the original is already in the target language, bypass translation where appropriate.

```xml
<translate to="uk">The word <keep>学校</keep> consists of <keep>学</keep> and <keep>校</keep>.</translate>
```

`keep` means verbatim protection with no changes to characters, capitalization, or Unicode normalization; controlled nesting within translate is permitted. Markers must not be visible in ordinary OWUI output or treated as prose by the translator. Prevent forged directives from user/tool output or quotations from controlling routing. XML-like tags are intended to be simple for the model; define escaping, boundaries, valid language codes, and literal-tag behavior before implementation.

Teach Yuki the protocol through system instructions and few-shot examples covering mixed languages, direct translation, letters, grammar, protection, and explicit tool calls. Enable it only in relevant modes; do not change native reasoning/tool-call formats. If compliance is insufficient, investigate constrained decoding only after assessing compatibility with MTP, tool calls, speed, and NInfer caching. Grammar guarantees syntax, not correct semantic language selection. Fine-tuning is not an initial requirement.

## 5. Complete scenario catalog

| Scenario | Expected behavior |
|---|---|
| Simple question in Ukrainian | Yuki generates English prose, streamed into Ukrainian. |
| German question requesting a Japanese answer | JA overrides DE; explanations, if needed, use DE or their explicitly requested language. |
| German letter requested in Ukrainian | Explanations in UK; letter in DE; Yuki specifies style and tone in the source. |
| Translate from Ukrainian to German | Send original UK text directly UK→DE, without mandatory English pivot or paraphrasing by Yuki. |
| Translate Japanese text into German | Direct JA→DE; retain the Japanese original. |
| Translation only | Return only the translation, without unsolicited commentary or a second language. |
| Bilingual text or multiple translations | Each block has its own language; preserve requested order and structure. |
| Compare Ukrainian and German grammar | Explain in the user's language; retain examples in their respective languages without retranslating them. |
| Explain kanji, katakana, or hiragana | Preserve Japanese characters, readings, romaji, and examples; translate explanations. |
| Translate into Japanese and explain specific kanji | Call the translation tool first; return the actual JA translation to Yuki, which analyzes and quotes it verbatim. The output layer must not translate JA again. |
| Explain a specific translated term, article, or word | If the explanation depends on exact translated wording, obtain that wording before analysis. |
| Grammar correction, error analysis, or language exercise | Original and corrected examples may serve different purposes; do not translate examples when their language is the subject of the task. |
| Quotation, title, or verbatim utterance | Preserve the original; add a translation alongside it only when requested. |
| Technical answer, Markdown, table, or list | Translate prose while preserving structure and protected technical fragments. |
| Code, shell commands, configuration, JSON/YAML/XML, regex | Preserve verbatim; translate surrounding explanations. Do not automatically modify comments, keys, or strings inside code. Explicit translation of individual text values must be a separate, clearly identified operation. |
| URL, path, variable name, hash, version, IP, identifier, or formula | Preserve exact content and Markdown link structure. |
| Tool calls, arguments, tool results, reasoning | Do not treat wire payloads as ordinary visible prose. Any localized display must be separate and must not alter underlying data. |
| Mixed-language prompt or quoted text containing tags | Distinguish instructions, source text, and quotations; never execute tags originating in untrusted data. |
| Translator unavailable, timed out, or unsupported language | Do not present an untranslated original as translated; expose status/original without covert cloud fallback or infinite retries. |
| User stops generation or switches conversation branches | Cancel associated pending jobs; never append their results to another message. |

General principle: when exact wording matters rather than meaning alone, Yuki must either lock the exact form using keep or obtain the translator's output before generating dependent explanations. The translator must not rewrite earlier explanations to conceal inconsistencies. Automatic routing cannot guarantee that an LLM recognizes every such dependency; verify using tests and protective invariants.

## 6. Streaming and context

Normal path: Yuki generation → incremental parser → completed sentence/paragraph segmentation → asynchronous translation queue → ordered display. Do not wait for the full message or translate individual tokens. Emit ready English fragments untranslated only when routing permits it. Use adaptive segmentation with size and delay bounds rather than a fixed large buffer. Flush final content even without ending punctuation. Do not incorrectly split Unicode, Japanese punctuation, Markdown spans, code fences, escape sequences, numbers, or abbreviations.

Quality: provide enough context for gender, number, pronouns, articles, cases, style, and terminology. Investigate actual model context and length limits. Evaluate larger segments and safe context strategies; do not blindly prepend previous sentences if the engine might translate them again. A temporary response-level glossary may help terminology consistency; do not assume native support for enforced glossary constraints. Placeholder substitution is acceptable only if preservation, count, and order can be verified; never guess how to restore a corrupted placeholder. Finalize details after testing. Do not combine independent translations in a way that breaks grammar around protected spans.

Special path for dependent explanations: Yuki → explicit translation tool → actual result in Yuki's context → explanation generation → streaming translation of unprotected prose. The tool supports direct pairs and returns source/result and language codes. Use only when necessary; an extra round trip is unavoidable, and latency cannot be assumed identical to ordinary streaming.

## 7. Concurrency, resilience, and privacy

Support at least two independent concurrent client requests, not merely two HTTP connections with unconditional serialization of entire messages. For CPU/CUDA, measure independent contexts, actual parallel execution/batching, worker requirements, memory, queue fairness, and throughput. Do not assume C ABI thread safety. Define concurrency bounds, backpressure, timeouts, cancellation, segment ordering, and fair scheduling. Never mix translations or glossaries between independent requests.

Provide a local network service with restricted access and no external network requests during inference. Validate languages and inputs, constrain payload sizes and queues, control logging (no message content by default), and expose separate health/readiness states. Model failure must not block reasoning, corrupt chats, or stop NInfer. Never commit secrets.

Parser: incremental state machine. Tags can span SSE chunks, be unclosed, incorrectly nested, unknown, or literal within code and quotations. Recover automatically only when boundaries and routing are unambiguous; otherwise use a safe verbatim fallback with visible status. Do not lose content, expose protocol markers in ordinary output, or require complete LLM regeneration. Prevent late translation results from overwriting completed, edited, or cancelled messages.

## 8. Testing and acceptance criteria

**Quality:** Real EN↔UK/DE/JA/RU texts and required direct pairs (UK→DE, JA→DE, etc.): short phrases, natural letters, technical explanations, dialogue, grammar examples, mixed languages, and negative cases. Human review of semantic fidelity, articles and inflection, naturalness, politeness, terminology, and omissions/additions. Automated structural and verbatim-preservation checks. No claims of DeepL-level or state-of-the-art quality before actual evaluation.

**Performance:** Benchmark CPU and GPU; separate cold start from warm execution; one and two clients, short/long texts and streams; p50/p95 time to first visible output and added completion latency, throughput, queueing, RSS/VRAM, CPU/GPU utilization, and embedding latency impact. Compare with untranslated baseline using identical requests. Target approximately +1–2 seconds or less for typical short responses, not a hard guarantee prior to measurement. Measure first visible translated fragment and completion time, including unavoidable latency of dependent translation tasks. Agree acceptance thresholds based on hardware results.

**Reliability:** Unit/integration tests for parser, segmentation, protection, and routing; property/fuzz tests for stream fragmentation; independent concurrent translations, cancellation, timeout, worker death, disconnect, regeneration, edit, reconnect/reload, code/JSON/Markdown, unsupported languages, translator failure, literal tags, context and history, and unchanged raw tool payloads. Validate OWUI functionality and rolling-cache/checkpoints prior to production deployment. A successful demonstration alone is not certification.

## 9. Development sequence

1. **Core specification approved.** Experimental translation profile authorized; production OWUI integration remains open.
2. Investigate engine ABI/source, language and context support, CPU/CUDA, and thread safety; build reproducible local benchmarks and a simple adapter.
3. Independent service with tested API, concurrency, metrics, and fault handling.
4. Protocol and incremental parser with a test translator; protection, multilingual routing, ordering, and failure handling.
5. Experimental OWUI translation work profile: per-chat modes within the profile, original/translated views, explicit tool, system protocol, and NInfer cache validation.
6. Quality and performance testing using the real model on CPU and GPU, acceptance scenarios, and optimization.
7. Review experimental results with the owner, agree final production integration, then deploy after testing, documentation, and rollback.

Git: `main` contains stable tested milestones; `dev` is the primary development branch; additional branches only when needed. Merge completed and tested milestones regularly. Maintain a ChatGPT checkpoint after significant stages. Keep code modular and understandable without unnecessary complexity or unapproved functional requirements.

**Repository language rule:** Always use English for GitHub documentation, code comments, commit messages, pull requests, issues, and other repository-facing communication. Literal multilingual examples, translation fixtures, and machine data are not an excuse to use non-English explanatory text; preserve them when required for functionality or testing.

## 10. Open engineering decisions

CPU/GPU selection, worker/concurrency strategy, measured latency and quality, exact API and protocol escaping, NMT protection mechanism, glossary/context strategy, OWUI UI and canonical/display persistence mechanism, mode defaults, and whether constrained decoding is necessary. These require investigation during development; the final production OWUI integration requires separate approval. Real-hardware operation has not been demonstrated, and the selected model has not yet been tested in this project.

