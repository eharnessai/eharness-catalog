"""Conduct render wiring tests (conduct Task 2).

``conduct`` is an opt-in target: without it in ``targets`` nothing new
renders and both files (``ai/conduct.md`` and the IR
``.scaffold/conduct.runtime.json``) report a skip record. With the
opt-in the prose regulation renders from the IR built by
``generators.conduct.build_ir`` (the template recomputes nothing), the
IR is serialized deterministically through conduct-runtime.j2, and the
manifest records and retires both paths like any other target.
"""

from __future__ import annotations

import json

from conftest import ADAPTER_VERSION
from generators.conduct import CONDUCT_MD_PATH, build_ir
from generators.enforce import render_check_script
from generators.manifest import read_manifest, update, write_manifest
from generators.paths import CHECK_SCRIPT_NAME, CONDUCT_IR_NAME
from generators.render import (
    GENERATED_PURPOSE,
    MVP_SKIP_REASON,
    TEMPLATE_VERSION,
    measure_context_budget,
    render_all,
    render_skips,
)

# Spec §12 verbatim: one shared reason per file, opt-in half.
CONDUCT_OPT_IN_REASON = (
    "не рендерится по умолчанию: опт-ин — добавь conduct в targets, "
    "если регламент с машинным принуждением нужен"
)
# Spec §12 verbatim: conduct with a skipped task-card is a contradiction.
CONDUCT_TASK_CARD_REASON = "не рендерится: conduct требует task-card"

# Spec §11 exact sentence (one AGENTS.md Session Start line).
AGENTS_CONDUCT_LINE = (
    "Запись — только по карточке в `RUNNING` и в её `write_scope`; "
    "`RUNNING` и `ACCEPTED` ставит владелец; регламент — `ai/conduct.md`."
)

SEVEN_SECTIONS = (
    "Что принуждено и где",
    "Стадии и переходы",
    "Запись",
    "Согласование",
    "Инциденты",
    "Доставка",
    "Связанные файлы",
)


def conduct_profile(
    minimal_profile: dict,
    *,
    harnesses: list[str] | None = None,
    ask: tuple[str, ...] = (),
    machine_deny: bool = False,
    process: bool = False,
    mvp: bool = False,
    skip_task_card: bool = False,
) -> dict:
    """Minimal valid profile with the conduct target opted in."""
    p = {**minimal_profile, "targets": [*minimal_profile["targets"], "conduct"]}
    if harnesses is not None:
        p["harnesses"] = list(harnesses)
    if ask:
        p["conduct"] = {"ask": list(ask)}
    if machine_deny:
        p["forbidden_zones"] = [
            {"path": "vendor", "rule": "do-not-edit", "machine_deny": True}
        ]
    if process:
        p["process"] = {"closure_first": True}
    if mvp:
        p["readiness"] = "mvp"
    if skip_task_card:
        p["target_skips"] = [
            {"target": "task-card", "reason": "карточек задач в репе нет"}
        ]
    return p


def _reasons(profile: dict) -> dict[str, str]:
    return {rec["path"]: rec["reason"] for rec in render_skips(profile)}


# ── Opt-in gate and skip records ─────────────────────────────────────────────


def test_conduct_opt_in_renders_md_and_ir(minimal_profile: dict) -> None:
    rendered = render_all(
        conduct_profile(minimal_profile, harnesses=["claude-code"]),
        {},
        TEMPLATE_VERSION,
    )
    assert CONDUCT_MD_PATH in rendered
    assert CONDUCT_IR_NAME in rendered
    lines = rendered[CONDUCT_MD_PATH].splitlines()
    assert lines[0].startswith("<!-- scaffold: generated v")
    assert "from conduct.j2;" in lines[0]
    assert lines[1].startswith("<!-- single-source: править профиль")
    ir_text = rendered[CONDUCT_IR_NAME]
    ir = json.loads(ir_text)
    assert ir["schema"] == "scaffold-conduct/1"
    # Serialization: json.dumps(indent=2) + exactly one trailing newline.
    assert ir_text.endswith("}\n")
    assert not ir_text.endswith("\n\n")


def test_conduct_not_rendered_by_default(minimal_profile: dict) -> None:
    rendered = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    assert CONDUCT_MD_PATH not in rendered
    assert CONDUCT_IR_NAME not in rendered
    reasons = _reasons(minimal_profile)
    assert reasons[CONDUCT_MD_PATH] == CONDUCT_OPT_IN_REASON
    assert reasons[CONDUCT_IR_NAME] == CONDUCT_OPT_IN_REASON


def test_conduct_mvp_skips_both(minimal_profile: dict) -> None:
    profile = conduct_profile(minimal_profile, mvp=True)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert CONDUCT_MD_PATH not in rendered
    assert CONDUCT_IR_NAME not in rendered
    reasons = _reasons(profile)
    assert reasons[CONDUCT_MD_PATH] == MVP_SKIP_REASON
    assert reasons[CONDUCT_IR_NAME] == MVP_SKIP_REASON


def test_conduct_with_task_card_skipped(minimal_profile: dict) -> None:
    """Conduct reads task cards, so a skipped task-card removes both files;
    AGENTS.md must not dangle a pointer at the regulation."""
    profile = conduct_profile(minimal_profile, skip_task_card=True)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    assert CONDUCT_MD_PATH not in rendered
    assert CONDUCT_IR_NAME not in rendered
    reasons = _reasons(profile)
    assert reasons[CONDUCT_MD_PATH] == CONDUCT_TASK_CARD_REASON
    assert reasons[CONDUCT_IR_NAME] == CONDUCT_TASK_CARD_REASON
    assert "ai/conduct.md" not in rendered["AGENTS.md"]


# ── ai/conduct.md content ────────────────────────────────────────────────────


def test_conduct_md_sections(minimal_profile: dict) -> None:
    body = render_all(
        conduct_profile(minimal_profile, ask=["commit"]),
        {},
        TEMPLATE_VERSION,
    )[CONDUCT_MD_PATH]
    positions = []
    for section in SEVEN_SECTIONS:
        needle = f"## {section}\n"
        assert needle in body, section
        positions.append(body.index(needle))
    assert positions == sorted(positions), "sections out of spec §11 order"
    assert len(set(positions)) == len(SEVEN_SECTIONS)
    # Minimal conduct profile: no ask section, ≤ 80 non-empty lines.
    minimal_body = render_all(
        conduct_profile(minimal_profile), {}, TEMPLATE_VERSION
    )[CONDUCT_MD_PATH]
    assert "## Согласование" not in minimal_body
    assert len([l for l in minimal_body.splitlines() if l.strip()]) <= 80


def test_conduct_md_links_only_rendered_files(minimal_profile: dict) -> None:
    section = (
        render_all(conduct_profile(minimal_profile), {}, TEMPLATE_VERSION)[
            CONDUCT_MD_PATH
        ]
        .split("## Связанные файлы", 1)[1]
    )
    # review has no process data in the fixture -> frame skipped -> no link;
    # orchestration is not opted in -> no link.
    assert "ai/review.md" not in section
    assert "ai/orchestration.md" not in section
    assert "ai/workflow.md" in section
    assert "ai/evidence.md" in section
    assert "docs/tasks/task-card.template.md" in section
    # With process facts the review frame renders and the link appears.
    with_review = render_all(
        conduct_profile(minimal_profile, process=True), {}, TEMPLATE_VERSION
    )[CONDUCT_MD_PATH]
    assert "ai/review.md" in with_review.split("## Связанные файлы", 1)[1]


# ── AGENTS.md wiring ─────────────────────────────────────────────────────────


def test_agents_md_conduct_line_only_with_conduct(minimal_profile: dict) -> None:
    agents = render_all(
        conduct_profile(minimal_profile), {}, TEMPLATE_VERSION
    )["AGENTS.md"]
    assert AGENTS_CONDUCT_LINE in agents
    plain = render_all(minimal_profile, {}, TEMPLATE_VERSION)["AGENTS.md"]
    assert AGENTS_CONDUCT_LINE not in plain
    assert "ai/conduct.md" not in plain
    # MVP: the regulation is skipped, the line must not dangle.
    mvp_agents = render_all(
        conduct_profile(minimal_profile, mvp=True), {}, TEMPLATE_VERSION
    )["AGENTS.md"]
    assert AGENTS_CONDUCT_LINE not in mvp_agents
    assert "ai/conduct.md" not in mvp_agents


def test_conduct_md_in_navigation_and_process_budget(minimal_profile: dict) -> None:
    profile = conduct_profile(minimal_profile)
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    nav = rendered["AGENTS.md"].split("## Navigation\n", 1)[1].split("\n## ", 1)[0]
    assert (
        f"- `{CONDUCT_MD_PATH}` — {GENERATED_PURPOSE[CONDUCT_MD_PATH]}."
    ) in nav
    # The regulation loads on task start: it counts into the process budget.
    budget = measure_context_budget(rendered, profile)
    assert CONDUCT_MD_PATH in budget["process_files"]
    # Without the target: neither navigation line nor process entry.
    plain = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    plain_nav = plain["AGENTS.md"].split("## Navigation\n", 1)[1].split("\n## ", 1)[0]
    assert f"`{CONDUCT_MD_PATH}`" not in plain_nav
    assert CONDUCT_MD_PATH not in measure_context_budget(plain, minimal_profile)[
        "process_files"
    ]


# ── IR rendering ─────────────────────────────────────────────────────────────


def test_ir_render_equals_build_ir(minimal_profile: dict) -> None:
    profile = conduct_profile(
        minimal_profile,
        harnesses=["claude-code", "opencode"],
        ask=["push"],
        machine_deny=True,
    )
    ir_text = render_all(profile, {}, TEMPLATE_VERSION)[CONDUCT_IR_NAME]
    # Parsed document equals the model's build_ir, key order included.
    assert json.loads(ir_text) == build_ir(
        profile, ["vendor"], version=TEMPLATE_VERSION
    )
    # Raw serialization equals the spec §6.3 form: json.dumps(indent=2,
    # ensure_ascii=False, insertion order) plus one trailing newline.
    assert ir_text == (
        json.dumps(
            build_ir(profile, ["vendor"], version=TEMPLATE_VERSION),
            ensure_ascii=False,
            indent=2,
            sort_keys=False,
        )
        + "\n"
    )


def test_ir_marker_is_first_key(minimal_profile: dict) -> None:
    """JSON has no comments: the `generated` key is the contract-3 marker,
    and it must stay the first key of the serialized document."""
    ir = json.loads(
        render_all(conduct_profile(minimal_profile), {}, TEMPLATE_VERSION)[
            CONDUCT_IR_NAME
        ]
    )
    assert list(ir)[0] == "generated"
    assert ir["generated"].startswith(f"scaffold: generated v{TEMPLATE_VERSION} ")
    assert "from conduct-runtime.j2;" in ir["generated"]


def test_render_deterministic(minimal_profile: dict) -> None:
    """Same profile -> byte-identical render, IR included (sha256 manifest
    depends on it)."""
    profile = conduct_profile(
        minimal_profile,
        harnesses=["claude-code"],
        ask=["commit"],
        machine_deny=True,
    )
    assert render_all(profile, {}, TEMPLATE_VERSION) == render_all(
        profile, {}, TEMPLATE_VERSION
    )


# ── Manifest wiring and retire ───────────────────────────────────────────────


def test_manifest_template_and_retire_for_ir(minimal_profile, tmp_path) -> None:
    profile = conduct_profile(minimal_profile, harnesses=["claude-code"])
    root = tmp_path / "client"
    root.mkdir()
    rendered = render_all(profile, {}, TEMPLATE_VERSION)
    rendered[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    write_manifest(str(root), rendered, profile, ADAPTER_VERSION, TEMPLATE_VERSION)
    manifest = read_manifest(str(root))
    templates = {e["path"]: e["template"] for e in manifest["files"]}
    assert templates[CONDUCT_IR_NAME] == "conduct-runtime.j2"
    assert templates[CONDUCT_MD_PATH] == "conduct.j2"
    assert (root / CONDUCT_IR_NAME).is_file()

    # Switching conduct off: update retires both paths from the manifest
    # and leaves the files on disk for a human to delete.
    off = dict(minimal_profile)
    fresh = render_all(off, {}, TEMPLATE_VERSION)
    fresh[CHECK_SCRIPT_NAME] = render_check_script(TEMPLATE_VERSION)
    report = update(str(root), fresh, off, ADAPTER_VERSION, TEMPLATE_VERSION)
    retired = {a.path for a in report.retired}
    assert {CONDUCT_MD_PATH, CONDUCT_IR_NAME} <= retired
    assert (root / CONDUCT_IR_NAME).is_file()
    assert (root / CONDUCT_MD_PATH).is_file()
    manifest = read_manifest(str(root))
    recorded = {e["path"] for e in manifest["files"]}
    assert CONDUCT_IR_NAME not in recorded
    assert CONDUCT_MD_PATH not in recorded


def test_template_version_is_0_5_0() -> None:
    assert TEMPLATE_VERSION == "0.5.0"
