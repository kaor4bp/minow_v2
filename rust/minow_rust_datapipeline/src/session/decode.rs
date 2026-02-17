use std::io::Write;

use crate::status::{STATUS_BODY_TOO_LARGE, STATUS_CLOSED, STATUS_IO_ERROR, STATUS_OK};
use crate::transport::TransportDecoder;

use super::Session;

impl Session {
    pub(crate) fn push_chunk(&mut self, session_id: u64, chunk: &[u8], is_last: bool) -> i32 {
        if self.closed {
            return STATUS_CLOSED;
        }

        let is_identity = matches!(self.transport_decoder, TransportDecoder::Identity);
        let append_result = if is_identity {
            self.append_output(session_id, chunk)
        } else {
            let decoded = match self.decode_chunk_streaming(chunk) {
                Ok(value) => value,
                Err(err) => {
                    self.mark_error("decompression_error", err);
                    return STATUS_IO_ERROR;
                }
            };
            self.append_output(session_id, &decoded)
        };

        if let Err(err) = append_result {
            let code = if err.contains("body size limit exceeded") {
                "body_too_large"
            } else {
                "spool_io_error"
            };
            self.mark_error(code, err);
            return if code == "body_too_large" {
                STATUS_BODY_TOO_LARGE
            } else {
                STATUS_IO_ERROR
            };
        }

        if is_last {
            return self.finish_with_session_id(session_id);
        }

        STATUS_OK
    }

    pub(crate) fn finish_with_session_id(&mut self, session_id: u64) -> i32 {
        if self.closed {
            return if self.is_error() { STATUS_IO_ERROR } else { STATUS_OK };
        }

        let is_identity = matches!(self.transport_decoder, TransportDecoder::Identity);
        if !is_identity {
            let decoded_tail = match self.decode_finish_streaming() {
                Ok(value) => value,
                Err(err) => {
                    self.mark_error("decompression_error", err);
                    return STATUS_IO_ERROR;
                }
            };

            if let Err(err) = self.append_output(session_id, &decoded_tail) {
                let code = if err.contains("body size limit exceeded") {
                    "body_too_large"
                } else {
                    "spool_io_error"
                };
                self.mark_error(code, err);
                return if code == "body_too_large" {
                    STATUS_BODY_TOO_LARGE
                } else {
                    STATUS_IO_ERROR
                };
            }
        }

        if let Some(file) = self.file.as_mut() {
            if let Err(err) = file.flush() {
                let message = match &self.file_path {
                    Some(path) => format!("failed to flush spool file {}: {err}", path.display()),
                    None => format!("failed to flush spool file: {err}"),
                };
                self.mark_error("spool_io_error", message);
                return STATUS_IO_ERROR;
            }
        }
        self.file = None;
        self.closed = true;

        STATUS_OK
    }

    fn decode_chunk_streaming(&mut self, chunk: &[u8]) -> Result<Vec<u8>, String> {
        match &mut self.transport_decoder {
            TransportDecoder::Identity => Ok(chunk.to_vec()),
            TransportDecoder::Gzip(decoder) => {
                decoder
                    .write_all(chunk)
                    .map_err(|err| format!("gzip decode failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            TransportDecoder::Deflate(decoder) => decoder.push_chunk(chunk),
            TransportDecoder::Brotli(decoder) => {
                decoder
                    .write_all(chunk)
                    .map_err(|err| format!("brotli decode failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            TransportDecoder::Unsupported(message) => Err(message.clone()),
        }
    }

    fn decode_finish_streaming(&mut self) -> Result<Vec<u8>, String> {
        match &mut self.transport_decoder {
            TransportDecoder::Identity => Ok(Vec::new()),
            TransportDecoder::Gzip(decoder) => {
                decoder
                    .try_finish()
                    .map_err(|err| format!("gzip finish failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            TransportDecoder::Deflate(decoder) => decoder.finish(),
            TransportDecoder::Brotli(decoder) => {
                decoder
                    .flush()
                    .map_err(|err| format!("brotli finish failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            TransportDecoder::Unsupported(message) => Err(message.clone()),
        }
    }
}
