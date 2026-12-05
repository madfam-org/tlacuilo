import asyncio
import hashlib
import json
import sys
from pathlib import Path

import httpx
import pytest
import server
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError

EXPECTED = {
    "contract": "document-extraction/v1",
    "required_output_keys": ["document", "provenance", "validation"],
    "document_types": [
        "bank_statement",
        "receipt",
        "invoice",
        "csf",
        "opinion_32d",
        "id_document",
        "letterhead_document",
        "text_document",
        "unknown",
    ],
}
PUBLISHED = {
    "$id": "https://example.invalid/fixture-schema",
    "properties": {
        "contract": {"const": EXPECTED["contract"]},
        "fixture": {"description": "Unrelated schema property."},
    },
    "required": EXPECTED["required_output_keys"],
    "$defs": {
        "DocumentType": {"enum": EXPECTED["document_types"]},
        "Other": {"type": "string"},
    },
}


@pytest.fixture
def schema_api(monkeypatch):
    state = {
        "body": json.dumps(PUBLISHED).encode(),
        "use_fixture_digest": True,
        "status": 200,
        "content_type": "text/plain; charset=utf-8",
        "encoding": "identity",
    }
    requests = []

    def handle(request):
        requests.append(request)
        assert request.method == "GET"
        assert str(request.url) == server.PUBLIC_SCHEMA_URL
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        assert request.headers["Accept"] == "text/plain"
        assert request.headers["Accept-Encoding"] == "identity"
        if state["use_fixture_digest"]:
            monkeypatch.setattr(server, "SCHEMA_SHA256", hashlib.sha256(state["body"]).hexdigest())
        return httpx.Response(
            state["status"],
            headers={
                "Content-Type": state["content_type"],
                "Content-Encoding": state["encoding"],
                "Location": "https://example.invalid/unused",
            },
            stream=httpx.ByteStream(state["body"]),
        )

    base_client = httpx.AsyncClient

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return base_client(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(server.httpx, "AsyncClient", client)
    return state, requests


def call_tool(arguments=None):
    return asyncio.run(server.mcp.call_tool("get_extraction_result_contract", arguments or {}))


def test_projects_only_contract_fields_from_the_fixed_published_schema(schema_api):
    result = call_tool()
    assert result.structured_content == EXPECTED
    assert [json.loads(item.text) for item in result.content] == [EXPECTED]
    assert len(schema_api[1]) == 1


def test_caller_cannot_override_get_destination_or_headers(schema_api):
    result = call_tool(
        {
            "url": "https://example.invalid",
            "headers": {"Authorization": "fixture", "Cookie": "fixture"},
            "path": "../other.json",
        }
    )
    assert result.structured_content == EXPECTED
    assert len(schema_api[1]) == 1


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"\xff",
        b"[]",
        b'{"properties": {}}',
        json.dumps({**PUBLISHED, "required": ["document"]}).encode(),
        json.dumps({**PUBLISHED, "required": ["document"] * 3}).encode(),
        json.dumps({**PUBLISHED, "required": ["document", "provenance", "secret"]}).encode(),
        json.dumps({**PUBLISHED, "$defs": {"DocumentType": {"enum": ["invoice"] * 9}}}).encode(),
        json.dumps({**PUBLISHED, "properties": {"contract": {"const": "document-extraction/v2"}}}).encode(),
    ],
)
def test_refuses_unconfirmed_or_unknown_schema_projections(schema_api, body):
    schema_api[0]["body"] = body
    with pytest.raises(ToolError, match="unexpected format"):
        call_tool()


def test_refuses_schema_content_that_does_not_match_the_digest(schema_api):
    schema_api[0]["use_fixture_digest"] = False
    with pytest.raises(ToolError, match="did not match the pinned digest"):
        call_tool()


@pytest.mark.parametrize(("field", "value"), [("content_type", "text/html"), ("encoding", "gzip")])
def test_refuses_an_unexpected_response_format(schema_api, field, value):
    schema_api[0][field] = value
    with pytest.raises(ToolError, match="unexpected format"):
        call_tool()


@pytest.mark.parametrize("status", [307, 429, 503])
def test_does_not_follow_redirects_or_retry_upstream_errors(schema_api, status):
    schema_api[0]["status"] = status
    with pytest.raises(ToolError, match="published contract is unavailable"):
        call_tool()
    assert len(schema_api[1]) == 1


def test_rejects_an_oversize_response(schema_api, monkeypatch):
    monkeypatch.setattr(server, "MAX_RESPONSE_BYTES", 15)
    with pytest.raises(ToolError, match="response limit"):
        call_tool()


def test_legacy_stdio_exposes_only_the_argument_free_schema_read(tmp_path):
    async def list_tools():
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(Path(server.__file__).resolve())],
            cwd=tmp_path,
        )
        async with asyncio.timeout(10):
            async with Client(params, mode="legacy") as client:
                assert client.protocol_version.startswith("2025-")
                return (await client.list_tools()).tools

    tools = asyncio.run(list_tools())
    assert [tool.name for tool in tools] == ["get_extraction_result_contract"]
    tool = tools[0]
    assert tool.annotations.read_only_hint
    assert not tool.annotations.destructive_hint
    assert not tool.input_schema.get("properties")
    assert not tool.input_schema.get("required")
    assert set(tool.output_schema["properties"]) == set(EXPECTED)
