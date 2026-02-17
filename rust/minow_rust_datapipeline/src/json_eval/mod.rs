mod logic;
mod matcher;
mod mutation;
mod spec;

pub(crate) use matcher::{
    evaluate_group, evaluate_predicate_streaming_with_reader, extract_charset, is_group_streaming_safe,
    parse_json_payload, parse_streaming_json_pointer_path,
};
pub(crate) use mutation::apply_mutation;
pub(crate) use spec::{
    build_predicate_support_report, json_eval_error_payload, json_eval_payload, json_eval_payload_to_proto,
    proto_eval_request_to_spec, GroupItem, GroupSpec, JsonEvalPayload, JsonEvalSpec, PredicateSpec,
};
