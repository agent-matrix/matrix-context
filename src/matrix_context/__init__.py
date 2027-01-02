"""Matrix Context — a local-first, inspectable Mixture-of-Contexts engine and
MCP server for agent memory."""
from .config import Config
from .embedding import Embedder, HashingEmbedder
from .manager import ContextManager
from .schema import EXPERTS, ContextItem, ContextPack, RecallQuery
from .simple import Memory, open  # beginner API: mc.open(...).add(...).ask(...)

__all__ = [
           "CONTRACT_VERSION",
           "EXPERTS",
           "Config",
           "ContextItem",
           "ContextManager",
           "ContextPack",
           "Embedder",
           "HashingEmbedder",
           "Memory",
           "RecallQuery",
           "open",
]
__version__ = "0.1.0"

# MoC Contract version — the frozen public wire contract (JSON Schema + OpenAPI +
# MCP mapping under moc_contract/). Follows SemVer independently of the package
# version: wire-object/semantic changes bump this per moc_contract/compatibility.md.
CONTRACT_VERSION = "1.0.0"
