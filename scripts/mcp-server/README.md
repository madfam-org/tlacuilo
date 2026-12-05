# Tlacuilo extraction result contract MCP

`get_extraction_result_contract` takes no arguments. It returns the `document-extraction/v1` contract identifier, required output keys, and result document-type vocabulary. The local stdio server verifies the SHA-256 digest of the [published schema at a pinned revision](https://github.com/madfam-org/tlacuilo/blob/da5a62a83f6b2208ab689c54da5d3ea7ca0a4405/contracts/document-extraction.v1.json) before reading those fields.

Document types describe values in extraction results. Consult the [project README](../../README.md) for integration and deployment status.

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/). Run from the repository root.

```bash
uv run --locked --project scripts/mcp-server python scripts/mcp-server/server.py
```

Use absolute paths when configuring an MCP client that starts processes from another directory.

```json
{
  "mcpServers": {
    "tlacuilo-extraction-contract": {
      "command": "uv",
      "args": [
        "run",
        "--locked",
        "--project",
        "/path/to/tlacuilo/scripts/mcp-server",
        "python",
        "/path/to/tlacuilo/scripts/mcp-server/server.py"
      ]
    }
  }
}
```

Run the offline contract and stdio tests from the repository root.

```bash
uv run --locked --project scripts/mcp-server python -m pytest -q scripts/mcp-server
```
