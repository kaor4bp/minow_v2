use std::io::Read;

use encoding_rs::Encoding;
use serde_json::Value;
use struson::reader::json_path::JsonPathPiece;
use struson::reader::simple::{SimpleJsonReader, ValueReader};
use struson::reader::ReaderError;

use super::logic::{eval_json_logic_bool, resolve_path_values_json_pointer, split_json_pointer};
use super::spec::{GroupItem, GroupSpec, PredicateSpec};

#[derive(Debug)]
struct StreamingRuleEvalError(String);

impl std::fmt::Display for StreamingRuleEvalError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.0.as_str())
    }
}

impl std::error::Error for StreamingRuleEvalError {}

enum StreamingPredicateEvalError {
    NoMatch,
    Fatal(String),
    Rule(String),
}

pub(crate) fn parse_json_payload(payload: &[u8], content_type: Option<&str>) -> Result<Value, String> {
    if let Some(charset) = extract_charset(content_type) {
        let lowered = charset.to_ascii_lowercase();
        if lowered == "utf-8" || lowered == "utf8" {
            return serde_json::from_slice(payload).map_err(|err| format!("json parse failed: {err}"));
        }

        let encoding = Encoding::for_label(lowered.as_bytes())
            .ok_or_else(|| format!("unsupported charset: {charset}"))?;
        let (decoded, _, had_errors) = encoding.decode(payload);
        if had_errors {
            return Err(format!("charset decode failed for charset={charset}"));
        }
        return serde_json::from_str(decoded.as_ref()).map_err(|err| format!("json parse failed: {err}"));
    }

    serde_json::from_slice(payload).map_err(|err| format!("json parse failed: {err}"))
}

pub(crate) fn extract_charset(content_type: Option<&str>) -> Option<&str> {
    let source = content_type?;
    for part in source.split(';') {
        let trimmed = part.trim();
        let bytes = trimmed.as_bytes();
        if bytes.len() >= 8
            && bytes[..7].eq_ignore_ascii_case(b"charset")
            && bytes[7] == b'='
        {
            let value = trimmed[8..].trim().trim_matches('"');
            if !value.is_empty() {
                return Some(value);
            }
        }
    }
    None
}

pub(crate) fn evaluate_group(root: &Value, group: &GroupSpec) -> Result<bool, String> {
    let is_all = if group.mode.eq_ignore_ascii_case("all") {
        true
    } else if group.mode.eq_ignore_ascii_case("any") {
        false
    } else {
        return Err(format!("unsupported group mode: {}", group.mode));
    };
    for item in &group.items {
        let value = match item {
            GroupItem::Predicate(predicate) => evaluate_predicate(root, predicate)?,
            GroupItem::Group(nested) => evaluate_group(root, nested)?,
        };
        if is_all && !value {
            return Ok(false);
        }
        if !is_all && value {
            return Ok(true);
        }
    }

    Ok(is_all)
}

fn evaluate_predicate(root: &Value, predicate: &PredicateSpec) -> Result<bool, String> {
    if !predicate.kind.eq_ignore_ascii_case("json") {
        return Err(format!("unsupported predicate kind: {}", predicate.kind));
    }
    if !predicate.path_engine.eq_ignore_ascii_case("JSONPointer") {
        return Err(format!("unsupported path_engine: {}", predicate.path_engine));
    }
    if !predicate.rule_engine.eq_ignore_ascii_case("JsonLogic") {
        return Err(format!("unsupported rule_engine: {}", predicate.rule_engine));
    }

    let values = resolve_path_values_json_pointer(root, predicate.path.as_deref())?;
    if values.is_empty() {
        return Ok(false);
    }

    for value in values {
        if eval_json_logic_bool(&predicate.rule, value)? {
            return Ok(true);
        }
    }

    Ok(false)
}

pub(crate) fn is_group_streaming_safe(group: &GroupSpec) -> bool {
    if !group.mode.eq_ignore_ascii_case("all") && !group.mode.eq_ignore_ascii_case("any") {
        return false;
    }
    group.items.iter().all(|item| match item {
        GroupItem::Predicate(predicate) => is_predicate_streaming_safe(predicate),
        GroupItem::Group(nested) => is_group_streaming_safe(nested),
    })
}

fn is_predicate_streaming_safe(predicate: &PredicateSpec) -> bool {
    if !predicate.kind.eq_ignore_ascii_case("json") {
        return false;
    }
    if !predicate.path_engine.eq_ignore_ascii_case("JSONPointer") {
        return false;
    }
    if !predicate.rule_engine.eq_ignore_ascii_case("JsonLogic") {
        return false;
    }
    let Some(path) = predicate.path.as_deref() else {
        return false;
    };
    if path.is_empty() || !path.starts_with('/') {
        return false;
    }
    !path.contains('*')
}

pub(crate) fn parse_streaming_json_pointer_path(path: Option<&str>) -> Result<Vec<JsonPathPiece>, String> {
    let Some(path_value) = path else {
        return Err("streaming json matcher requires explicit JSONPointer path".to_owned());
    };
    if path_value.is_empty() {
        return Err("streaming json matcher requires non-empty JSONPointer path".to_owned());
    }
    if !path_value.starts_with('/') {
        return Err(format!("invalid JSONPointer path: {path_value}"));
    }
    let segments = split_json_pointer(path_value);
    if segments.iter().any(|segment| segment == "*") {
        return Err("streaming json matcher does not support wildcard JSONPointer segments".to_owned());
    }

    let mut path_out: Vec<JsonPathPiece> = Vec::with_capacity(segments.len());
    for segment in segments {
        if let Ok(index) = segment.parse::<u32>() {
            path_out.push(JsonPathPiece::ArrayItem(index));
        } else if segment.parse::<u64>().is_ok() {
            return Err(format!("array index is too large for streaming matcher: {segment}"));
        } else {
            path_out.push(JsonPathPiece::ObjectMember(segment));
        }
    }
    Ok(path_out)
}

pub(crate) fn evaluate_predicate_streaming_with_reader<R: Read>(
    reader: R,
    path: &[JsonPathPiece],
    rule: &Value,
) -> Result<bool, String> {
    let json_reader = SimpleJsonReader::new(reader);
    let mut matched = false;
    let result = json_reader.read_seeked(path, |value_reader| {
        let value: Value = value_reader
            .read_deserialize()
            .map_err(|err| Box::new(err) as Box<dyn std::error::Error>)?;
        let is_match = eval_json_logic_bool(rule, &value)
            .map_err(|err| Box::new(StreamingRuleEvalError(err)) as Box<dyn std::error::Error>)?;
        matched = is_match;
        Ok(())
    });

    match result {
        Ok(_) => Ok(matched),
        Err(err) => match classify_streaming_predicate_error(err) {
            StreamingPredicateEvalError::NoMatch => Ok(false),
            StreamingPredicateEvalError::Fatal(message) => Err(message),
            StreamingPredicateEvalError::Rule(message) => Err(message),
        },
    }
}

fn classify_streaming_predicate_error(err: Box<dyn std::error::Error>) -> StreamingPredicateEvalError {
    if let Some(rule_err) = err.downcast_ref::<StreamingRuleEvalError>() {
        return StreamingPredicateEvalError::Rule(rule_err.0.clone());
    }

    if let Some(reader_err) = err.downcast_ref::<ReaderError>() {
        return match reader_err {
            ReaderError::UnexpectedValueType { .. } | ReaderError::UnexpectedStructure { .. } => {
                StreamingPredicateEvalError::NoMatch
            }
            ReaderError::SyntaxError(_)
            | ReaderError::MaxNestingDepthExceeded { .. }
            | ReaderError::UnsupportedNumberValue { .. }
            | ReaderError::IoError { .. } => {
                StreamingPredicateEvalError::Fatal(format!("json stream parse failed: {reader_err}"))
            }
            _ => StreamingPredicateEvalError::Fatal(format!("json stream parse failed: {reader_err}")),
        };
    }

    StreamingPredicateEvalError::Fatal(format!("json stream evaluation failed: {err}"))
}
