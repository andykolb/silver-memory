"""
Vault MCP Server — Personal Memory for Claude Code
A markdown-backed personal knowledge graph with read/write capabilities.

Memory types:
- Profile: factual info (preferences, contacts, projects, context)
- Episodes: conversation summaries, decisions, reasoning trails
- Documents: notes, bookmarks, references, semantic content

All data stored as human-readable markdown files in ~/.vault/
"""

import json
import os
import re
import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any
from enum import Enum

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field, ConfigDict, field_validator

# ─── Configuration ───────────────────────────────────────────────────────────

VAULT_DIR = Path(os.environ.get("VAULT_DIR", os.path.expanduser("~/.vault")))
PROFILE_DIR = VAULT_DIR / "profile"
EPISODES_DIR = VAULT_DIR / "episodes"
DOCUMENTS_DIR = VAULT_DIR / "documents"
INDEX_FILE = VAULT_DIR / "index.json"

for d in [PROFILE_DIR, EPISODES_DIR, DOCUMENTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ─── Server ──────────────────────────────────────────────────────────────────

mcp = FastMCP("vault_mcp")

# ─── Helpers ─────────────────────────────────────────────────────────────────

class MemoryType(str, Enum):
    PROFILE = "profile"
    EPISODE = "episode"
    DOCUMENT = "document"

def _get_dir(memory_type: MemoryType) -> Path:
    return {
        MemoryType.PROFILE: PROFILE_DIR,
        MemoryType.EPISODE: EPISODES_DIR,
        MemoryType.DOCUMENT: DOCUMENTS_DIR,
    }[memory_type]

def _slugify(text: str) -> str:
    slug = text.lower().strip()
    slug = re.sub(r'[^\w\s-]', '', slug)
    slug = re.sub(r'[\s_]+', '-', slug)
    slug = re.sub(r'-+', '-', slug)
    return slug[:80].strip('-')

def _parse_frontmatter(content: str) -> tuple[Dict[str, Any], str]:
    metadata = {}
    body = content
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            frontmatter = parts[1].strip()
            body = parts[2].strip()
            for line in frontmatter.split("\n"):
                if ":" in line:
                    key, _, value = line.partition(":")
                    key = key.strip()
                    value = value.strip()
                    if value.startswith("[") and value.endswith("]"):
                        value = [v.strip().strip('"').strip("'") for v in value[1:-1].split(",") if v.strip()]
                    metadata[key] = value
    return metadata, body

def _build_frontmatter(metadata: Dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in metadata.items():
        if isinstance(value, list):
            lines.append(f"{key}: [{', '.join(value)}]")
        else:
            lines.append(f"{key}: {value}")
    lines.append("---")
    return "\n".join(lines)

def _build_markdown(metadata: Dict[str, Any], body: str) -> str:
    return f"{_build_frontmatter(metadata)}\n\n{body}\n"

def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")

def _today() -> str:
    return datetime.date.today().isoformat()

def _update_index(filepath: Path, metadata: Dict[str, Any], memory_type: str):
    index = _load_index()
    relative = str(filepath.relative_to(VAULT_DIR))
    index[relative] = {
        "type": memory_type,
        "title": metadata.get("title", ""),
        "tags": metadata.get("tags", []),
        "created": metadata.get("created", ""),
        "updated": metadata.get("updated", ""),
    }
    INDEX_FILE.write_text(json.dumps(index, indent=2))

def _load_index() -> Dict[str, Any]:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text())
        except json.JSONDecodeError:
            return {}
    return {}

def _search_files(query: str, memory_type: Optional[MemoryType] = None, tags: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    results = []
    query_lower = query.lower()
    query_terms = query_lower.split()
    dirs = [_get_dir(memory_type)] if memory_type else [PROFILE_DIR, EPISODES_DIR, DOCUMENTS_DIR]
    for directory in dirs:
        for md_file in directory.glob("*.md"):
            content = md_file.read_text()
            metadata, body = _parse_frontmatter(content)
            if tags:
                file_tags = metadata.get("tags", [])
                if isinstance(file_tags, str):
                    file_tags = [file_tags]
                if not all(t.lower() in [ft.lower() for ft in file_tags] for t in tags):
                    continue
            searchable = f"{metadata.get('title', '')} {body} {' '.join(metadata.get('tags', []))}".lower()
            if all(term in searchable for term in query_terms):
                results.append({
                    "file": str(md_file.relative_to(VAULT_DIR)),
                    "type": md_file.parent.name,
                    "title": metadata.get("title", md_file.stem),
                    "tags": metadata.get("tags", []),
                    "created": metadata.get("created", ""),
                    "updated": metadata.get("updated", ""),
                    "preview": body[:300].strip(),
                })
    results.sort(key=lambda r: r.get("updated", ""), reverse=True)
    return results

# ─── Input Models ────────────────────────────────────────────────────────────

class WriteMemoryInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    memory_type: MemoryType = Field(..., description="Type of memory: 'profile', 'episode', or 'document'")
    title: str = Field(..., description="Title for the memory (used as filename and heading)", min_length=1, max_length=200)
    content: str = Field(..., description="Markdown body content of the memory", min_length=1)
    tags: Optional[List[str]] = Field(default_factory=list, description="Tags for categorization", max_length=20)

class UpdateMemoryInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    filepath: str = Field(..., description="Relative path within vault (e.g., 'profile/preferences.md')", min_length=1)
    content: Optional[str] = Field(default=None, description="New markdown body content (replaces existing body)")
    append: Optional[str] = Field(default=None, description="Content to append to the existing body")
    tags: Optional[List[str]] = Field(default=None, description="Replace tags entirely with this list")
    title: Optional[str] = Field(default=None, description="New title for the memory")

class SearchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    query: str = Field(..., description="Search terms to find across all memories", min_length=1, max_length=500)
    memory_type: Optional[MemoryType] = Field(default=None, description="Filter by memory type")
    tags: Optional[List[str]] = Field(default=None, description="Filter by tags (all must match)")
    limit: Optional[int] = Field(default=20, description="Maximum number of results", ge=1, le=100)

class ReadInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    filepath: str = Field(..., description="Relative path within vault")

class DeleteInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    filepath: str = Field(..., description="Relative path within vault")

class ListInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    memory_type: Optional[MemoryType] = Field(default=None, description="Filter by type")
    tags: Optional[List[str]] = Field(default=None, description="Filter by tags")
    limit: Optional[int] = Field(default=50, description="Maximum number of results", ge=1, le=200)

# ─── Tools ───────────────────────────────────────────────────────────────────

@mcp.tool(
    name="vault_write",
    annotations={"title": "Write Memory", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
)
async def vault_write(params: WriteMemoryInput) -> str:
    """Create a new memory in the vault. Use memory_type 'profile' for facts about the user, 'episode' for conversation/decision logs, 'document' for notes and references."""
    directory = _get_dir(params.memory_type)
    slug = _slugify(params.title)
    if params.memory_type == MemoryType.EPISODE:
        slug = f"{_today()}-{slug}"
    filepath = directory / f"{slug}.md"
    counter = 1
    while filepath.exists():
        filepath = directory / f"{slug}-{counter}.md"
        counter += 1
    now = _now_iso()
    metadata = {"title": params.title, "type": params.memory_type.value, "tags": params.tags or [], "created": now, "updated": now}
    filepath.write_text(_build_markdown(metadata, params.content))
    _update_index(filepath, metadata, params.memory_type.value)
    relative = str(filepath.relative_to(VAULT_DIR))
    return f"✅ Memory saved: {relative}\nTitle: {params.title}\nTags: {', '.join(params.tags or [])}"

@mcp.tool(
    name="vault_read",
    annotations={"title": "Read Memory", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
)
async def vault_read(params: ReadInput) -> str:
    """Read the full content of a specific memory file."""
    filepath = VAULT_DIR / params.filepath
    if not filepath.exists():
        return f"❌ File not found: {params.filepath}"
    return filepath.read_text()

@mcp.tool(
    name="vault_update",
    annotations={"title": "Update Memory", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
)
async def vault_update(params: UpdateMemoryInput) -> str:
    """Update an existing memory — replace content, append, or update metadata."""
    filepath = VAULT_DIR / params.filepath
    if not filepath.exists():
        return f"❌ File not found: {params.filepath}"
    current = filepath.read_text()
    metadata, body = _parse_frontmatter(current)
    if params.title is not None:
        metadata["title"] = params.title
    if params.tags is not None:
        metadata["tags"] = params.tags
    if params.content is not None:
        body = params.content
    if params.append is not None:
        body = f"{body}\n\n{params.append}"
    metadata["updated"] = _now_iso()
    filepath.write_text(_build_markdown(metadata, body))
    _update_index(filepath, metadata, metadata.get("type", ""))
    return f"✅ Updated: {params.filepath}"

@mcp.tool(
    name="vault_search",
    annotations={"title": "Search Memories", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
)
async def vault_search(params: SearchInput) -> str:
    """Search across all vault memories by content, title, and tags."""
    results = _search_files(query=params.query, memory_type=params.memory_type, tags=params.tags)
    if not results:
        return f"No memories found matching '{params.query}'"
    results = results[:params.limit]
    output_lines = [f"🔍 Found {len(results)} memories matching '{params.query}':\n"]
    for r in results:
        tags_str = f" [{', '.join(r['tags'])}]" if r['tags'] else ""
        output_lines.append(f"### {r['title']}{tags_str}")
        output_lines.append(f"📁 `{r['file']}` | Type: {r['type']} | Updated: {r['updated']}")
        if r['preview']:
            output_lines.append(f"> {r['preview'][:200]}...")
        output_lines.append("")
    return "\n".join(output_lines)

@mcp.tool(
    name="vault_list",
    annotations={"title": "List Memories", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
)
async def vault_list(params: ListInput) -> str:
    """List all memories in the vault, optionally filtered by type and tags."""
    all_results = []
    dirs = [_get_dir(params.memory_type)] if params.memory_type else [PROFILE_DIR, EPISODES_DIR, DOCUMENTS_DIR]
    for directory in dirs:
        for md_file in sorted(directory.glob("*.md"), reverse=True):
            content = md_file.read_text()
            metadata, body = _parse_frontmatter(content)
            if params.tags:
                file_tags = metadata.get("tags", [])
                if isinstance(file_tags, str):
                    file_tags = [file_tags]
                if not all(t.lower() in [ft.lower() for ft in file_tags] for t in params.tags):
                    continue
            all_results.append({
                "file": str(md_file.relative_to(VAULT_DIR)),
                "type": md_file.parent.name,
                "title": metadata.get("title", md_file.stem),
                "tags": metadata.get("tags", []),
                "updated": metadata.get("updated", ""),
            })
    all_results.sort(key=lambda r: r.get("updated", ""), reverse=True)
    all_results = all_results[:params.limit]
    if not all_results:
        return "📭 Vault is empty. Use vault_write to add your first memory!"
    output_lines = [f"📚 {len(all_results)} memories in vault:\n"]
    for r in all_results:
        tags_str = f" [{', '.join(r['tags'])}]" if r['tags'] else ""
        output_lines.append(f"- **{r['title']}**{tags_str} — `{r['file']}` ({r['type']})")
    return "\n".join(output_lines)

@mcp.tool(
    name="vault_delete",
    annotations={"title": "Delete Memory", "readOnlyHint": False, "destructiveHint": True, "idempotentHint": True, "openWorldHint": False}
)
async def vault_delete(params: DeleteInput) -> str:
    """Permanently delete a memory from the vault."""
    filepath = VAULT_DIR / params.filepath
    if not filepath.exists():
        return f"❌ File not found: {params.filepath}"
    index = _load_index()
    relative = str(filepath.relative_to(VAULT_DIR))
    index.pop(relative, None)
    INDEX_FILE.write_text(json.dumps(index, indent=2))
    filepath.unlink()
    return f"🗑️ Deleted: {params.filepath}"

@mcp.tool(
    name="vault_context",
    annotations={"title": "Get Full Context", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
)
async def vault_context() -> str:
    """Load all profile memories at once for full personal context. Use at session start."""
    profiles = sorted(PROFILE_DIR.glob("*.md"))
    if not profiles:
        return "📭 No profile memories yet. Use vault_write with memory_type='profile' to add context about yourself."
    output_lines = [f"👤 Personal context ({len(profiles)} profile memories):\n"]
    for pf in profiles:
        content = pf.read_text()
        metadata, body = _parse_frontmatter(content)
        title = metadata.get("title", pf.stem)
        output_lines.append(f"## {title}")
        output_lines.append(body)
        output_lines.append("")
    return "\n".join(output_lines)

@mcp.resource("vault://stats")
async def vault_stats() -> str:
    """Get vault statistics."""
    stats = {
        "profile": len(list(PROFILE_DIR.glob("*.md"))),
        "episodes": len(list(EPISODES_DIR.glob("*.md"))),
        "documents": len(list(DOCUMENTS_DIR.glob("*.md"))),
    }
    stats["total"] = sum(stats.values())
    return json.dumps(stats, indent=2)

if __name__ == "__main__":
    mcp.run()
