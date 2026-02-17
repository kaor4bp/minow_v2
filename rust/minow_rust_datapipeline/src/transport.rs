use std::io::Write;

use brotli::{CompressorWriter as BrotliCompressorWriter, DecompressorWriter as BrotliDecompressorWriter};
use flate2::write::{
    DeflateDecoder as WriteDeflateDecoder, GzDecoder as WriteGzDecoder, GzEncoder, ZlibDecoder as WriteZlibDecoder,
    ZlibEncoder,
};
use flate2::Compression;

const DEFLATE_FALLBACK_PROBE_LIMIT_BYTES: usize = 16 * 1024;
const BROTLI_STREAM_BUFFER_SIZE: usize = 64 * 1024;
const BROTLI_COMPRESSION_QUALITY: u32 = 5;
const BROTLI_COMPRESSION_LGWIN: u32 = 22;

pub(crate) enum TransportDecoder {
    Identity,
    Gzip(WriteGzDecoder<Vec<u8>>),
    Deflate(DeflateStreamDecoder),
    Brotli(BrotliDecompressorWriter<Vec<u8>>),
    Unsupported(String),
}

#[derive(Debug)]
pub(crate) enum DeflateStreamDecoder {
    Zlib {
        decoder: WriteZlibDecoder<Vec<u8>>,
        probe: Vec<u8>,
        produced_output: bool,
        allow_raw_fallback: bool,
    },
    Raw(WriteDeflateDecoder<Vec<u8>>),
}

pub(crate) fn build_transport_decoder(content_encoding: Option<&str>) -> TransportDecoder {
    let encoding = content_encoding
        .map(|value| value.trim().to_ascii_lowercase())
        .unwrap_or_default();
    if encoding.is_empty() || encoding == "identity" {
        return TransportDecoder::Identity;
    }
    if encoding == "gzip" || encoding == "x-gzip" {
        return TransportDecoder::Gzip(WriteGzDecoder::new(Vec::new()));
    }
    if encoding == "deflate" {
        return TransportDecoder::Deflate(DeflateStreamDecoder::new());
    }
    if encoding == "br" {
        return TransportDecoder::Brotli(BrotliDecompressorWriter::new(
            Vec::new(),
            BROTLI_STREAM_BUFFER_SIZE,
        ));
    }
    TransportDecoder::Unsupported(format!("unsupported content-encoding: {encoding}"))
}

impl DeflateStreamDecoder {
    pub(crate) fn new() -> Self {
        Self::Zlib {
            decoder: WriteZlibDecoder::new(Vec::new()),
            probe: Vec::with_capacity(DEFLATE_FALLBACK_PROBE_LIMIT_BYTES),
            produced_output: false,
            allow_raw_fallback: true,
        }
    }

    pub(crate) fn push_chunk(&mut self, chunk: &[u8]) -> Result<Vec<u8>, String> {
        match self {
            DeflateStreamDecoder::Raw(decoder) => {
                decoder
                    .write_all(chunk)
                    .map_err(|err| format!("deflate(raw) decode failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            DeflateStreamDecoder::Zlib {
                decoder,
                probe,
                produced_output,
                allow_raw_fallback,
            } => {
                if *allow_raw_fallback && !*produced_output {
                    probe.extend_from_slice(chunk);
                    if probe.len() > DEFLATE_FALLBACK_PROBE_LIMIT_BYTES {
                        probe.clear();
                        *allow_raw_fallback = false;
                    }
                }

                match decoder.write_all(chunk) {
                    Ok(()) => {
                        let out = std::mem::take(decoder.get_mut());
                        if !out.is_empty() {
                            *produced_output = true;
                            probe.clear();
                            *allow_raw_fallback = false;
                        }
                        Ok(out)
                    }
                    Err(err) => {
                        if !*allow_raw_fallback || *produced_output {
                            return Err(format!("deflate(zlib) decode failed: {err}"));
                        }
                        let mut raw_decoder = WriteDeflateDecoder::new(Vec::new());
                        raw_decoder
                            .write_all(probe)
                            .map_err(|raw_err| format!("deflate(raw) fallback failed: {raw_err}"))?;
                        let out = std::mem::take(raw_decoder.get_mut());
                        *self = DeflateStreamDecoder::Raw(raw_decoder);
                        Ok(out)
                    }
                }
            }
        }
    }

    pub(crate) fn finish(&mut self) -> Result<Vec<u8>, String> {
        match self {
            DeflateStreamDecoder::Raw(decoder) => {
                decoder
                    .try_finish()
                    .map_err(|err| format!("deflate(raw) finish failed: {err}"))?;
                Ok(std::mem::take(decoder.get_mut()))
            }
            DeflateStreamDecoder::Zlib {
                decoder,
                probe,
                produced_output,
                allow_raw_fallback,
            } => match decoder.try_finish() {
                Ok(()) => Ok(std::mem::take(decoder.get_mut())),
                Err(err) => {
                    if !*allow_raw_fallback || *produced_output {
                        return Err(format!("deflate(zlib) finish failed: {err}"));
                    }
                    let mut raw_decoder = WriteDeflateDecoder::new(Vec::new());
                    raw_decoder
                        .write_all(probe)
                        .map_err(|raw_err| format!("deflate(raw) fallback finish failed: {raw_err}"))?;
                    raw_decoder
                        .try_finish()
                        .map_err(|raw_err| format!("deflate(raw) fallback finish failed: {raw_err}"))?;
                    let out = std::mem::take(raw_decoder.get_mut());
                    *self = DeflateStreamDecoder::Raw(raw_decoder);
                    Ok(out)
                }
            },
        }
    }
}

pub(crate) fn encode_gzip(payload: &[u8]) -> Result<Vec<u8>, String> {
    let mut encoder = GzEncoder::new(Vec::new(), Compression::default());
    encoder
        .write_all(payload)
        .map_err(|err| format!("gzip encode failed: {err}"))?;
    encoder
        .finish()
        .map_err(|err| format!("gzip encode finish failed: {err}"))
}

pub(crate) fn encode_deflate(payload: &[u8]) -> Result<Vec<u8>, String> {
    let mut encoder = ZlibEncoder::new(Vec::new(), Compression::default());
    encoder
        .write_all(payload)
        .map_err(|err| format!("deflate encode failed: {err}"))?;
    encoder
        .finish()
        .map_err(|err| format!("deflate encode finish failed: {err}"))
}

pub(crate) fn encode_brotli(payload: &[u8]) -> Result<Vec<u8>, String> {
    let mut encoder = BrotliCompressorWriter::new(
        Vec::new(),
        BROTLI_STREAM_BUFFER_SIZE,
        BROTLI_COMPRESSION_QUALITY,
        BROTLI_COMPRESSION_LGWIN,
    );
    encoder
        .write_all(payload)
        .map_err(|err| format!("brotli encode failed: {err}"))?;
    encoder
        .flush()
        .map_err(|err| format!("brotli encode finish failed: {err}"))?;
    Ok(encoder.into_inner())
}
