use std::fs::File;
use std::io::{Cursor, Read};

use encoding_rs::Encoding;
use serde_json::Value;

use crate::json_eval::{
    apply_mutation, evaluate_group, evaluate_predicate_streaming_with_reader, extract_charset, is_group_streaming_safe,
    json_eval_error_payload, parse_json_payload, parse_streaming_json_pointer_path, GroupItem, GroupSpec, JsonEvalPayload,
    JsonEvalSpec, PredicateSpec,
};
use crate::status::{STATUS_JSON_EVAL_ERROR, STATUS_OK};
use crate::transport::{encode_brotli, encode_deflate, encode_gzip};

use super::Session;

impl Session {
    fn parse_json_source(&self) -> Result<Value, String> {
        let charset = extract_charset(self.content_type.as_deref()).map(|value| value.to_ascii_lowercase());

        if let Some(path) = &self.file_path {
            if charset.as_deref().is_none() || charset.as_deref() == Some("utf-8") || charset.as_deref() == Some("utf8") {
                let file =
                    File::open(path).map_err(|err| format!("failed to open spool file {}: {err}", path.display()))?;
                return serde_json::from_reader(file).map_err(|err| format!("json parse failed: {err}"));
            }
            let mut file =
                File::open(path).map_err(|err| format!("failed to open spool file {}: {err}", path.display()))?;
            let mut payload = Vec::new();
            file.read_to_end(&mut payload)
                .map_err(|err| format!("failed to read spool file {}: {err}", path.display()))?;
            return parse_json_payload(&payload, self.content_type.as_deref());
        }

        parse_json_payload(&self.in_memory, self.content_type.as_deref())
    }

    fn can_stream_json_source(&self) -> bool {
        match extract_charset(self.content_type.as_deref()) {
            Some(charset) => {
                let lowered = charset.to_ascii_lowercase();
                lowered == "utf-8" || lowered == "utf8"
            }
            None => true,
        }
    }

    fn evaluate_group_streaming(&self, group: &GroupSpec) -> Result<bool, String> {
        let is_all = if group.mode.eq_ignore_ascii_case("all") {
            true
        } else if group.mode.eq_ignore_ascii_case("any") {
            false
        } else {
            return Err(format!("unsupported group mode: {}", group.mode));
        };

        for item in &group.items {
            let value = match item {
                GroupItem::Predicate(predicate) => self.evaluate_predicate_streaming(predicate)?,
                GroupItem::Group(nested) => self.evaluate_group_streaming(nested)?,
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

    fn evaluate_predicate_streaming(&self, predicate: &PredicateSpec) -> Result<bool, String> {
        let path = parse_streaming_json_pointer_path(predicate.path.as_deref())?;

        if let Some(file_path) = &self.file_path {
            let file = File::open(file_path)
                .map_err(|err| format!("failed to open spool file {}: {err}", file_path.display()))?;
            return evaluate_predicate_streaming_with_reader(file, &path, &predicate.rule);
        }

        evaluate_predicate_streaming_with_reader(Cursor::new(self.in_memory.as_slice()), &path, &predicate.rule)
    }

    pub(crate) fn eval_json(&mut self, spec: JsonEvalSpec) -> i32 {
        self.eval_json = None;
        self.eval_proto = None;
        self.mutated_payload = None;

        let JsonEvalSpec { rules, mutation, output } = spec;

        let can_stream = self.can_stream_json_source();
        let mut requires_materialized_root = mutation.is_some();
        let mut matched_rule_ids: Vec<String> = Vec::new();
        let mut rejected_rule_ids: Vec<String> = Vec::new();
        let mut hard_failed_rule_ids: Vec<String> = Vec::new();
        let mut deferred_rule_indices: Vec<usize> = Vec::new();

        for (index, rule) in rules.iter().enumerate() {
            let streaming_safe_rule = can_stream && is_group_streaming_safe(&rule.group);

            if streaming_safe_rule {
                match self.evaluate_group_streaming(&rule.group) {
                    Ok(true) => matched_rule_ids.push(rule.rule_id.clone()),
                    Ok(false) => rejected_rule_ids.push(rule.rule_id.clone()),
                    Err(_) => hard_failed_rule_ids.push(rule.rule_id.clone()),
                }
                continue;
            }

            if !rule.allow_materialize {
                hard_failed_rule_ids.push(rule.rule_id.clone());
                continue;
            }

            requires_materialized_root = true;
            deferred_rule_indices.push(index);
        }

        let mut root: Option<Value> = None;
        if requires_materialized_root {
            let parsed = match self.parse_json_source() {
                Ok(value) => value,
                Err(err) => {
                    let payload = json_eval_error_payload("parse_error", &err);
                    self.set_eval_payload(&payload);
                    return STATUS_JSON_EVAL_ERROR;
                }
            };
            root = Some(parsed);
        }

        if let Some(parsed_root) = root.as_ref() {
            for rule_index in deferred_rule_indices {
                let rule = &rules[rule_index];
                match evaluate_group(parsed_root, &rule.group) {
                    Ok(true) => matched_rule_ids.push(rule.rule_id.clone()),
                    Ok(false) => rejected_rule_ids.push(rule.rule_id.clone()),
                    Err(_) => hard_failed_rule_ids.push(rule.rule_id.clone()),
                }
            }
        }

        let mut mutated = false;
        let mut mutated_bytes_len = 0usize;

        if let Some(mutation) = mutation {
            let Some(mut root_value) = root else {
                let payload = json_eval_error_payload("parse_error", "mutation requires materialized json");
                self.set_eval_payload(&payload);
                return STATUS_JSON_EVAL_ERROR;
            };
            if apply_mutation(&mut root_value, &mutation).is_ok() {
                let target_charset = output
                    .as_ref()
                    .and_then(|item| item.charset.as_deref())
                    .or_else(|| extract_charset(self.content_type.as_deref()))
                    .unwrap_or("utf-8")
                    .to_ascii_lowercase();

                let mut bytes = match serde_json::to_vec(&root_value) {
                    Ok(value) => value,
                    Err(err) => {
                        let payload = JsonEvalPayload {
                            matched_rule_ids,
                            rejected_rule_ids,
                            hard_failed_rule_ids: hard_failed_rule_ids.clone(),
                            parse_error: Some(format!("json serialize failed: {err}")),
                            mutated: false,
                            mutated_bytes_len: 0,
                        };
                        self.set_eval_payload(&payload);
                        return STATUS_JSON_EVAL_ERROR;
                    }
                };

                if target_charset != "utf-8" && target_charset != "utf8" {
                    let text = match String::from_utf8(bytes) {
                        Ok(value) => value,
                        Err(err) => {
                            let payload = JsonEvalPayload {
                                matched_rule_ids,
                                rejected_rule_ids,
                                hard_failed_rule_ids: hard_failed_rule_ids.clone(),
                                parse_error: Some(format!("utf-8 conversion failed: {err}")),
                                mutated: false,
                                mutated_bytes_len: 0,
                            };
                            self.set_eval_payload(&payload);
                            return STATUS_JSON_EVAL_ERROR;
                        }
                    };

                    let encoding = match Encoding::for_label(target_charset.as_bytes()) {
                        Some(value) => value,
                        None => {
                            let payload = JsonEvalPayload {
                                matched_rule_ids,
                                rejected_rule_ids,
                                hard_failed_rule_ids: hard_failed_rule_ids.clone(),
                                parse_error: Some(format!("unsupported target charset: {target_charset}")),
                                mutated: false,
                                mutated_bytes_len: 0,
                            };
                            self.set_eval_payload(&payload);
                            return STATUS_JSON_EVAL_ERROR;
                        }
                    };

                    let (encoded, _, _) = encoding.encode(&text);
                    bytes = encoded.into_owned();
                }

                let output_encoding = output
                    .as_ref()
                    .and_then(|item| item.content_encoding.as_deref())
                    .map(|value| value.trim().to_ascii_lowercase());

                if let Some(encoding) = output_encoding {
                    let maybe_compressed = if encoding.is_empty() || encoding == "identity" {
                        Ok(bytes)
                    } else if encoding == "gzip" || encoding == "x-gzip" {
                        encode_gzip(&bytes)
                    } else if encoding == "deflate" {
                        encode_deflate(&bytes)
                    } else if encoding == "br" {
                        encode_brotli(&bytes)
                    } else {
                        Err(format!("unsupported output content-encoding: {encoding}"))
                    };

                    match maybe_compressed {
                        Ok(value) => {
                            bytes = value;
                        }
                        Err(err) => {
                            let payload = JsonEvalPayload {
                                matched_rule_ids,
                                rejected_rule_ids,
                                hard_failed_rule_ids: hard_failed_rule_ids.clone(),
                                parse_error: Some(err),
                                mutated: false,
                                mutated_bytes_len: 0,
                            };
                            self.set_eval_payload(&payload);
                            return STATUS_JSON_EVAL_ERROR;
                        }
                    }
                }

                mutated = true;
                mutated_bytes_len = bytes.len();
                self.mutated_payload = Some(bytes);
            }
        }

        let payload = JsonEvalPayload {
            matched_rule_ids,
            rejected_rule_ids,
            hard_failed_rule_ids,
            parse_error: None,
            mutated,
            mutated_bytes_len,
        };
        self.set_eval_payload(&payload);
        STATUS_OK
    }
}
