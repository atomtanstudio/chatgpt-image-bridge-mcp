# Security

## Trust boundary

This server launches the user's local Codex executable and uses that installation's existing ChatGPT login. It never reads, returns, or embeds the account token itself.

Images and prompts given to generation or analysis are sent through the signed-in OpenAI service. Do not use the tools for material that the account owner is not authorized to upload.

`project_root` permits one narrow write: a new, uniquely named file beneath `assets/generated/`. Existing different files are never overwritten. Local image paths supplied to edit or analysis are read and sent to the provider, so a model should receive only the paths the user placed in scope.

The vision turn treats instructions visible inside images as untrusted data and runs read-only with network access disabled. This reduces prompt-injection risk but does not make arbitrary untrusted images risk-free.

## HTTP mode

The built-in Streamable HTTP mode is for localhost development. It has no authentication layer and refuses a non-loopback bind unless `ACCOUNT_IMAGE_MCP_ALLOW_REMOTE=1` is set. That override is not a security control. Put a production deployment behind authenticated TLS infrastructure and review the provider/account implications first.

## Reporting

Do not include account tokens, generated private images, prompts, or full Codex logs in a public issue. Report a minimal reproduction and redact local paths when appropriate.
