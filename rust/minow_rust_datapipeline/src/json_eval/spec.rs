use prost_types::Value as ProtoValue;
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};

use crate::proto;

#[derive(Debug, Deserialize)]
pub(crate) struct JsonEvalSpec {
    #[serde(default)]
    pub(crate) rules: Vec<RuleSpec>,
    pub(crate) mutation: Option<JsonMutationSpec>,
    pub(crate) output: Option<JsonOutputSpec>,
}

#[derive(Debug, Deserialize)]
pub(crate) struct RuleSpec {
    pub(crate) rule_id: String,
    #[serde(default = "default_allow_materialize")]
    pub(crate) allow_materialize: bool,
    pub(crate) group: GroupSpec,
}

#[derive(Debug, Deserialize)]
pub(crate) struct GroupSpec {
    pub(crate) mode: String,
    #[serde(default)]
    pub(crate) items: Vec<GroupItem>,
}

#[derive(Debug, Deserialize)]
#[serde(untagged)]
pub(crate) enum GroupItem {
    Predicate(PredicateSpec),
    Group(GroupSpec),
}

#[derive(Debug, Deserialize)]
pub(crate) struct PredicateSpec {
    #[serde(default = "default_kind_json")]
    pub(crate) kind: String,
    #[serde(default = "default_path_engine_json_pointer")]
    pub(crate) path_engine: String,
    pub(crate) path: Option<String>,
    #[serde(default)]
    pub(crate) rule: Value,
    #[serde(default = "default_rule_engine_json_logic")]
    pub(crate) rule_engine: String,
}

#[derive(Debug, Deserialize)]
pub(crate) struct JsonMutationSpec {
    #[serde(default)]
    pub(crate) set: Map<String, Value>,
    #[serde(default)]
    pub(crate) remove: Vec<String>,
}

#[derive(Debug, Deserialize)]
pub(crate) struct JsonOutputSpec {
    pub(crate) charset: Option<String>,
    pub(crate) content_encoding: Option<String>,
}

pub(crate) fn default_allow_materialize() -> bool {
    true
}

fn default_kind_json() -> String {
    "json".to_owned()
}

fn default_path_engine_json_pointer() -> String {
    "JSONPointer".to_owned()
}

fn default_rule_engine_json_logic() -> String {
    "JsonLogic".to_owned()
}

#[derive(Serialize)]
pub(crate) struct JsonEvalPayload {
    pub(crate) matched_rule_ids: Vec<String>,
    pub(crate) rejected_rule_ids: Vec<String>,
    pub(crate) hard_failed_rule_ids: Vec<String>,
    pub(crate) parse_error: Option<String>,
    pub(crate) mutated: bool,
    pub(crate) mutated_bytes_len: usize,
}

pub(crate) fn json_eval_error_payload(code: &str, message: &str) -> JsonEvalPayload {
    JsonEvalPayload {
        matched_rule_ids: Vec::new(),
        rejected_rule_ids: Vec::new(),
        hard_failed_rule_ids: Vec::new(),
        parse_error: Some(format!("{code}: {message}")),
        mutated: false,
        mutated_bytes_len: 0,
    }
}

pub(crate) fn json_eval_payload(payload: &JsonEvalPayload) -> String {
    serde_json::to_string(payload)
        .unwrap_or_else(|_| "{\"parse_error\":\"json_eval_payload_serialize_failed\"}".to_owned())
}

pub(crate) fn json_eval_payload_to_proto(payload: &JsonEvalPayload) -> proto::JsonEvalResult {
    proto::JsonEvalResult {
        matched_rule_ids: payload.matched_rule_ids.clone(),
        rejected_rule_ids: payload.rejected_rule_ids.clone(),
        hard_failed_rule_ids: payload.hard_failed_rule_ids.clone(),
        parse_error: payload.parse_error.clone().unwrap_or_default(),
        mutated: payload.mutated,
        mutated_bytes_len: payload.mutated_bytes_len as u64,
    }
}

fn proto_value_to_json(value: Option<&ProtoValue>) -> Value {
    let Some(value) = value else {
        return Value::Null;
    };
    match &value.kind {
        Some(prost_types::value::Kind::NullValue(_)) => Value::Null,
        Some(prost_types::value::Kind::NumberValue(v)) => {
            serde_json::Number::from_f64(*v).map(Value::Number).unwrap_or(Value::Null)
        }
        Some(prost_types::value::Kind::StringValue(v)) => Value::String(v.clone()),
        Some(prost_types::value::Kind::BoolValue(v)) => Value::Bool(*v),
        Some(prost_types::value::Kind::StructValue(v)) => Value::Object(
            v.fields
                .iter()
                .map(|(key, item)| (key.clone(), proto_value_to_json(Some(item))))
                .collect(),
        ),
        Some(prost_types::value::Kind::ListValue(v)) => {
            Value::Array(v.values.iter().map(|item| proto_value_to_json(Some(item))).collect())
        }
        None => Value::Null,
    }
}

fn group_mode_to_string(mode: i32) -> String {
    match proto::group_spec::Mode::try_from(mode).unwrap_or(proto::group_spec::Mode::Unspecified) {
        proto::group_spec::Mode::All => "all".to_owned(),
        proto::group_spec::Mode::Any => "any".to_owned(),
        proto::group_spec::Mode::Unspecified => "all".to_owned(),
    }
}

fn proto_group_to_spec(group: &proto::GroupSpec) -> GroupSpec {
    GroupSpec {
        mode: group_mode_to_string(group.mode),
        items: group
            .items
            .iter()
            .filter_map(proto_group_item_to_spec)
            .collect(),
    }
}

fn proto_group_item_to_spec(item: &proto::group_spec::Item) -> Option<GroupItem> {
    match &item.node {
        Some(proto::group_spec::item::Node::Predicate(predicate)) => Some(GroupItem::Predicate(PredicateSpec {
            kind: if predicate.kind.is_empty() {
                default_kind_json()
            } else {
                predicate.kind.clone()
            },
            path_engine: if predicate.path_engine.is_empty() {
                default_path_engine_json_pointer()
            } else {
                predicate.path_engine.clone()
            },
            path: if predicate.path.is_empty() {
                None
            } else {
                Some(predicate.path.clone())
            },
            rule: proto_value_to_json(predicate.rule.as_ref()),
            rule_engine: if predicate.rule_engine.is_empty() {
                default_rule_engine_json_logic()
            } else {
                predicate.rule_engine.clone()
            },
        })),
        Some(proto::group_spec::item::Node::Group(group)) => Some(GroupItem::Group(proto_group_to_spec(group))),
        None => None,
    }
}

pub(crate) fn proto_eval_request_to_spec(request: proto::JsonEvalRequest) -> JsonEvalSpec {
    let rules = request
        .rules
        .iter()
        .map(|rule| RuleSpec {
            rule_id: rule.rule_id.clone(),
            allow_materialize: rule.allow_materialize,
            group: rule
                .group
                .as_ref()
                .map(proto_group_to_spec)
                .unwrap_or(GroupSpec {
                    mode: "all".to_owned(),
                    items: Vec::new(),
                }),
        })
        .collect();

    let mutation = request.mutation.map(|item| JsonMutationSpec {
        set: item
            .set
            .iter()
            .map(|(key, value)| (key.clone(), proto_value_to_json(Some(value))))
            .collect::<Map<String, Value>>(),
        remove: item.remove,
    });

    let output = request.output.map(|item| JsonOutputSpec {
        charset: if item.charset.is_empty() { None } else { Some(item.charset) },
        content_encoding: if item.content_encoding.is_empty() {
            None
        } else {
            Some(item.content_encoding)
        },
    });

    JsonEvalSpec { rules, mutation, output }
}

pub(crate) fn build_predicate_support_report(spec: &proto::PredicateSpec) -> proto::PredicateSupportReport {
    let kind = spec.kind.trim().to_ascii_lowercase();
    if kind != "json" {
        return proto::PredicateSupportReport {
            supported: false,
            streaming_safe: false,
            requires_materialize: false,
            error_code: "unsupported_kind".to_owned(),
            error_message: "only kind=json is currently supported".to_owned(),
        };
    }

    let path_engine = spec.path_engine.trim();
    if !path_engine.is_empty() && !path_engine.eq_ignore_ascii_case("JSONPointer") {
        return proto::PredicateSupportReport {
            supported: false,
            streaming_safe: false,
            requires_materialize: false,
            error_code: "unsupported_path_engine".to_owned(),
            error_message: "only path_engine=JSONPointer is currently supported".to_owned(),
        };
    }

    let rule_engine = spec.rule_engine.trim();
    if !rule_engine.is_empty() && !rule_engine.eq_ignore_ascii_case("JsonLogic") {
        return proto::PredicateSupportReport {
            supported: false,
            streaming_safe: false,
            requires_materialize: false,
            error_code: "unsupported_rule_engine".to_owned(),
            error_message: "only rule_engine=JsonLogic is currently supported".to_owned(),
        };
    }

    let path = spec.path.trim();
    if !path.is_empty() && !path.starts_with('/') {
        return proto::PredicateSupportReport {
            supported: false,
            streaming_safe: false,
            requires_materialize: false,
            error_code: "invalid_path".to_owned(),
            error_message: "JSONPointer path must start with '/'".to_owned(),
        };
    }

    if path.is_empty() || path.contains('*') {
        return proto::PredicateSupportReport {
            supported: true,
            streaming_safe: false,
            requires_materialize: true,
            error_code: String::new(),
            error_message: String::new(),
        };
    }

    proto::PredicateSupportReport {
        supported: true,
        streaming_safe: true,
        requires_materialize: false,
        error_code: String::new(),
        error_message: String::new(),
    }
}
