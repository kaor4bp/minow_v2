from __future__ import annotations

import ctypes
import json
import os
import platform
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Final, Iterator

from google.protobuf.message import Message

from minow.core.datapipeline.proto import JsonEvalRequest, JsonEvalResult, PredicateSpec, PredicateSupportReport

_STATUS_OK: Final = 0
_LIB_CACHE_LOCK = threading.Lock()
_LIB_CACHE_KEY: str | None = None
_LIB_CACHE_VALUE: RustDataPipelineLib | None = None


class RustDataPipelineError(RuntimeError):
    pass


class _RustSessionHandle:
    def __init__(self, lib: 'RustDataPipelineLib', session_id: int) -> None:
        self._lib = lib
        self._session_id = session_id
        self._closed = False

    def push_chunk(self, chunk: bytes, *, is_last: bool, wait_timeout_ms: int) -> int:
        ptr = ctypes.c_char_p(chunk)
        return int(
            self._lib._push_chunk(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(chunk)),
                ctypes.c_uint8(1 if is_last else 0),
                ctypes.c_uint32(wait_timeout_ms),
            )
        )

    def finish(self) -> int:
        return int(self._lib._finish(ctypes.c_uint64(self._session_id)))

    def eval_proto(self, spec: JsonEvalRequest) -> int:
        return self.eval_proto_bytes(spec.SerializeToString())

    def eval_proto_bytes(self, payload: bytes) -> int:
        ptr = ctypes.c_char_p(payload)
        return int(
            self._lib._eval_proto(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(payload)),
            )
        )

    def result(self) -> dict[str, object]:
        return self._read_json_payload(self._lib._result_len, self._lib._result_copy, 'result')

    def eval_proto_result(self) -> JsonEvalResult:
        return self._read_proto_payload(
            self._lib._eval_proto_result_len,
            self._lib._eval_proto_result_copy,
            JsonEvalResult,
            'eval_proto_result',
        )

    def copy_in_memory(self, *, size: int) -> bytes:
        if size <= 0:
            return b''
        buf = (ctypes.c_ubyte * size)()
        copied = int(
            self._lib._copy_in_memory(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(buf, ctypes.c_void_p),
                ctypes.c_size_t(size),
            )
        )
        if copied < 0:
            needed = abs(copied)
            raise RustDataPipelineError(f'rust in-memory buffer too small: required={needed} provided={size}')
        return bytes(buf[:copied])

    def copy_mutated(self, *, size: int) -> bytes:
        if size <= 0:
            return b''
        buf = (ctypes.c_ubyte * size)()
        copied = int(
            self._lib._mutated_copy(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(buf, ctypes.c_void_p),
                ctypes.c_size_t(size),
            )
        )
        if copied < 0:
            needed = abs(copied)
            raise RustDataPipelineError(f'rust mutated buffer too small: required={needed} provided={size}')
        return bytes(buf[:copied])

    def mutated_len(self) -> int:
        length = int(self._lib._mutated_len(ctypes.c_uint64(self._session_id)))
        if length < 0:
            raise RustDataPipelineError('failed to read rust mutated length')
        return length

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        _ = int(self._lib._remove_session(ctypes.c_uint64(self._session_id)))

    def _read_json_payload(
        self,
        len_fn: ctypes._CFuncPtr,
        copy_fn: ctypes._CFuncPtr,
        label: str,
    ) -> dict[str, object]:
        length = int(len_fn(ctypes.c_uint64(self._session_id)))
        if length < 0:
            raise RustDataPipelineError(f'failed to read rust datapipeline {label} length')
        if length == 0:
            return {}

        buf = (ctypes.c_ubyte * length)()
        copied = int(
            copy_fn(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(buf, ctypes.c_void_p),
                ctypes.c_size_t(length),
            )
        )
        if copied < 0:
            needed = abs(copied)
            raise RustDataPipelineError(f'rust {label} buffer too small: required={needed} provided={length}')

        payload = bytes(buf[:copied]).decode('utf-8')
        parsed = json.loads(payload)
        if not isinstance(parsed, dict):
            raise RustDataPipelineError(f'rust datapipeline returned non-object {label} payload')
        return parsed

    def _read_proto_payload(
        self,
        len_fn: ctypes._CFuncPtr,
        copy_fn: ctypes._CFuncPtr,
        proto_cls: type[Message],
        label: str,
    ) -> Message:
        length = int(len_fn(ctypes.c_uint64(self._session_id)))
        if length < 0:
            raise RustDataPipelineError(f'failed to read rust datapipeline {label} length')
        if length == 0:
            return proto_cls()

        buf = (ctypes.c_ubyte * length)()
        copied = int(
            copy_fn(
                ctypes.c_uint64(self._session_id),
                ctypes.cast(buf, ctypes.c_void_p),
                ctypes.c_size_t(length),
            )
        )
        if copied < 0:
            needed = abs(copied)
            raise RustDataPipelineError(f'rust {label} buffer too small: required={needed} provided={length}')

        message: Message = proto_cls()
        message.ParseFromString(bytes(buf[:copied]))
        return message


class RustDataPipelineLib:
    def __init__(self, lib: ctypes.CDLL) -> None:
        self._lib = lib

        self._create_session = lib.minow_dp_create_session
        self._create_session.argtypes = [
            ctypes.c_size_t,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
        ]
        self._create_session.restype = ctypes.c_uint64

        self._push_chunk = lib.minow_dp_push_chunk
        self._push_chunk.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint8, ctypes.c_uint32]
        self._push_chunk.restype = ctypes.c_int32

        self._finish = lib.minow_dp_finish
        self._finish.argtypes = [ctypes.c_uint64]
        self._finish.restype = ctypes.c_int32

        self._result_len = lib.minow_dp_result_len
        self._result_len.argtypes = [ctypes.c_uint64]
        self._result_len.restype = ctypes.c_ssize_t

        self._result_copy = lib.minow_dp_result_copy
        self._result_copy.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
        self._result_copy.restype = ctypes.c_ssize_t

        self._eval_proto = lib.minow_dp_eval_proto
        self._eval_proto.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
        self._eval_proto.restype = ctypes.c_int32

        self._eval_proto_result_len = lib.minow_dp_eval_proto_result_len
        self._eval_proto_result_len.argtypes = [ctypes.c_uint64]
        self._eval_proto_result_len.restype = ctypes.c_ssize_t

        self._eval_proto_result_copy = lib.minow_dp_eval_proto_result_copy
        self._eval_proto_result_copy.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
        self._eval_proto_result_copy.restype = ctypes.c_ssize_t

        self._mutated_len = lib.minow_dp_mutated_len
        self._mutated_len.argtypes = [ctypes.c_uint64]
        self._mutated_len.restype = ctypes.c_ssize_t

        self._mutated_copy = lib.minow_dp_mutated_copy
        self._mutated_copy.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
        self._mutated_copy.restype = ctypes.c_ssize_t

        self._copy_in_memory = lib.minow_dp_copy_in_memory
        self._copy_in_memory.argtypes = [ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
        self._copy_in_memory.restype = ctypes.c_ssize_t

        self._remove_session = lib.minow_dp_remove_session
        self._remove_session.argtypes = [ctypes.c_uint64]
        self._remove_session.restype = ctypes.c_int32

        self._test_predicate_proto = lib.minow_dp_test_predicate_proto
        self._test_predicate_proto.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
        self._test_predicate_proto.restype = ctypes.c_ssize_t

    @contextmanager
    def open_session(
        self,
        *,
        spool_memory_limit: int,
        max_body_bytes: int,
        temp_dir: str | None,
        content_encoding: str | None,
        content_type: str | None,
    ) -> Iterator[_RustSessionHandle]:
        temp_dir_bytes = (temp_dir or '').encode('utf-8')
        content_encoding_bytes = (content_encoding or '').encode('utf-8')
        content_type_bytes = (content_type or '').encode('utf-8')
        temp_dir_ptr = ctypes.c_char_p(temp_dir_bytes)
        content_encoding_ptr = ctypes.c_char_p(content_encoding_bytes)
        content_type_ptr = ctypes.c_char_p(content_type_bytes)
        session_id = int(
            self._create_session(
                ctypes.c_size_t(spool_memory_limit),
                ctypes.c_uint64(max_body_bytes),
                ctypes.cast(temp_dir_ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(temp_dir_bytes)),
                ctypes.cast(content_encoding_ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(content_encoding_bytes)),
                ctypes.cast(content_type_ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(content_type_bytes)),
            )
        )
        if session_id <= 0:
            raise RustDataPipelineError('failed to create rust datapipeline session')
        session = _RustSessionHandle(self, session_id)
        try:
            yield session
        finally:
            session.close()

    def test_predicate_proto(self, spec: PredicateSpec) -> PredicateSupportReport:
        payload = spec.SerializeToString()
        ptr = ctypes.c_char_p(payload)
        required = int(
            self._test_predicate_proto(
                ctypes.cast(ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(payload)),
                ctypes.c_void_p(),
                ctypes.c_size_t(0),
            )
        )
        if required < 0:
            required = abs(required)
        if required == 0:
            return PredicateSupportReport()
        buf = (ctypes.c_ubyte * required)()
        copied = int(
            self._test_predicate_proto(
                ctypes.cast(ptr, ctypes.c_void_p),
                ctypes.c_size_t(len(payload)),
                ctypes.cast(buf, ctypes.c_void_p),
                ctypes.c_size_t(required),
            )
        )
        if copied < 0:
            needed = abs(copied)
            raise RustDataPipelineError(
                f'rust test_predicate_proto buffer too small: required={needed} provided={required}'
            )
        report = PredicateSupportReport()
        report.ParseFromString(bytes(buf[:copied]))
        return report


def get_rust_datapipeline_lib() -> RustDataPipelineLib | None:
    explicit = os.getenv('MINOW_DATAPIPELINE_RUST_LIB') or ''
    cache_key = explicit

    global _LIB_CACHE_KEY
    global _LIB_CACHE_VALUE
    with _LIB_CACHE_LOCK:
        if _LIB_CACHE_KEY == cache_key:
            return _LIB_CACHE_VALUE

        loaded: RustDataPipelineLib | None = None
        for candidate in _library_candidates():
            try:
                loaded = RustDataPipelineLib(ctypes.CDLL(str(candidate)))
                break
            except Exception:
                continue

        _LIB_CACHE_KEY = cache_key
        _LIB_CACHE_VALUE = loaded
        return loaded


def is_status_ok(status: int) -> bool:
    return status == _STATUS_OK


def _library_candidates() -> list[Path]:
    explicit = os.getenv('MINOW_DATAPIPELINE_RUST_LIB')
    out: list[Path] = []
    if explicit:
        out.append(Path(explicit).expanduser())

    root = Path(__file__).resolve().parents[4]
    lib_name = _platform_library_name()
    out.append(root / 'rust' / 'minow_rust_datapipeline' / 'target' / 'release' / lib_name)
    out.append(root / 'target' / 'release' / lib_name)
    return out


def _platform_library_name() -> str:
    if os.name == 'nt':
        return 'minow_rust_datapipeline.dll'
    if platform.system().lower() == 'darwin':
        return 'libminow_rust_datapipeline.dylib'
    return 'libminow_rust_datapipeline.so'
