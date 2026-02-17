use std::path::PathBuf;

fn main() {
    let manifest_dir = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR is not set"));
    let proto_root = manifest_dir
        .parent()
        .and_then(|p| p.parent())
        .expect("failed to resolve repository root")
        .join("proto");
    let proto_file = proto_root.join("datapipeline/v1/datapipeline.proto");

    println!("cargo:rerun-if-changed={}", proto_file.display());

    prost_build::Config::new()
        .compile_protos(&[proto_file], &[proto_root])
        .expect("failed to compile datapipeline proto");
}
