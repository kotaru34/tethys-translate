"""Pinned VoxNexus v0.1.3 C ABI, with one native context per worker."""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass
from pathlib import Path
from threading import Event

ABI_VERSION = "0.1.3"
LANGUAGES = {
    "en": "eng_Latn", "uk": "ukr_Cyrl", "de": "deu_Latn",
    "ja": "jpn_Jpan", "ru": "rus_Cyrl",
}

class EngineError(Exception):
    def __init__(self, code: int):
        self.code = code
        super().__init__(f"Translation engine status {code}")

class Params(C.Structure):
    _fields_ = [
        ("n_threads", C.c_int32), ("n_threads_batch", C.c_int32),
        ("n_gpu_layers", C.c_int32), ("max_input_tokens", C.c_int32),
        ("max_output_tokens", C.c_int32), ("repetition_penalty", C.c_float),
        ("use_mmap", C.c_bool), ("poll", C.c_int32),
    ]

class NativeResult(C.Structure):
    _fields_ = [
        ("text", C.c_void_p), ("n_input_tokens", C.c_int32),
        ("n_output_tokens", C.c_int32), ("truncated", C.c_bool),
        ("t_encode_ms", C.c_double), ("t_first_token_ms", C.c_double),
        ("t_decode_ms", C.c_double), ("t_total_ms", C.c_double),
    ]

Progress = C.CFUNCTYPE(C.c_bool, C.c_char_p, C.c_void_p)

@dataclass(frozen=True)
class Translation:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    first_token_ms: float = 0
    inference_ms: float = 0

@dataclass(frozen=True)
class EngineConfig:
    library: Path
    model: Path
    threads: int = 2
    batch_threads: int = 2
    gpu_layers: int = 0
    max_tokens: int = 512

class VoxNexus:
    def __init__(self, config: EngineConfig):
        self.lib = C.CDLL(str(config.library.resolve()))
        self.ctx = C.c_void_p()
        self._bind()
        if self.lib.voxnexus_mt_version() != ABI_VERSION.encode():
            raise RuntimeError(f"VoxNexus ABI version must be {ABI_VERSION}")
        params = self.lib.voxnexus_mt_default_params()
        params.n_threads = config.threads
        params.n_threads_batch = config.batch_threads
        params.n_gpu_layers = config.gpu_layers
        params.max_input_tokens = params.max_output_tokens = config.max_tokens
        params.use_mmap = True
        params.poll = 0
        self.lib.voxnexus_mt_set_log_level(0)
        code = self.lib.voxnexus_mt_init(
            str(config.model.resolve()).encode(), C.byref(params), C.byref(self.ctx)
        )
        if code:
            detail = self.lib.voxnexus_mt_last_error().decode("utf-8", errors="replace")
            raise RuntimeError(f"VoxNexus initialization failed ({code}): {detail}")
        try:
            available = {
                self.lib.voxnexus_mt_language_model_code(self.ctx, i).decode()
                for i in range(self.lib.voxnexus_mt_n_languages(self.ctx))
            }
            if not set(LANGUAGES.values()) <= available:
                raise RuntimeError("Model is missing a required language")
        except BaseException:
            self.close()
            raise

    def _bind(self):
        signatures = {
            "version": (C.c_char_p, []),
            "last_error": (C.c_char_p, []),
            "default_params": (Params, []),
            "set_log_level": (None, [C.c_int]),
            "init": (C.c_int, [C.c_char_p, C.POINTER(Params), C.POINTER(C.c_void_p)]),
            "free": (None, [C.c_void_p]),
            "cancel": (None, [C.c_void_p]),
            "translate_stream": (C.c_int, [C.c_void_p, C.c_char_p, C.c_char_p,
                C.c_char_p, Progress, C.c_void_p, C.POINTER(NativeResult)]),
            "result_free": (None, [C.POINTER(NativeResult)]),
            "n_languages": (C.c_int32, [C.c_void_p]),
            "language_model_code": (C.c_char_p, [C.c_void_p, C.c_int32]),
        }
        for name, (restype, argtypes) in signatures.items():
            fn = getattr(self.lib, "voxnexus_mt_" + name)
            fn.restype, fn.argtypes = restype, argtypes

    def translate(self, text: str, source: str, target: str, stop: Event) -> Translation:
        if stop.is_set():
            raise EngineError(7)
        if source == target:
            return Translation(text)
        result = NativeResult()

        @Progress
        def progress(_text, _user_data):
            # Also observes cancellation race before native entry clears its flag.
            return not stop.is_set()

        try:
            code = self.lib.voxnexus_mt_translate_stream(
                self.ctx, text.encode(), LANGUAGES[source].encode(),
                LANGUAGES[target].encode(), progress, None, C.byref(result)
            )
            if code:
                raise EngineError(code)
            if stop.is_set():
                raise EngineError(7)
            if result.truncated:
                raise EngineError(8)  # Service-defined output-limit status.
            if not result.text:
                raise EngineError(6)
            translated = C.string_at(result.text).decode("utf-8", errors="strict")
            if not translated.strip():
                raise EngineError(6)
            return Translation(translated, result.n_input_tokens, result.n_output_tokens,
                               result.t_first_token_ms, result.t_total_ms)
        finally:
            self.lib.voxnexus_mt_result_free(C.byref(result))

    def cancel(self):
        self.lib.voxnexus_mt_cancel(self.ctx)

    def close(self):
        # The pool must drain every native call before invoking this.
        if self.ctx:
            self.lib.voxnexus_mt_free(self.ctx)
            self.ctx = C.c_void_p()
