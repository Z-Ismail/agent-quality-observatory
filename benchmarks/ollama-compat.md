# Ollama compatibility with the Anthropic Messages API

Both tenant agents call Claude through the Anthropic Python SDK. Before changing them, this checks
which features they use work against Ollama's Anthropic-compatible endpoint.

- Script: [`scripts/ollama_compat.py`](../scripts/ollama_compat.py)
- Run: [GitHub Actions run 50096553271](https://github.com/Z-Ismail/agent-quality-observatory/actions/runs/50096553271), 17 Dec 2026
- Environment: `ubuntu-latest` runner, CPU only, Ollama 0.40.23 in Docker, model `qwen3:1.7b`

| Feature | Used by | Result |
| --- | --- | --- |
| Plain message | both | pass |
| `cache_control` on system and message blocks | both | pass (accepted; Ollama does no prompt caching) |
| Tool call, then `tool_result` round trip | both | pass |
| `tool_result` with `is_error` | both | pass |
| `tool_choice: none` | PipeTrace | pass (accepted) |
| Structured output (`messages.parse`) | PipeTrace | **fail**: the reply did not match the schema |

So nexus can run on Ollama by changing only the client's base URL. PipeTrace needs a fallback
for its two structured calls (diagnosis and fix proposal): ask for the answer through a tool
whose input schema is the answer schema, the same pattern nexus already uses (`submit_answer`).
