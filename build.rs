use std::{env, fs, path::PathBuf};
fn main() {
    let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    // Embed the same version in the Lua sent to Batch, Session and Live.
    println!("cargo:rerun-if-changed=lua/runtime.lua");
    println!("cargo:rerun-if-changed=lua/workflows.lua");
    let runtime = fs::read_to_string("lua/runtime.lua")
        .unwrap()
        .replace("-- @ASSET_WORKFLOWS@", include_str!("lua/workflows.lua"));
    let (before, after) = runtime.split_once("@CARGO_PKG_VERSION@").unwrap();
    let version = env!("CARGO_PKG_VERSION");
    fs::write(out.join("runtime.lua"), format!("{before}{version}{after}")).unwrap();

    println!("cargo:rerun-if-changed=data/api");
    let root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap()).join("data/api");
    let mut entries = String::from("&[");
    for folder in ["", "command"] {
        let mut files: Vec<_> = fs::read_dir(root.join(folder))
            .unwrap()
            .map(|e| e.unwrap().path())
            .filter(|p| p.extension().is_some_and(|s| s == "md"))
            .collect();
        files.sort();
        for file in files {
            let topic = file.strip_prefix(&root).unwrap().with_extension("");
            // MCP topic names always use '/', including binaries built on Windows.
            let topic = topic.to_str().unwrap().replace('\\', "/");
            entries.push_str(&format!("({:?},include_str!({:?})),", topic, file));
        }
    }
    entries.push(']');
    fs::write(out.join("docs.rs"), entries).unwrap();
}
