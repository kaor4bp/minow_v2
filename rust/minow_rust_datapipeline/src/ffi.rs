use std::path::PathBuf;

use prost::Message;

use crate::json_eval::{build_predicate_support_report, json_eval_error_payload, proto_eval_request_to_spec, JsonEvalSpec};
use crate::session::Session;
use crate::status::{STATUS_INVALID_INPUT, STATUS_JSON_EVAL_ERROR, STATUS_NOT_FOUND, STATUS_OK};
use crate::proto;

fn read_bytes<'a>(ptr: *const u8, len: usize) -> Option<&'a [u8]> {
    if len == 0 {
        return Some(&[]);
    }
    if ptr.is_null() {
        return None;
    }
    Some(unsafe { std::slice::from_raw_parts(ptr, len) })
}

fn read_string(ptr: *const u8, len: usize) -> Option<String> {
    let bytes = read_bytes(ptr, len)?;
    if bytes.is_empty() {
        return Some(String::new());
    }
    std::str::from_utf8(bytes).ok().map(|value| value.to_owned())
}

fn write_bytes(ptr: *mut u8, cap: usize, data: &[u8]) -> isize {
    if data.len() > cap {
        return -(data.len() as isize);
    }
    if data.is_empty() {
        return 0;
    }
    if ptr.is_null() {
        return -(data.len() as isize);
    }
    unsafe {
        std::ptr::copy_nonoverlapping(data.as_ptr(), ptr, data.len());
    }
    data.len() as isize
}

fn session_mut<'a>(session_id: u64) -> Option<&'a mut Session> {
    if session_id == 0 {
        return None;
    }
    let ptr = session_id as *mut Session;
    if ptr.is_null() {
        return None;
    }
    unsafe { ptr.as_mut() }
}

fn session_ref<'a>(session_id: u64) -> Option<&'a Session> {
    if session_id == 0 {
        return None;
    }
    let ptr = session_id as *const Session;
    if ptr.is_null() {
        return None;
    }
    unsafe { ptr.as_ref() }
}

#[no_mangle]
pub extern "C" fn minow_dp_create_session(
    spool_memory_limit: usize,
    max_body_bytes: u64,
    temp_dir_ptr: *const u8,
    temp_dir_len: usize,
    content_encoding_ptr: *const u8,
    content_encoding_len: usize,
    content_type_ptr: *const u8,
    content_type_len: usize,
) -> u64 {
    let temp_dir = if let Some(value) = read_string(temp_dir_ptr, temp_dir_len) {
        if value.is_empty() {
            std::env::temp_dir()
        } else {
            PathBuf::from(value)
        }
    } else {
        return 0;
    };

    let content_encoding = read_string(content_encoding_ptr, content_encoding_len)
        .map(|value| value.trim().to_owned())
        .filter(|value| !value.is_empty());

    let content_type = read_string(content_type_ptr, content_type_len)
        .map(|value| value.trim().to_owned())
        .filter(|value| !value.is_empty());

    let session = Box::new(Session::new(
        spool_memory_limit,
        max_body_bytes,
        temp_dir,
        content_encoding,
        content_type,
    ));
    Box::into_raw(session) as u64
}

#[no_mangle]
pub extern "C" fn minow_dp_push_chunk(
    session_id: u64,
    chunk_ptr: *const u8,
    chunk_len: usize,
    is_last: u8,
    _wait_timeout_ms: u32,
) -> i32 {
    let chunk = match read_bytes(chunk_ptr, chunk_len) {
        Some(v) => v,
        None => return STATUS_INVALID_INPUT,
    };

    let session = match session_mut(session_id) {
        Some(value) => value,
        None => return STATUS_NOT_FOUND,
    };
    session.push_chunk(session_id, chunk, is_last != 0)
}

#[no_mangle]
pub extern "C" fn minow_dp_finish(session_id: u64) -> i32 {
    let session = match session_mut(session_id) {
        Some(value) => value,
        None => return STATUS_NOT_FOUND,
    };
    session.finish_with_session_id(session_id)
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_json(session_id: u64, spec_ptr: *const u8, spec_len: usize) -> i32 {
    let spec_bytes = match read_bytes(spec_ptr, spec_len) {
        Some(v) => v,
        None => return STATUS_INVALID_INPUT,
    };

    let spec: JsonEvalSpec = match serde_json::from_slice(spec_bytes) {
        Ok(v) => v,
        Err(err) => {
            if let Some(session) = session_mut(session_id) {
                let payload = json_eval_error_payload("spec_parse_error", &format!("{err}"));
                session.set_eval_payload(&payload);
            }
            return STATUS_JSON_EVAL_ERROR;
        }
    };

    let session = match session_mut(session_id) {
        Some(value) => value,
        None => return STATUS_NOT_FOUND,
    };
    session.eval_json(spec)
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_proto(session_id: u64, spec_ptr: *const u8, spec_len: usize) -> i32 {
    let spec_bytes = match read_bytes(spec_ptr, spec_len) {
        Some(v) => v,
        None => return STATUS_INVALID_INPUT,
    };

    let request = match proto::JsonEvalRequest::decode(spec_bytes) {
        Ok(v) => v,
        Err(err) => {
            if let Some(session) = session_mut(session_id) {
                let payload = json_eval_error_payload("spec_parse_error", &format!("{err}"));
                session.set_eval_payload(&payload);
            }
            return STATUS_JSON_EVAL_ERROR;
        }
    };

    let spec = proto_eval_request_to_spec(request);
    let session = match session_mut(session_id) {
        Some(value) => value,
        None => return STATUS_NOT_FOUND,
    };
    session.eval_json(spec)
}

#[no_mangle]
pub extern "C" fn minow_dp_result_len(session_id: u64) -> isize {
    match session_ref(session_id) {
        Some(session) => session.result_json().as_bytes().len() as isize,
        None => -1,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_result_copy(session_id: u64, out_ptr: *mut u8, out_cap: usize) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    let payload = session.result_json();
    write_bytes(out_ptr, out_cap, payload.as_bytes())
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_result_len(session_id: u64) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.eval_json_payload() {
        Some(payload) => payload.as_bytes().len() as isize,
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_result_copy(session_id: u64, out_ptr: *mut u8, out_cap: usize) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.eval_json_payload() {
        Some(payload) => write_bytes(out_ptr, out_cap, payload.as_bytes()),
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_proto_result_len(session_id: u64) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.eval_proto_payload() {
        Some(payload) => payload.len() as isize,
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_eval_proto_result_copy(session_id: u64, out_ptr: *mut u8, out_cap: usize) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.eval_proto_payload() {
        Some(payload) => write_bytes(out_ptr, out_cap, payload),
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_test_predicate_proto(
    spec_ptr: *const u8,
    spec_len: usize,
    out_ptr: *mut u8,
    out_cap: usize,
) -> isize {
    let spec_bytes = match read_bytes(spec_ptr, spec_len) {
        Some(v) => v,
        None => return -1,
    };

    let report = match proto::PredicateSpec::decode(spec_bytes) {
        Ok(v) => build_predicate_support_report(&v),
        Err(err) => proto::PredicateSupportReport {
            supported: false,
            streaming_safe: false,
            requires_materialize: false,
            error_code: "spec_parse_error".to_owned(),
            error_message: format!("{err}"),
        },
    };

    let payload = report.encode_to_vec();
    write_bytes(out_ptr, out_cap, &payload)
}

#[no_mangle]
pub extern "C" fn minow_dp_mutated_len(session_id: u64) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.mutated_payload() {
        Some(payload) => payload.len() as isize,
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_mutated_copy(session_id: u64, out_ptr: *mut u8, out_cap: usize) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    match session.mutated_payload() {
        Some(payload) => write_bytes(out_ptr, out_cap, payload),
        None => 0,
    }
}

#[no_mangle]
pub extern "C" fn minow_dp_copy_in_memory(session_id: u64, out_ptr: *mut u8, out_cap: usize) -> isize {
    let session = match session_ref(session_id) {
        Some(value) => value,
        None => return -1,
    };
    write_bytes(out_ptr, out_cap, session.in_memory())
}

#[no_mangle]
pub extern "C" fn minow_dp_remove_session(session_id: u64) -> i32 {
    if session_id == 0 {
        return STATUS_NOT_FOUND;
    }
    let ptr = session_id as *mut Session;
    if ptr.is_null() {
        return STATUS_NOT_FOUND;
    }
    let _session = unsafe { Box::from_raw(ptr) };
    STATUS_OK
}
