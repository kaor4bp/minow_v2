use std::ffi::OsString;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use super::Session;

impl Session {
    fn ensure_file_spool(&mut self, session_id: u64) -> Result<(), String> {
        if self.file.is_some() {
            return Ok(());
        }

        let path = build_spool_file_path(&self.temp_dir, session_id, "body");
        let mut file = OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(&path)
            .map_err(|err| format!("failed to create spool file {}: {err}", path.display()))?;

        if !self.in_memory.is_empty() {
            file.write_all(&self.in_memory)
                .map_err(|err| format!("failed to flush in-memory spool into file {}: {err}", path.display()))?;
            self.in_memory.clear();
        }

        self.file_path = Some(path);
        self.file = Some(file);
        Ok(())
    }

    pub(super) fn append_output(&mut self, session_id: u64, data: &[u8]) -> Result<(), String> {
        if data.is_empty() {
            return Ok(());
        }

        let projected = self.total_bytes.saturating_add(data.len() as u64);
        if self.max_body_bytes > 0 && projected > self.max_body_bytes {
            return Err(format!(
                "body size limit exceeded: projected={} max={}",
                projected, self.max_body_bytes
            ));
        }

        if self.file.is_none() && self.in_memory.len().saturating_add(data.len()) <= self.spool_memory_limit {
            self.in_memory.extend_from_slice(data);
            self.total_bytes = projected;
            return Ok(());
        }

        self.ensure_file_spool(session_id)?;

        if let Some(file) = self.file.as_mut() {
            file.write_all(data).map_err(|err| match &self.file_path {
                Some(path) => format!("failed to write spool file {}: {err}", path.display()),
                None => format!("failed to write spool file: {err}"),
            })?;
        }

        self.total_bytes = projected;
        Ok(())
    }

    pub(crate) fn result_json(&self) -> String {
        let mut out = String::with_capacity(320);
        out.push('{');
        out.push_str("\"status\":\"");
        out.push_str(self.status_text());
        out.push_str("\",");

        out.push_str("\"total_bytes\":");
        out.push_str(&self.total_bytes.to_string());
        out.push(',');

        out.push_str("\"closed\":");
        out.push_str(if self.closed { "true" } else { "false" });
        out.push(',');

        out.push_str("\"in_memory_len\":");
        out.push_str(&self.in_memory.len().to_string());
        out.push(',');

        out.push_str("\"file_path\":");
        if let Some(path) = &self.file_path {
            push_json_string(&mut out, path_to_string(path));
        } else {
            out.push_str("null");
        }
        out.push(',');

        out.push_str("\"error_code\":");
        if let Some(code) = &self.error_code {
            push_json_string(&mut out, code);
        } else {
            out.push_str("null");
        }
        out.push(',');

        out.push_str("\"error_message\":");
        if let Some(msg) = &self.error_message {
            push_json_string(&mut out, msg);
        } else {
            out.push_str("null");
        }

        out.push('}');
        out
    }
}

fn path_to_string(path: &Path) -> String {
    match path.to_str() {
        Some(v) => v.to_owned(),
        None => path.as_os_str().to_string_lossy().into_owned(),
    }
}

fn push_json_string(out: &mut String, value: impl AsRef<str>) {
    out.push('"');
    for ch in value.as_ref().chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                out.push_str("\\u");
                out.push_str(&format!("{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

fn build_spool_file_path(temp_dir: &Path, session_id: u64, kind: &str) -> PathBuf {
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or_default();
    let mut file_name = OsString::from("minow-rust-spool-");
    file_name.push(format!("{}-{}-{}.bin", kind, session_id, ts));
    temp_dir.join(file_name)
}
