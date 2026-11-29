use std::io::{self, Read};
fn main() {
    let mut input = String::new();
    let result = io::stdin()
        .take(256 * 1024 * 1024 + 1)
        .read_to_string(&mut input)
        .map_err(|e| e.to_string())
        .and_then(|_| {
            if input.len() > 256 * 1024 * 1024 {
                return Err("request exceeds 256 MiB".into());
            }
            let request = serde_json::from_str(&input).map_err(|e| e.to_string())?;
            pathopt_core::project::solve_project(request)
        });
    match result {
        Ok(response) => println!("{}", serde_json::to_string(&response).unwrap()),
        Err(error) => {
            eprintln!("{}", serde_json::json!({"error":error}));
            std::process::exit(2);
        }
    }
}
