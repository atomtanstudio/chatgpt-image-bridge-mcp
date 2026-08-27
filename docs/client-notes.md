# Client notes

ChatGPT Image Bridge exposes standard MCP tools and does not require a client-specific server implementation. Installation configuration differs among hosts, but the tool behavior remains the same.

## Tool-name collisions

Some hosts provide a native image generator in addition to MCP tools. A native tool and this plugin can have different billing or subscription rules. If a host reports a subscription error before a ChatGPT Image Bridge job id exists, inspect the tool trace: the host may have selected its native generator rather than this MCP.

Select the `chatgpt-image-bridge` server namespace or explicitly mention its `generate_image` tool when the host supports tool selection. The MCP's successful generation response contains a 32-character job id and directs the caller to `analyze_image` for visual follow-up.

## Text-only primary models

The primary model does not need image input. The intended sequence is:

1. Call `generate_image` or `generate_image_edit`.
2. Use the returned project-relative asset path.
3. When visual judgment matters, call `analyze_image` with the returned job id.
4. Continue from the written visual evidence.

The server and bundled workflow skill describe this sequence, but MCP cannot force a host model to make a second tool call. For less reliable models, explicitly ask them to generate with ChatGPT Image Bridge and then analyze the returned job before continuing.

## Portability boundary

Recipients need Python, `uv`, a compatible local Codex executable, their own signed-in ChatGPT account, and the required account capabilities. Sharing this repository never shares the publisher's account session or subscription.
