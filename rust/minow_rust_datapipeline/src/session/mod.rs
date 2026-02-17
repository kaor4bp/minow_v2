use std::fs::File;
use std::path::PathBuf;

use prost::Message;

use crate::json_eval::{json_eval_payload, json_eval_payload_to_proto, JsonEvalPayload};
use crate::transport::{build_transport_decoder, TransportDecoder};

mod decode;
mod eval;
mod spool;

pub(crate) struct Session {
    total_bytes: u64,
    spool_memory_limit: usize,
    max_body_bytes: u64,
    temp_dir: PathBuf,
    in_memory: Vec<u8>,
    file_path: Option<PathBuf>,
    file: Option<File>,
    closed: bool,
    content_type: Option<String>,
    transport_decoder: TransportDecoder,
    error_code: Option<String>,
    error_message: Option<String>,
    eval_json: Option<String>,
    eval_proto: Option<Vec<u8>>,
    mutated_payload: Option<Vec<u8>>,
}

impl Session {
    pub(crate) fn new(
        spool_memory_limit: usize,
        max_body_bytes: u64,
        temp_dir: PathBuf,
        content_encoding: Option<String>,
        content_type: Option<String>,
    ) -> Self {
        let transport_decoder = build_transport_decoder(content_encoding.as_deref());
        Self {
            total_bytes: 0,
            spool_memory_limit,
            max_body_bytes,
            temp_dir,
            in_memory: Vec::with_capacity(spool_memory_limit.min(256 * 1024)),
            file_path: None,
            file: None,
            closed: false,
            content_type,
            transport_decoder,
            error_code: None,
            error_message: None,
            eval_json: None,
            eval_proto: None,
            mutated_payload: None,
        }
    }

    fn is_error(&self) -> bool {
        self.error_code.is_some()
    }

    fn mark_error(&mut self, code: &str, message: String) {
        self.error_code = Some(code.to_owned());
        self.error_message = Some(message);
        self.closed = true;
    }

    fn status_text(&self) -> &'static str {
        if self.is_error() {
            "error"
        } else if self.closed {
            "finished"
        } else {
            "open"
        }
    }

    pub(crate) fn set_eval_payload(&mut self, payload: &JsonEvalPayload) {
        self.eval_json = Some(json_eval_payload(payload));
        self.eval_proto = Some(json_eval_payload_to_proto(payload).encode_to_vec());
    }

    pub(crate) fn eval_json_payload(&self) -> Option<&str> {
        self.eval_json.as_deref()
    }

    pub(crate) fn eval_proto_payload(&self) -> Option<&[u8]> {
        self.eval_proto.as_deref()
    }

    pub(crate) fn mutated_payload(&self) -> Option<&[u8]> {
        self.mutated_payload.as_deref()
    }

    pub(crate) fn in_memory(&self) -> &[u8] {
        self.in_memory.as_slice()
    }
}
