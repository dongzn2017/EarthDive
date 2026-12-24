# Security & Responsible Use Policy

## Never Commit Local Secrets
Do not commit any of the following to a repository or public issue:
- `apps.yaml` (contains your local profile path, port choices, and personal bookmark URLs)
- Browser profile directories, cookies, session tokens, or saved logins
- Private conversation URLs or local screenshots containing sensitive data

Use `apps.example.yaml` as a clean template; `apps.yaml` is listed in `.gitignore`.

## Local-Only Binding
EarthDive binds its local control proxy strictly to the loopback interface (`127.0.0.1`) by default and enforces a strict domain allowlist (`allowed_domains`) plus an explicit image-extension allowlist for file attachments.

## Platform Terms Notice
EarthDive is a local MCP orchestration bridge for interactive, single-window, human-in-the-loop collaboration. It does **not** perform model distillation or bulk scraping. When connecting to any third-party web application, you are responsible for complying with that service's Terms of Service and rate limits.
