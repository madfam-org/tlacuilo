"""Local stdio tool for Tlacuilo's published extraction result schema."""

import asyncio
import hashlib
import json
from typing import Literal

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PUBLIC_SCHEMA_URL = (
    "https://raw.githubusercontent.com/madfam-org/tlacuilo/"
    "da5a62a83f6b2208ab689c54da5d3ea7ca0a4405/contracts/document-extraction.v1.json"
)
SCHEMA_SHA256 = "9676d655dea7eb67781dac38990e48e00254541d27908a0f9b5bf552c3c6a63a"
MAX_RESPONSE_BYTES = 64 * 1024

RequiredOutputKey = Literal["document", "provenance", "validation"]
ResultDocumentType = Literal[
    "bank_statement",
    "receipt",
    "invoice",
    "csf",
    "opinion_32d",
    "id_document",
    "letterhead_document",
    "text_document",
    "unknown",
]


class ExtractionResultContract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    contract: Literal["document-extraction/v1"]
    required_output_keys: list[RequiredOutputKey] = Field(min_length=3, max_length=3)
    document_types: list[ResultDocumentType] = Field(min_length=9, max_length=9)

    @field_validator("required_output_keys", "document_types")
    @classmethod
    def require_unique_values(cls, keys: list[str]) -> list[str]:
        if len(set(keys)) != len(keys):
            raise ValueError("Published schema lists must contain unique values.")
        return keys


mcp = MCPServer(
    "Tlacuilo Extraction Result Contract",
    instructions="Read the version and vocabulary of Tlacuilo's published result schema.",
)


@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=True,
    )
)
async def get_extraction_result_contract() -> ExtractionResultContract:
    """Read the version, required output keys, and document types of the published schema."""
    body = bytearray()
    try:
        async with asyncio.timeout(10.0):
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False, trust_env=False) as client:
                async with client.stream(
                    "GET",
                    PUBLIC_SCHEMA_URL,
                    headers={
                        "Accept": "text/plain",
                        "Accept-Encoding": "identity",
                    },
                ) as response:
                    response.raise_for_status()
                    media_type = response.headers.get("content-type", "").partition(";")[0]
                    encoding = response.headers.get("content-encoding", "identity")
                    if media_type.strip().lower() != "text/plain" or encoding.lower() != "identity":
                        raise ToolError("Tlacuilo's published contract has an unexpected format.")
                    async for chunk in response.aiter_raw(chunk_size=4096):
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise ToolError("Tlacuilo's published contract exceeded its response limit.")
                        body.extend(chunk)
        if hashlib.sha256(body).hexdigest() != SCHEMA_SHA256:
            raise ToolError("Tlacuilo's published contract did not match the pinned digest.")
        schema = json.loads(body.decode("utf-8"))
        return ExtractionResultContract.model_validate(
            {
                "contract": schema["properties"]["contract"]["const"],
                "required_output_keys": schema["required"],
                "document_types": schema["$defs"]["DocumentType"]["enum"],
            }
        )
    except (httpx.HTTPError, TimeoutError):
        raise ToolError("Tlacuilo's published contract is unavailable.") from None
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValidationError):
        raise ToolError("Tlacuilo's published contract has an unexpected format.") from None


if __name__ == "__main__":
    mcp.run(transport="stdio")
