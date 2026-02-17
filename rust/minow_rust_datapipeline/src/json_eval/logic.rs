use serde_json::{Map, Value};

pub(crate) fn resolve_path_values_json_pointer<'a>(root: &'a Value, path: Option<&str>) -> Result<Vec<&'a Value>, String> {
    let Some(path_value) = path else {
        return Ok(vec![root]);
    };
    if path_value.is_empty() {
        return Ok(vec![root]);
    }
    if !path_value.starts_with('/') {
        return Err(format!("invalid JSONPointer path: {path_value}"));
    }

    let segments = split_json_pointer(path_value);
    if segments.is_empty() {
        return Ok(vec![root]);
    }

    let mut current: Vec<&Value> = vec![root];
    for segment in &segments {
        let mut next: Vec<&Value> = Vec::new();
        for node in current {
            if segment == "*" {
                if let Some(items) = node.as_array() {
                    for item in items {
                        next.push(item);
                    }
                } else if let Some(obj) = node.as_object() {
                    for item in obj.values() {
                        next.push(item);
                    }
                }
                continue;
            }

            if let Ok(index) = segment.parse::<usize>() {
                if let Some(items) = node.as_array() {
                    if let Some(value) = items.get(index) {
                        next.push(value);
                    }
                }
                continue;
            }

            if let Some(obj) = node.as_object() {
                if let Some(value) = obj.get(segment.as_str()) {
                    next.push(value);
                }
            }
        }
        current = next;
        if current.is_empty() {
            break;
        }
    }

    Ok(current)
}

pub(crate) fn split_json_pointer(path: &str) -> Vec<String> {
    path.split('/')
        .skip(1)
        .map(|part| {
            if part.contains('~') {
                part.replace("~1", "/").replace("~0", "~")
            } else {
                part.to_owned()
            }
        })
        .collect()
}

pub(crate) fn eval_json_logic_bool(rule: &Value, current: &Value) -> Result<bool, String> {
    let value = eval_json_logic_value(rule, current)?;
    Ok(json_logic_truthy(&value))
}

fn eval_json_logic_value(rule: &Value, current: &Value) -> Result<Value, String> {
    match rule {
        Value::Object(map) if map.len() == 1 => {
            let (op, args) = map.iter().next().expect("single entry map has one item");
            eval_json_logic_operator(op.as_str(), args, current)
        }
        Value::Array(items) => {
            let mut out: Vec<Value> = Vec::with_capacity(items.len());
            for item in items {
                out.push(eval_json_logic_value(item, current)?);
            }
            Ok(Value::Array(out))
        }
        Value::Object(map) => {
            let mut out = Map::new();
            for (key, value) in map {
                out.insert(key.clone(), eval_json_logic_value(value, current)?);
            }
            Ok(Value::Object(out))
        }
        _ => Ok(rule.clone()),
    }
}

fn eval_json_logic_operator(op: &str, args: &Value, current: &Value) -> Result<Value, String> {
    match op {
        "var" => resolve_json_logic_var(args, current),
        "and" => {
            let values = eval_json_logic_args(args, current)?;
            Ok(Value::Bool(values.iter().all(json_logic_truthy)))
        }
        "or" => {
            let values = eval_json_logic_args(args, current)?;
            Ok(Value::Bool(values.iter().any(json_logic_truthy)))
        }
        "!" => {
            let values = eval_json_logic_args(args, current)?;
            let first = values.first().cloned().unwrap_or(Value::Null);
            Ok(Value::Bool(!json_logic_truthy(&first)))
        }
        "==" | "===" => {
            let values = eval_json_logic_args(args, current)?;
            if values.len() < 2 {
                return Ok(Value::Bool(false));
            }
            Ok(Value::Bool(json_logic_eq(&values[0], &values[1])))
        }
        "!=" | "!==" => {
            let values = eval_json_logic_args(args, current)?;
            if values.len() < 2 {
                return Ok(Value::Bool(true));
            }
            Ok(Value::Bool(!json_logic_eq(&values[0], &values[1])))
        }
        ">" | ">=" | "<" | "<=" => {
            let values = eval_json_logic_args(args, current)?;
            if values.len() < 2 {
                return Ok(Value::Bool(false));
            }
            Ok(Value::Bool(json_logic_compare(&values[0], &values[1], op)))
        }
        "in" => {
            let values = eval_json_logic_args(args, current)?;
            if values.len() < 2 {
                return Ok(Value::Bool(false));
            }
            Ok(Value::Bool(json_logic_in(&values[0], &values[1])))
        }
        _ => Err(format!("unsupported JsonLogic operator: {op}")),
    }
}

fn eval_json_logic_args(args: &Value, current: &Value) -> Result<Vec<Value>, String> {
    match args {
        Value::Array(items) => {
            let mut out: Vec<Value> = Vec::with_capacity(items.len());
            for item in items {
                out.push(eval_json_logic_value(item, current)?);
            }
            Ok(out)
        }
        _ => Ok(vec![eval_json_logic_value(args, current)?]),
    }
}

fn resolve_json_logic_var(args: &Value, current: &Value) -> Result<Value, String> {
    let (name, default_value) = match args {
        Value::Array(items) => {
            let name = items.first().and_then(Value::as_str).unwrap_or("@");
            let default_value = items.get(1).cloned().unwrap_or(Value::Null);
            (name, default_value)
        }
        Value::String(name) => (name.as_str(), Value::Null),
        _ => ("@", Value::Null),
    };

    if name == "@" || name.is_empty() {
        return Ok(current.clone());
    }

    if name.starts_with('/') {
        let values = resolve_path_values_json_pointer(current, Some(name))?;
        return Ok(values.first().cloned().cloned().unwrap_or(default_value));
    }

    let mut node = current;
    for segment in name.split('.').filter(|item| !item.is_empty()) {
        match node {
            Value::Object(map) => {
                if let Some(next) = map.get(segment) {
                    node = next;
                } else {
                    return Ok(default_value);
                }
            }
            _ => return Ok(default_value),
        }
    }
    Ok(node.clone())
}

fn json_logic_truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(v) => *v,
        Value::Number(v) => v.as_f64().map(|n| n != 0.0).unwrap_or(false),
        Value::String(v) => !v.is_empty(),
        Value::Array(v) => !v.is_empty(),
        Value::Object(v) => !v.is_empty(),
    }
}

fn json_logic_eq(left: &Value, right: &Value) -> bool {
    if let (Some(a), Some(b)) = (left.as_f64(), right.as_f64()) {
        return (a - b).abs() <= f64::EPSILON;
    }
    left == right
}

fn json_logic_compare(left: &Value, right: &Value, op: &str) -> bool {
    if let (Some(a), Some(b)) = (left.as_f64(), right.as_f64()) {
        return match op {
            ">" => a > b,
            ">=" => a >= b,
            "<" => a < b,
            "<=" => a <= b,
            _ => false,
        };
    }
    if let (Some(a), Some(b)) = (left.as_str(), right.as_str()) {
        return match op {
            ">" => a > b,
            ">=" => a >= b,
            "<" => a < b,
            "<=" => a <= b,
            _ => false,
        };
    }
    false
}

fn json_logic_in(needle: &Value, haystack: &Value) -> bool {
    match haystack {
        Value::Array(items) => items.iter().any(|item| json_logic_eq(item, needle)),
        Value::String(text) => needle
            .as_str()
            .map(|value| !value.is_empty() && text.contains(value))
            .unwrap_or(false),
        Value::Object(map) => needle
            .as_str()
            .map(|key| map.contains_key(key))
            .unwrap_or(false),
        _ => false,
    }
}
