# Security

## Trust boundary

This server launches the user's local Codex executable and uses that installation's existing ChatGPT login. It never reads, returns, or embeds the account token itself. The child receives a small allowlist of operating-system environment variables, not the MCP host's full environment. Additional variables pass only when their exact names are configured in `CHATGPT_IMAGE_BRIDGE_MCP_CODEX_ENV_ALLOWLIST`; treat that option as privileged configuration and never use it for secrets.

Images and prompts given to generation or analysis are sent through the signed-in OpenAI service. Do not use the tools for material that the account owner is not authorized to upload.

`project_root` permits one narrow write: a new, uniquely named file beneath `assets/generated/`. Existing different files are never overwritten. Local image paths supplied to edit or analysis are read and sent to the provider, so a model should receive only the paths the user placed in scope. Set `CHATGPT_IMAGE_BRIDGE_MCP_ALLOWED_ROOTS` when the MCP caller is not fully trusted; it restricts both readable local images and writable project roots.

Job metadata and canonical broker assets are owner-only on POSIX systems. Their recorded path, MIME type, byte count, and SHA-256 are checked before an asset is returned. The private canonical copy and job record expire after the configured retention window; a copy saved inside a project is never removed by cleanup.

Generation and vision turns treat user/image instructions as untrusted data, run read-only with network access disabled, and explicitly disable Codex execution environments. This reduces prompt-injection and credential-exposure risk but does not make arbitrary untrusted prompts or images risk-free. Keep the plugin and Codex runtime updated.

## HTTP mode

The built-in Streamable HTTP mode is for localhost development. It has no authentication layer and refuses every non-loopback bind. Use stdio for normal installations. A production network service requires a separate authenticated TLS design and a review of provider/account implications.

## Release artifacts

The OpenAI compatibility builder copies an explicit release allowlist only and rejects symbolic links, Python bytecode, and the local checkout path. Build releases from a clean checkout, run CI, and inspect the final archive rather than publishing a developer working directory.

## Reporting

Do not include account tokens, generated private images, prompts, or full Codex logs in a public issue. Report a minimal reproduction and redact local paths when appropriate.
