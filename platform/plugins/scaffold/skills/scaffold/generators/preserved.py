"""Adopt-handover preservation: snapshot and lost-line audit.

The orchestrator hands non-inferable sections of the old hand-written
AGENTS.md to the render as ``extra["preserved"]`` ({title, content}).
Nothing mechanical checked that handover, so a client could silently lose
rules at init and at every update. This module is the missing mechanics,
stdlib-only and side-effect-free except ``save_snapshot``:

- ``normalize_line`` / ``parse_blocks`` -- markdown block structure with
  whitespace-collapsed, hash-stripped normalization;
- ``lost_lines`` -- every normalized rule line of the old text must be
  found in the fresh render, unless its block (or a parent block) is
  covered by an ``adopt_waivers`` entry, the human's explicit permission
  to lose it; one waiver covers every block carrying its title and their
  nested subblocks;
- ``read_preserved_sections`` -- the ``## Preserved`` section of a
  generated AGENTS.md as ``[{title, content}]``: update re-uses the list
  from the file on disk instead of re-assembling it by hand;
- ``save_snapshot`` -- write ``.scaffold/preserved/AGENTS.orig.md`` once;
  the snapshot is never overwritten and never enters the manifest;
- ``audit_report`` -- both update guards (snapshot vs fresh render,
  on-disk Preserved vs fresh render) in one result for the orchestrator;
- ``format_error`` -- the Russian ManifestError text shared by manifest.

A waiver never masks an error by accident: it lifts the check only for the
block (and nested subblocks) with the same title, and a waiver that
matches no block lands in ``unused_waivers`` -- reported, not fatal.

Known limit: headings are block boundaries, never audited content — a
rule that lives only in a heading can vanish unnoticed. Keep rules in the
section body, not in its heading.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from generators.paths import PRESERVED_SNAPSHOT_NAME

# render.AGENTS_MD_PATH duplicated as a literal: generators.render imports
# the jinja2 chain, this module must stay importable without it.
AGENTS_MD = "AGENTS.md"

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_HTML_COMMENT_RE = re.compile(r"^<!--.*-->$")
_GENERATED_MARKER_RE = re.compile(r"^<!--\s*scaffold:\s*generated\s+v")
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_PRESERVED_SUFFIX = " (preserved)"
_PREAMBLE_TITLE = "(preamble)"


def code_fence_flags(lines: "list[str]") -> "list[bool]":
    """Per line of ``lines``: True when the line belongs to a fenced code
    block — the block opens with three or more backticks or tildes and
    closes with the same character repeated at least as many times (the
    closing line carries nothing else). Boundary lines count as inside:
    fence lines are content, not headings. One fence logic shared with the
    render side (generators.render._demote_inner_headings uses this)."""
    flags: list[bool] = []
    inside = False
    fence_char = ""
    fence_len = 0
    for raw in lines:
        stripped = raw.strip()
        if inside:
            if stripped and set(stripped) == {fence_char} and len(
                stripped
            ) >= fence_len:
                inside = False
            flags.append(True)
            continue
        m = _FENCE_RE.match(stripped)
        if m:
            inside = True
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            flags.append(True)
            continue
        flags.append(False)
    return flags

# ManifestError text cap: the first N lost «[Блок] строка» entries, then
# «…и ещё N».
MAX_SHOWN_LOST = 20


@dataclass
class Block:
    """One markdown block: a heading (any level) plus its body lines."""

    title: str
    level: int  # 0 for the text before the first heading
    lines: list[str] = field(default_factory=list)


def normalize_line(s: str) -> str:
    """Trim, collapse inner whitespace; a markdown heading line loses its
    hashes, so «## Правила» and «Правила» normalize to the same string."""
    collapsed = re.sub(r"\s+", " ", s).strip()
    m = _HEADING_RE.match(collapsed)
    if m:
        return m.group(2).strip()
    return collapsed


def _title_key(title: str) -> str:
    return normalize_line(title).casefold()


def parse_blocks(text: str) -> list[Block]:
    """Split into blocks on markdown heading lines (`#`..`######`, any
    level). Text before the first heading is a block titled ``(preamble)``
    (level 0). Block lines are non-empty normalized non-heading lines;
    empty lines and lines that are entirely an HTML comment are ignored —
    a comment may span lines, from the opener without a closer up to the
    line carrying the closer. Inside a fenced code block no heading or
    comment is recognized: lines are content of the current block, blank
    ones skipped (the haystack side never holds empty lines).
    """
    blocks: list[Block] = []
    current = Block(title=_PREAMBLE_TITLE, level=0)
    lines = text.splitlines()
    flags = code_fence_flags(lines)
    in_comment = False
    for raw, in_fence in zip(lines, flags):
        stripped = raw.strip()
        if in_fence:
            line = normalize_line(stripped)
            if line:
                # a blank fence line is formatting, not a rule: the haystack
                # set never holds empty lines, counting it would flag every
                # verbatim-carried block with an empty line as a loss
                current.lines.append(line)
            continue
        if in_comment:
            if "-->" in stripped:
                in_comment = False
            continue
        if not stripped or _HTML_COMMENT_RE.match(stripped):
            continue
        if "<!--" in stripped and "-->" not in stripped:
            in_comment = True
            continue
        m = _HEADING_RE.match(stripped)
        if m:
            blocks.append(current)
            current = Block(
                title=m.group(2).strip(), level=len(m.group(1))
            )
        else:
            current.lines.append(normalize_line(stripped))
    blocks.append(current)
    return blocks


def lost_lines(
    needle_text: str,
    haystack_text: str,
    waivers: list[dict] | None = None,
) -> dict:
    """Every normalized line of ``needle_text`` must be found among the
    non-empty normalized lines of ``haystack_text``. A waiver ``{title,
    reason}`` lifts the check for every block with that title (case and
    whitespace do not matter) and all their nested subblocks. Returns
    ``{ok, lost, unused_waivers}``; ``lost`` entries are ``{"block",
    "line"}``; waivers matching no block go to ``unused_waivers`` and are
    not an error.
    """
    blocks = parse_blocks(needle_text)
    haystack_lines = {
        line
        for line in (normalize_line(l) for l in haystack_text.splitlines())
        if line
    }
    waived: set[int] = set()
    unused: list[dict] = []
    for waiver in waivers or []:
        key = _title_key(str(waiver.get("title", "")))
        matched = False
        for i, block in enumerate(blocks):
            if _title_key(block.title) != key:
                continue
            matched = True
            waived.add(i)
            j = i + 1
            while j < len(blocks) and blocks[j].level > block.level:
                waived.add(j)
                j += 1
        if not matched:
            unused.append({
                "title": waiver.get("title", ""),
                "reason": waiver.get("reason", ""),
            })
    lost = []
    for i, block in enumerate(blocks):
        if i in waived:
            continue
        for line in block.lines:
            if line not in haystack_lines:
                lost.append({"block": block.title, "line": line})
    return {"ok": not lost, "lost": lost, "unused_waivers": unused}


def _strip_preserved_suffix(title: str) -> str:
    if title.endswith(_PRESERVED_SUFFIX):
        return title[: -len(_PRESERVED_SUFFIX)]
    return title


def _trim_blank_lines(lines: list[str]) -> list[str]:
    while lines and not lines[0].strip():
        del lines[0]
    while lines and not lines[-1].strip():
        del lines[-1]
    return lines


def read_preserved_sections(agents_md_text: str) -> list[dict]:
    """Read the generated AGENTS.md ``## Preserved`` section as
    ``[{title, content}]`` -- the same shape the orchestrator passes back
    as ``extra["preserved"]``. Subsections start at ``### `` headings and
    run to the next `#`/`##`-level heading; deeper headings stay inside
    the subsection content. A `` (preserved)`` title suffix is dropped.
    Inside a fenced code block no heading is recognized, every line is
    content. No section -- an empty list.
    """
    sections: list[dict] = []
    current: dict | None = None
    in_preserved = False
    lines = agents_md_text.splitlines()
    flags = code_fence_flags(lines)
    for raw, in_fence in zip(lines, flags):
        if in_fence:
            if in_preserved and current is not None:
                current["lines"].append(raw.rstrip())
            continue
        stripped = raw.strip()
        m = _HEADING_RE.match(stripped)
        if m:
            level, title = len(m.group(1)), m.group(2).strip()
            if level <= 2:
                if current is not None:
                    sections.append(current)
                    current = None
                in_preserved = level == 2 and title.casefold() == "preserved"
                continue
            if in_preserved and level == 3:
                if current is not None:
                    sections.append(current)
                current = {"title": _strip_preserved_suffix(title), "lines": []}
                continue
            # deeper heading: content of the current subsection
        if in_preserved and current is not None:
            current["lines"].append(raw.rstrip())
    if current is not None:
        sections.append(current)
    return [
        {
            "title": s["title"],
            "content": "\n".join(_trim_blank_lines(s["lines"])),
        }
        for s in sections
    ]


def preserved_section_text(agents_md_text: str) -> str | None:
    """Raw text of the ``## Preserved`` section (subsection headings and
    code fences included, trailing blank lines trimmed), or None when the
    section is absent. Inside a fenced code block no heading is
    recognized, every line is content. Needle/haystack text for the
    disk-vs-render guard.
    """
    lines: list[str] = []
    entered = False
    in_preserved = False
    src = agents_md_text.splitlines()
    flags = code_fence_flags(src)
    for raw, in_fence in zip(src, flags):
        if in_fence:
            if in_preserved:
                lines.append(raw.rstrip())
            continue
        stripped = raw.strip()
        m = _HEADING_RE.match(stripped)
        if m and len(m.group(1)) <= 2:
            if in_preserved:
                break
            in_preserved = (
                len(m.group(1)) == 2
                and m.group(2).strip().casefold() == "preserved"
            )
            if in_preserved:
                entered = True
            continue
        if in_preserved:
            lines.append(raw.rstrip())
    if not entered:
        return None
    return "\n".join(_trim_blank_lines(lines))


def is_generated(agents_md_text: str) -> bool:
    """True when the file starts with the adapter's generated marker: the
    file is generator-owned, so the adopt handover snapshot/audit does not
    apply to it. A template upgrade regenerates such a file by design; its
    hand edits are guarded by the manifest hash conflict, and rules added
    by hand to its Preserved section by the update disk-vs-render check.
    Only a hand-written file (no marker) can lose non-inferable rules in
    the handover.
    """
    for line in agents_md_text.splitlines():
        if line.strip():
            return bool(_GENERATED_MARKER_RE.match(line.strip()))
    return False


def save_snapshot(root: str, agents_md_text: str) -> bool:
    """Write the adopt snapshot ``PRESERVED_SNAPSHOT_NAME`` only if the
    file does not exist yet; return True when written. Never overwrites:
    the first snapshot is the archival copy of the hand-written text, not
    a working file.
    """
    path = Path(root) / PRESERVED_SNAPSHOT_NAME
    if path.is_file():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".scaffold-tmp")
    tmp.write_text(agents_md_text, encoding="utf-8")
    os.replace(tmp, path)
    return True


def _profile_waivers(profile: dict) -> list[dict]:
    return list(profile.get("adopt_waivers") or [])


def _dedupe(items: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out: list[dict] = []
    for item in items:
        key = (item.get("title"), item.get("reason"))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def audit_disk_preserved(
    disk_agents_text: str,
    fresh_agents: str,
    waivers: list[dict] | None = None,
) -> dict:
    """The on-disk ``## Preserved`` section vs the fresh render's: rules a
    human kept in the Preserved section — handed over at init or added by
    hand afterwards — must survive the fresh render. Waivers act the same
    as everywhere. ``ran`` is False (``ok`` True) when the disk file has
    no Preserved section, so the guard is vacuous there.
    """
    needle = preserved_section_text(disk_agents_text)
    if needle is None:
        return {"ran": False, "ok": True, "lost": [], "unused_waivers": []}
    result = lost_lines(
        needle, preserved_section_text(fresh_agents) or "", waivers
    )
    return {"ran": True, **result}


def audit_report(root: str, rendered: dict[str, str], profile: dict) -> dict:
    """Both update guards in one result: snapshot vs fresh render, and the
    on-disk ``## Preserved`` section vs the fresh render's. A guard is
    skipped when its input is missing (no snapshot, no AGENTS.md in the
    render, no Preserved section on disk). Returns ``{ok, lost,
    unused_waivers, checks}``; unused waivers are not fatal.
    """
    waivers = _profile_waivers(profile)
    fresh_agents = rendered.get(AGENTS_MD)
    lost: list[dict] = []
    unused: list[dict] = []
    checks: list[str] = []
    if fresh_agents is not None:
        snapshot = Path(root) / PRESERVED_SNAPSHOT_NAME
        if snapshot.is_file():
            result = lost_lines(
                snapshot.read_text(encoding="utf-8"), fresh_agents, waivers
            )
            checks.append("snapshot-vs-render")
            lost.extend(result["lost"])
            unused.extend(result["unused_waivers"])
        disk = Path(root) / AGENTS_MD
        if disk.is_file():
            result = audit_disk_preserved(
                disk.read_text(encoding="utf-8"), fresh_agents, waivers
            )
            if result["ran"]:
                checks.append("disk-preserved-vs-render")
                lost.extend(result["lost"])
                unused.extend(result["unused_waivers"])
    unused = _dedupe(unused)
    return {
        "ok": not lost,
        "lost": lost,
        "unused_waivers": unused,
        "checks": checks,
    }


def format_error(result: dict) -> str:
    """The Russian ManifestError text: how many rule lines are lost, up to
    20 «[Блок] строка» entries, then the human action. The snapshot is an
    archive, not a working file — never edit it to make the audit pass.
    """
    lost = result.get("lost") or []
    lines = [f"потеряно строк сохраняемых правил: {len(lost)}"]
    for item in lost[:MAX_SHOWN_LOST]:
        lines.append(f"- [{item['block']}] {item['line']}")
    if len(lost) > MAX_SHOWN_LOST:
        lines.append(f"- …и ещё {len(lost) - MAX_SHOWN_LOST}")
    lines.append(
        'Что делать: передай блок дословно в extra["preserved"] при рендере '
        "или заведи отказ в adopt_waivers профиля (title блока + причина) "
        "на гейте человека. Снапшот "
        f"{PRESERVED_SNAPSHOT_NAME} не редактировать."
    )
    return "\n".join(lines)
