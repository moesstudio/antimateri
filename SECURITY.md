# Security Policy

## Security Architecture

Antimateri is designed so a remote AI client (such as Gemini Web) can operate a local computer (macOS, Windows, and Linux) safely:

1. **OAuth 2.1 (PKCE S256) + Bearer Authentication**
   - Every `/mcp` request requires a valid Bearer token or OAuth 2.1 PKCE-issued access token.
   - OAuth clients and access tokens are persisted locally in `oauth-state.json` (`0o600` file permissions, 30-day TTL).
   - Serves RFC 9728 Protected Resource Metadata (`/.well-known/oauth-protected-resource/mcp`) for compliant MCP clients.
   - `/oauth/authorize` and `/oauth/token` enforce per-IP sliding-window rate limiting (`429 Too Many Requests`).
2. **Localhost-Only Admin Dashboard**
   - The Control Center (`127.0.0.1:8768`) is never exposed to the public tunnel and requires `X-Admin-Token` (`0o600` file permissions).
   - Remote webviews (e.g., Gemini Web inside the Tauri desktop app) have zero native Tauri IPC capabilities.
3. **Filesystem & Shell Guardrails**
   - `PathGuard` resolves symlinks via `os.path.realpath()` and blocks directory traversal outside `allowed_paths` (`project_folders` and `read_only` scopes).
   - `CommandGuard` blocks destructive shell commands (`rm -rf /`, `mkfs`, `dd if=`, fork bombs, `diskutil erase`, shutdown/reboot).
   - `ApprovalQueue` pauses `"ask"`-policy tools (`run_shell`, `write_file`, `edit_file`, `start_task`, `save_skill`, etc.) until explicitly approved in the Control Center or IDE Mode.
4. **Browser SSRF Protection**
   - `browser_open` rejects non-HTTP(S) schemes (`file://`, `javascript:`), `localhost`, `.local`/`.internal` hostnames, and private/loopback/link-local IP ranges (`127.0.0.0/8`, `169.254.0.0/16`, `10.0.0.0/8`, etc.).
5. **Host Header Validation**
   - `/mcp` validates incoming `Host` headers against `127.0.0.1`, `localhost`, `*.trycloudflare.com`, `*.ts.net`, `*.ngrok-free.app` / `*.ngrok.app`, and any configured custom Cloudflare Named Tunnel hostname.
6. **Verified Auto-Updates**
   - Desktop installer updates fetched from GitHub Releases are verified with SHA-256 checksums before installation.
   - Outbound HTTPS requests in packaged builds use bundled `certifi` CA certificates for reliable TLS verification across platforms.

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities.
Instead, report security issues privately through [GitHub Security Advisories](https://github.com/moesstudio/antimateri/security/advisories) with steps to reproduce and impact details.
