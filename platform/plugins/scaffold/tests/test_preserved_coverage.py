"""Adopt-handover preservation: snapshot + lost-line audit (client loss).

The orchestrator hands non-inferable sections of a hand-written AGENTS.md
to the render as ``extra["preserved"]``; nothing mechanical checked that
handover, so a client could silently lose rules at init and at every
update. These tests pin the mechanics: the ``.scaffold/preserved/
AGENTS.orig.md`` snapshot (written by ``write_manifest`` itself, never
overwritten, outside the manifest), the lost-line audit that blocks init
and update with ``ManifestError`` before any file lands, waivers
(``profile.adopt_waivers``) as the human's explicit permission to lose a
block and its subblocks, and ``read_preserved_sections`` as the update
source of the preserved list.
"""

import pytest

from generators.manifest import ManifestError, update, write_manifest
from generators.paths import MANIFEST_NAME, PRESERVED_SNAPSHOT_NAME
from generators.preserved import (
    audit_report,
    lost_lines,
    read_preserved_sections,
    save_snapshot,
)
from generators.profile_loader import ProfileError, save_profile
from generators.render import AGENTS_MD_PATH, TEMPLATE_VERSION, render_all

HANDWRITTEN = """\
# Клиентский AGENTS.md

Правила команды, написанные руками.

## Инварианты

- Секреты только через менеджер секретов.

### Деплой

- Деплой только через пайплайн.
"""


def _full_preserved() -> list[dict]:
    """Every block of HANDWRITTEN, the handover the orchestrator owes."""
    return [
        {
            "title": "Клиентский AGENTS.md",
            "content": "Правила команды, написанные руками.",
        },
        {
            "title": "Инварианты",
            "content": "- Секреты только через менеджер секретов.",
        },
        {"title": "Деплой", "content": "- Деплой только через пайплайн."},
    ]


# ── Snapshot: written by init, never overwritten, outside the manifest ──────


def test_snapshot_saved_on_adopt_and_never_overwritten(
    tmp_path, minimal_profile: dict
) -> None:
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()},
    )
    write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    snapshot = tmp_path / PRESERVED_SNAPSHOT_NAME
    assert snapshot.is_file()
    assert snapshot.read_text(encoding="utf-8") == HANDWRITTEN

    # A later init re-renders over a (now generated) AGENTS.md: the archive
    # copy of the original hand-written text stays byte-identical.
    (tmp_path / AGENTS_MD_PATH).write_text("другое содержимое\n",
                                           encoding="utf-8")
    write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    assert snapshot.read_text(encoding="utf-8") == HANDWRITTEN


def test_no_snapshot_no_audit(tmp_path, minimal_profile: dict) -> None:
    """A fresh repo without a hand-written AGENTS.md: init never snapshots
    and never audits; update without a snapshot passes untouched."""
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION,
                          extra={"preserved": []})
    write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    assert not (tmp_path / PRESERVED_SNAPSHOT_NAME).is_file()
    assert (tmp_path / MANIFEST_NAME).is_file()

    report = update(str(tmp_path), rendered, minimal_profile, "0.1.0",
                    TEMPLATE_VERSION)
    assert not (tmp_path / PRESERVED_SNAPSHOT_NAME).is_file()
    assert not report.has_conflicts


def test_init_over_generated_agents_skips_handover_audit(
    tmp_path, minimal_profile: dict
) -> None:
    """A GENERATED AGENTS.md on disk (scaffold marker) is not handover
    content: re-init over it upgrades the file without snapshot or audit —
    a template change is the normal path, not a client loss. Its manual
    edits stay guarded by the manifest hash conflict."""
    first = render_all(minimal_profile, {}, TEMPLATE_VERSION,
                       extra={"preserved": []})
    write_manifest(str(tmp_path), first, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    # simulate a foreign-generation AGENTS.md the render will replace
    old_generation = (
        "<!-- scaffold: generated v0.1.0 from agents-md.j2; "
        "ручные правки обнаруживаются на update -->\n"
        "# Устаревшая генерация\n\nСтрока, которой нет в свежем рендере.\n"
    )
    (tmp_path / AGENTS_MD_PATH).write_text(old_generation, encoding="utf-8")
    write_manifest(str(tmp_path), first, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)  # no ManifestError
    assert not (tmp_path / PRESERVED_SNAPSHOT_NAME).is_file()
    assert ((tmp_path / AGENTS_MD_PATH).read_text(encoding="utf-8")
            == first[AGENTS_MD_PATH])


def test_init_over_generated_agents_blocked_when_preserved_rule_lost(
    tmp_path, minimal_profile: dict
) -> None:
    """The client-loss scenario the whole mechanic exists for: the old
    AGENTS.md was itself generated by a previous template version, its
    Preserved section carries a rule, and the fresh render drops it — init
    must refuse loudly instead of writing the loss silently. Waivers act
    the same as at update; without a waiver nothing is written."""
    old_generation = (
        "<!-- scaffold: generated v0.1.0 from agents-md.j2; "
        "ручные правки обнаруживаются на update -->\n"
        "# Устаревшая генерация\n\n"
        "## Preserved\n\n"
        "### Инварианты\n\n"
        "- Секреты только через менеджер секретов.\n\n"
        "## Navigation\n\n"
        "- `ai/module-index.md` — карта модулей.\n"
    )
    (tmp_path / AGENTS_MD_PATH).write_text(old_generation, encoding="utf-8")
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION,
                          extra={"preserved": []})
    with pytest.raises(ManifestError, match="Секреты"):
        write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                       TEMPLATE_VERSION)
    assert not (tmp_path / MANIFEST_NAME).is_file()
    assert not (tmp_path / "ai/module-index.md").is_file()
    assert ((tmp_path / AGENTS_MD_PATH).read_text(encoding="utf-8")
            == old_generation)

    # Same init with the human's waiver on the block: allowed, files land.
    waived_profile = {
        **minimal_profile,
        "adopt_waivers": [
            {"title": "Инварианты", "reason": "человек решил не переносить"},
        ],
    }
    write_manifest(str(tmp_path), rendered, waived_profile, "0.1.0",
                   TEMPLATE_VERSION)
    assert (tmp_path / MANIFEST_NAME).is_file()


def test_clean_handover_passes(tmp_path, minimal_profile: dict) -> None:
    """Full handover: init succeeds, the snapshot lands, and a re-init with
    the same preserved content audits clean against the snapshot."""
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()},
    )
    skips = write_manifest(str(tmp_path), rendered, minimal_profile,
                           "0.1.0", TEMPLATE_VERSION)
    assert (tmp_path / MANIFEST_NAME).is_file()
    assert (tmp_path / PRESERVED_SNAPSHOT_NAME).is_file()
    # adopt wrote the generated AGENTS.md — nothing preserved-skip here
    assert all(a.path != AGENTS_MD_PATH for a in skips)

    fresh = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()},
    )
    write_manifest(str(tmp_path), fresh, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)  # no ManifestError


# ── Init guard: lost rule lines block write_manifest before any write ───────


def test_adopt_blocked_when_rule_line_missing(
    tmp_path, minimal_profile: dict
) -> None:
    """A snapshot exists (as a first adopt init leaves it) but the fresh
    render drops a preserved rule: ManifestError, nothing written, no
    manifest."""
    save_snapshot(str(tmp_path), HANDWRITTEN)
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION,
                          extra={"preserved": []})
    with pytest.raises(ManifestError, match="Секреты"):
        write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                       TEMPLATE_VERSION)
    assert not (tmp_path / MANIFEST_NAME).is_file()
    assert not (tmp_path / "ai/module-index.md").is_file()
    assert ((tmp_path / AGENTS_MD_PATH).read_text(encoding="utf-8")
            == HANDWRITTEN)


def test_adopt_blocked_when_one_bullet_dropped_inside_passed_block(
    tmp_path, minimal_profile: dict
) -> None:
    """Passing the block heading is not enough: one dropped bullet inside
    the passed content still fails the whole init."""
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    partial = [
        {"title": "Инварианты",
         "content": "- Секреты только через менеджер секретов."},
    ]
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION,
                          extra={"preserved": partial})
    with pytest.raises(ManifestError, match="Деплой только через пайплайн"):
        write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                       TEMPLATE_VERSION)
    assert not (tmp_path / MANIFEST_NAME).is_file()


# ── Waivers: human permission per block + subblocks; unused is not fatal ────


def test_waiver_covers_block_and_subblocks() -> None:
    needle = (
        "## Правила\n"
        "\n"
        "- правило раз.\n"
        "\n"
        "### Деплой\n"
        "\n"
        "- деплой через пайплайн.\n"
    )
    haystack = "# Другой файл\n\nсовсем другой текст.\n"
    result = lost_lines(needle, haystack, [
        {"title": "правила", "reason": "человек решил не переносить"},
    ])
    assert result["ok"] is True
    assert result["lost"] == []
    assert result["unused_waivers"] == []


def test_unused_waiver_reported_not_fatal(
    tmp_path, minimal_profile: dict
) -> None:
    """A waiver matching no block is surfaced by audit_report and does not
    block init."""
    profile = {
        **minimal_profile,
        "adopt_waivers": [
            {"title": "Несуществующий блок", "reason": "не совпал ни с чем"},
        ],
    }
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    rendered = render_all(profile, {}, TEMPLATE_VERSION,
                          extra={"preserved": _full_preserved()})
    write_manifest(str(tmp_path), rendered, profile, "0.1.0",
                   TEMPLATE_VERSION)  # not fatal
    assert (tmp_path / MANIFEST_NAME).is_file()

    audit = audit_report(str(tmp_path), rendered, profile)
    assert audit["ok"] is True
    assert audit["unused_waivers"] == [
        {"title": "Несуществующий блок", "reason": "не совпал ни с чем"},
    ]


def test_waiver_without_reason_rejected_by_profile_validation(
    tmp_path, minimal_profile: dict
) -> None:
    """A waiver is a human decision on the profile gate: the schema demands
    a non-empty reason (and forbids extra fields); profiles without the key
    stay valid."""
    no_reason = {**minimal_profile,
                 "adopt_waivers": [{"title": "Инварианты"}]}
    with pytest.raises(ProfileError, match="reason"):
        save_profile(no_reason, str(tmp_path))

    empty_reason = {**minimal_profile,
                    "adopt_waivers": [{"title": "Инварианты", "reason": ""}]}
    with pytest.raises(ProfileError):
        save_profile(empty_reason, str(tmp_path))

    extra_field = {**minimal_profile,
                   "adopt_waivers": [{"title": "X", "reason": "y",
                                      "why": "z"}]}
    with pytest.raises(ProfileError):
        save_profile(extra_field, str(tmp_path))

    save_profile(minimal_profile, str(tmp_path))  # no key — valid
    valid = {**minimal_profile,
             "adopt_waivers": [{"title": "Инварианты", "reason": "устарело"}]}
    save_profile(valid, str(tmp_path))  # no raise


# ── Update guards: snapshot rules and hand-added Preserved rules survive ────


def test_update_blocked_when_rule_lost(
    tmp_path, minimal_profile: dict
) -> None:
    (tmp_path / AGENTS_MD_PATH).write_text(HANDWRITTEN, encoding="utf-8")
    good = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()},
    )
    write_manifest(str(tmp_path), good, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    manifest_before = (tmp_path / MANIFEST_NAME).read_bytes()
    agents_before = (tmp_path / AGENTS_MD_PATH).read_bytes()

    # The profile drops «Деплой» from the handover: update refuses loudly.
    bad = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()[:2]},
    )
    with pytest.raises(ManifestError, match="Деплой только через пайплайн"):
        update(str(tmp_path), bad, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert (tmp_path / MANIFEST_NAME).read_bytes() == manifest_before
    assert (tmp_path / AGENTS_MD_PATH).read_bytes() == agents_before


def test_update_blocked_when_hand_added_rule_lost(
    tmp_path, minimal_profile: dict
) -> None:
    """Rules a human added to the Preserved section after init are guarded
    by the disk-vs-render check, no snapshot involved."""
    rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": _full_preserved()},
    )
    write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)

    agents_path = tmp_path / AGENTS_MD_PATH
    text = agents_path.read_text(encoding="utf-8")
    marker = "- Деплой только через пайплайн."
    assert marker in text
    agents_path.write_text(
        text.replace(marker, marker
                     + "\n\n### Ручное правило\n\n- добавлено человеком "
                       "после init."),
        encoding="utf-8",
    )
    manifest_before = (tmp_path / MANIFEST_NAME).read_bytes()

    with pytest.raises(ManifestError, match="добавлено человеком"):
        update(str(tmp_path), rendered, minimal_profile, "0.1.0",
               TEMPLATE_VERSION)
    assert (tmp_path / MANIFEST_NAME).read_bytes() == manifest_before


# ── Mechanics: Preserved reading, normalization, comment/heading tolerance ──


def test_read_preserved_sections_roundtrip(minimal_profile: dict) -> None:
    rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": [
            {"title": "Инварианты",
             "content": "- Секреты только через менеджер секретов.\n\n"
                        "#### Деплой\n\n- Деплой только через пайплайн."},
            {"title": "Глоссарий (preserved)",
             "content": "- термин: определение."},
        ]},
    )
    sections = read_preserved_sections(rendered[AGENTS_MD_PATH])
    assert [s["title"] for s in sections] == ["Инварианты", "Глоссарий"]
    assert sections[0]["content"] == (
        "- Секреты только через менеджер секретов.\n\n"
        "#### Деплой\n\n- Деплой только через пайплайн."
    )

    # Roundtrip: feeding the read sections back as extra renders the same
    # Preserved section again — update re-uses the disk list verbatim.
    re_rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION, extra={"preserved": sections}
    )
    assert read_preserved_sections(re_rendered[AGENTS_MD_PATH]) == sections

    # No Preserved section — empty list, not an error.
    assert read_preserved_sections("# Просто текст\n\nстрока.\n") == []


def test_audit_ignores_headings_comments_empty_lines() -> None:
    """Heading lines, whole-line HTML comments and empty lines carry no
    rule content: renaming levels or adding comments loses nothing."""
    needle = (
        "### Правила\n"
        "<!-- служебный комментарий -->\n"
        "\n"
        "- правило раз.\n"
        "\n"
        "### Прочее\n"
        "- правило два.\n"
    )
    haystack = (
        "# Другой документ\n"
        "<!-- scaffold: generated v0.2.0 from agents-md.j2 -->\n"
        "\n"
        "## Правила\n"
        "\n"
        "- правило раз.\n"
        "\n"
        "### Прочее\n"
        "- правило два.\n"
        "<!-- ещё комментарий -->\n"
        "\n"
    )
    result = lost_lines(needle, haystack, [])
    assert result["ok"] is True
    assert result["lost"] == []
    assert result["unused_waivers"] == []


def test_audit_ignores_multiline_html_comment() -> None:
    """An HTML comment may span lines: from the opener without a closer up
    to the line carrying the closer nothing is a rule — the old single-line
    regex turned `<!--` and `-->` into rule lines and produced false
    ManifestError text."""
    needle = (
        "## Правила\n\n"
        "<!--\n"
        "- потерянное правило из комментария\n"
        "-->\n\n"
        "- правило раз.\n"
    )
    haystack = "## Правила\n\n- правило раз.\n"
    result = lost_lines(needle, haystack, [])
    assert result["ok"] is True
    assert result["lost"] == []


def test_waiver_applies_to_all_blocks_with_same_title() -> None:
    """One waiver lifts the check for EVERY block carrying the title (case
    and whitespace do not matter) and their subblocks — duplicates of a
    title do not need duplicate waivers."""
    needle = (
        "## Правила\n\n"
        "- правило раз.\n\n"
        "### Правила\n\n"
        "- вложенное правило.\n\n"
        "## Правила\n\n"
        "- повторная секция с тем же заголовком.\n"
    )
    haystack = "# Другой файл\n\nсовсем другой текст.\n"
    result = lost_lines(needle, haystack, [
        {"title": "  правила ", "reason": "человек решил не переносить"},
    ])
    assert result["ok"] is True
    assert result["lost"] == []
    assert result["unused_waivers"] == []


# ── Code fences (v0.3.0 audit parity with the render side) ──────────────────


def test_audit_treats_heading_inside_code_fence_as_content() -> None:
    """A `#`-line inside a code fence is rule content, not a block heading:
    its text is audited like any other line and cannot vanish silently."""
    needle = (
        "## Правила\n\n"
        "```bash\n"
        "# настройка\n"
        "## Пример заголовка\n"
        "```\n\n"
        "- правило раз.\n"
    )
    fence_line_dropped = (
        "## Правила\n\n"
        "```bash\n"
        "# настройка\n"
        "```\n\n"
        "- правило раз.\n"
    )
    result = lost_lines(needle, fence_line_dropped, [])
    assert result["ok"] is False
    assert any("Пример заголовка" in item["line"] for item in result["lost"]), (
        result["lost"]
    )


def test_read_preserved_sections_not_truncated_by_heading_inside_code_fence() -> None:
    """A `## ` line inside a fence does not end the Preserved section: the
    subsection carries the fence and everything after it."""
    text = (
        "## Preserved\n\n"
        "### Правила\n\n"
        "- правило раз.\n\n"
        "```bash\n"
        "## пример\n"
        "```\n\n"
        "- правило после fence.\n\n"
        "## Navigation\n\n"
        "- `ai/module-index.md` — карта.\n"
    )
    sections = read_preserved_sections(text)
    assert [s["title"] for s in sections] == ["Правила"]
    assert "## пример" in sections[0]["content"]
    assert "- правило после fence." in sections[0]["content"]


def test_update_catches_loss_after_code_fence(
    tmp_path, minimal_profile: dict
) -> None:
    """End-to-end: the on-disk generated AGENTS.md keeps a fenced `## пример`
    plus a rule line after the fence; a fresh render dropping that line must
    raise ManifestError instead of silently losing it."""
    good_content = (
        "- правило раз.\n\n```bash\n## пример\n```\n\n- правило после fence."
    )
    good = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": [{"title": "Правила", "content": good_content}]},
    )
    write_manifest(str(tmp_path), good, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)

    bad_content = "- правило раз.\n\n```bash\n## пример\n```"
    bad = render_all(
        minimal_profile, {}, TEMPLATE_VERSION,
        extra={"preserved": [{"title": "Правила", "content": bad_content}]},
    )
    manifest_before = (tmp_path / MANIFEST_NAME).read_bytes()
    agents_before = (tmp_path / AGENTS_MD_PATH).read_bytes()
    with pytest.raises(ManifestError, match="правило после fence"):
        update(str(tmp_path), bad, minimal_profile, "0.1.0", TEMPLATE_VERSION)
    assert (tmp_path / MANIFEST_NAME).read_bytes() == manifest_before
    assert (tmp_path / AGENTS_MD_PATH).read_bytes() == agents_before


def test_audit_ignores_blank_line_inside_code_fence(
    tmp_path, minimal_profile: dict
) -> None:
    """A blank line inside a code fence is fence formatting, not a rule:
    the haystack set never holds empty lines, so counting the blank would
    make every verbatim-carried block with an empty line a false loss."""
    fence_block = (
        "```python\n"
        "first=1\n"
        "\n"
        "second=2\n"
        "```\n"
    )
    needle = "## Правила\n\n" + fence_block + "- правило раз.\n"
    haystack = "## Правила\n\n" + fence_block + "- правило раз.\n"
    result = lost_lines(needle, haystack, [])
    assert result["ok"] is True, result["lost"]
    assert result["lost"] == []

    # End-to-end: init + update over the verbatim-carried block — no error.
    preserved = [{"title": "Правила", "content": fence_block + "- правило раз."}]
    rendered = render_all(
        minimal_profile, {}, TEMPLATE_VERSION, extra={"preserved": preserved}
    )
    write_manifest(str(tmp_path), rendered, minimal_profile, "0.1.0",
                   TEMPLATE_VERSION)
    fresh = render_all(
        minimal_profile, {}, TEMPLATE_VERSION, extra={"preserved": preserved}
    )
    report = update(str(tmp_path), fresh, minimal_profile, "0.1.0",
                    TEMPLATE_VERSION)
    assert not report.has_conflicts
