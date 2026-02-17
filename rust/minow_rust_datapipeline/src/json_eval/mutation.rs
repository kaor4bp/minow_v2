use serde_json::{Map, Value};

use super::spec::JsonMutationSpec;

pub(crate) fn apply_mutation(root: &mut Value, mutation: &JsonMutationSpec) -> Result<(), String> {
    for (path, value) in &mutation.set {
        set_json_path(root, path, value.clone())?;
    }

    for path in &mutation.remove {
        remove_json_path(root, path)?;
    }

    Ok(())
}

fn parse_tokens(path: &str) -> Vec<String> {
    if path.starts_with('/') {
        return path
            .split('/')
            .skip(1)
            .filter(|part| !part.is_empty())
            .map(|part| part.replace("~1", "/").replace("~0", "~"))
            .collect();
    }

    path.split('.')
        .filter(|part| !part.is_empty())
        .map(|part| part.to_owned())
        .collect()
}

fn set_json_path(root: &mut Value, path: &str, value: Value) -> Result<(), String> {
    let tokens = parse_tokens(path);
    if tokens.is_empty() {
        *root = value;
        return Ok(());
    }

    let mut current = root;
    for (index, token) in tokens.iter().enumerate() {
        let is_last = index == tokens.len() - 1;
        if is_last {
            match current {
                Value::Object(map) => {
                    map.insert(token.clone(), value);
                    return Ok(());
                }
                Value::Array(items) => {
                    if let Ok(pos) = token.parse::<usize>() {
                        while items.len() <= pos {
                            items.push(Value::Null);
                        }
                        items[pos] = value;
                        return Ok(());
                    }
                    return Err(format!("array index expected at token='{token}' for path='{path}'"));
                }
                _ => {
                    if let Ok(pos) = token.parse::<usize>() {
                        *current = Value::Array(Vec::new());
                        if let Value::Array(items) = current {
                            while items.len() <= pos {
                                items.push(Value::Null);
                            }
                            items[pos] = value;
                        }
                        return Ok(());
                    }

                    *current = Value::Object(Map::new());
                    if let Value::Object(map) = current {
                        map.insert(token.clone(), value);
                    }
                    return Ok(());
                }
            }
        }

        let next_is_index = tokens[index + 1].parse::<usize>().is_ok();

        match current {
            Value::Object(map) => {
                let entry = map.entry(token.clone()).or_insert_with(|| {
                    if next_is_index {
                        Value::Array(Vec::new())
                    } else {
                        Value::Object(Map::new())
                    }
                });
                current = entry;
            }
            Value::Array(items) => {
                let pos = token
                    .parse::<usize>()
                    .map_err(|_| format!("array index expected at token='{token}' for path='{path}'"))?;
                while items.len() <= pos {
                    items.push(Value::Null);
                }
                if items[pos].is_null() {
                    items[pos] = if next_is_index {
                        Value::Array(Vec::new())
                    } else {
                        Value::Object(Map::new())
                    };
                }
                current = &mut items[pos];
            }
            _ => {
                *current = if token.parse::<usize>().is_ok() {
                    Value::Array(Vec::new())
                } else {
                    Value::Object(Map::new())
                };
            }
        }
    }

    Ok(())
}

fn remove_json_path(root: &mut Value, path: &str) -> Result<(), String> {
    let tokens = parse_tokens(path);
    if tokens.is_empty() {
        *root = Value::Null;
        return Ok(());
    }

    let mut current = root;
    for token in tokens.iter().take(tokens.len() - 1) {
        current = match current {
            Value::Object(map) => match map.get_mut(token) {
                Some(value) => value,
                None => return Ok(()),
            },
            Value::Array(items) => {
                let pos = token
                    .parse::<usize>()
                    .map_err(|_| format!("array index expected at token='{token}' for path='{path}'"))?;
                match items.get_mut(pos) {
                    Some(value) => value,
                    None => return Ok(()),
                }
            }
            _ => return Ok(()),
        }
    }

    let last = tokens.last().unwrap();
    match current {
        Value::Object(map) => {
            map.remove(last);
            Ok(())
        }
        Value::Array(items) => {
            let pos = last
                .parse::<usize>()
                .map_err(|_| format!("array index expected at token='{last}' for path='{path}'"))?;
            if pos < items.len() {
                items.remove(pos);
            }
            Ok(())
        }
        _ => Ok(()),
    }
}
