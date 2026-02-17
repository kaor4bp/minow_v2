mod ffi;
mod json_eval;
mod session;
mod status;
mod transport;

mod proto {
    include!(concat!(env!("OUT_DIR"), "/minow.datapipeline.v1.rs"));
}
