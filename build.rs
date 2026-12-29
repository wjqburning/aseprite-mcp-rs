use std::{env, fs, path::PathBuf};
fn main() {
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
    fs::write(
        PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("docs.rs"),
        entries,
    )
    .unwrap();
}
