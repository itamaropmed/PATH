//! Versioned process boundary for bounded, independently decoded job-shop paths.
use std::io::{self, Read};
fn main() {
    let mut input = String::new();
    let result = io::stdin()
        .take(16 * 1024 * 1024 + 1)
        .read_to_string(&mut input)
        .map_err(|e| e.to_string())
        .and_then(|_| {
            if input.len() > 16 * 1024 * 1024 {
                Err("request exceeds 16 MiB".to_string())
            } else {
                serde_json::from_str(&input).map_err(|e| e.to_string())
            }
        })
        .and_then(pathopt_core::jobshop::solve);
    match result {
        Ok(r) => println!("{}", serde_json::to_string(&r).unwrap()),
        Err(e) => {
            eprintln!("{}", serde_json::json!({"error":e}));
            std::process::exit(2);
        }
    }
}
