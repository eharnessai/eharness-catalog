"""Golden tests for the orchestration target (Task 7): handoff contract.

``ai/orchestration.md`` is opt-in like the process frames: it renders only
with an explicit "orchestration" in profile targets. In ``lead-only`` mode
AGENTS.md gains a short «Роли» section; with ``readiness: mvp`` the file is
skipped and AGENTS.md must not point at it (no dangling pointer).
"""

from conftest import with_lead_only
from generators.harness import AGENT_DIR
from generators.render import TEMPLATE_VERSION, render_all, render_skips


def test_orchestration_opt_in_renders_contract(minimal_profile):
    body = render_all(with_lead_only(minimal_profile), {}, TEMPLATE_VERSION)["ai/orchestration.md"]
    for needle in ("docs-reader", "implementer", "reviewer", "NEEDS_CONTEXT", "SUBMITTED",
                   "ACCEPTED", "CHANGES_REQUESTED", "fixed", "delegated", "escalate",
                   "30 строк"):
        assert needle in body


def test_orchestration_not_rendered_by_default(minimal_profile):
    r = render_all(minimal_profile, {}, TEMPLATE_VERSION)
    assert "ai/orchestration.md" not in r
    assert "## Роли" not in r["AGENTS.md"]


def test_roles_section_short_and_points_to_contract(minimal_profile):
    body = render_all(with_lead_only(minimal_profile), {}, TEMPLATE_VERSION)["AGENTS.md"]
    section = body.split("## Роли\n", 1)[1].split("\n## ", 1)[0]
    assert len([l for l in section.splitlines() if l.strip()]) <= 12
    assert "ai/orchestration.md" in section


def test_lead_only_mvp_roles_section_has_no_dangling_pointer(minimal_profile):
    p = with_lead_only(minimal_profile, readiness="mvp")
    r = render_all(p, {}, TEMPLATE_VERSION)
    assert "ai/orchestration.md" not in r
    assert "ai/orchestration.md" not in r["AGENTS.md"]
    assert any(rec["path"] == "ai/orchestration.md" for rec in render_skips(p))


def test_single_mode_has_no_roles_section(minimal_profile):
    body = render_all(with_lead_only(minimal_profile, mode="single"), {}, TEMPLATE_VERSION)["AGENTS.md"]
    assert "## Роли" not in body


def test_roles_table_renders_in_both_modes(minimal_profile):
    # Controller ruling (Task 7 review): the contract names docs-reader /
    # reviewer / implementer in `single` mode too, so the roles table is
    # not gated by the mode — only the lead-specific prose is.
    lead = render_all(with_lead_only(minimal_profile), {}, TEMPLATE_VERSION)["ai/orchestration.md"]
    single = render_all(with_lead_only(minimal_profile, mode="single"), {}, TEMPLATE_VERSION)["ai/orchestration.md"]
    for body in (lead, single):
        section = body.split("## Роли\n", 1)[1].split("\n## ", 1)[0]
        for role in ("docs-reader", "implementer", "reviewer"):
            assert f"`{role}`" in section
    # §7.1 acceptance sentence after the card-state line: the lead's part
    # is worded per mode (lead-only -> ведущий, single -> основной агент).
    assert "ведущий принимает результат" in lead
    assert "основной агент принимает результат" in single


def test_task_card_has_contract_fields(minimal_profile):
    body = render_all(with_lead_only(minimal_profile), {}, TEMPLATE_VERSION)["docs/tasks/task-card.template.md"]
    for field in ("state", "attempt", "decision_revision", "read_scope", "decisions_fixed",
                  "decisions_delegated", "decisions_escalate", "tokens_in", "rework_rounds",
                  "scope_violations", "owner_interventions", "outcome"):
        assert f"| {field} |" in body


# ── Attempt fencing, redispatch, recovery after compaction ────────────────────

ALL_HARNESSES = ("claude-code", "opencode", "kilo")


def _flat(text):
    """Text with line wraps collapsed: the templates wrap prose at ~70 chars."""
    return " ".join(text.split())


def _agent_files(minimal_profile, role):
    r = render_all(with_lead_only(minimal_profile, harnesses=list(ALL_HARNESSES)), {}, TEMPLATE_VERSION)
    return r["ai/orchestration.md"], {h: r[f"{AGENT_DIR[h]}/scaffold-{role}.md"] for h in ALL_HARNESSES}


def test_report_of_another_attempt_is_rejected(minimal_profile):
    # An attempt id fences stale reports: a report whose `attempt` or
    # `decision_revision` differs from the card is not the current result.
    # The rule lives in the contract and in the lead's own file (compaction
    # may have taken the brief away); the implementer names both in the report.
    contract, leads = _agent_files(minimal_profile, "lead")
    assert "чужим номером попытки (`attempt`)" in _flat(contract)
    assert "`decision_revision`" in contract
    _, implementers = _agent_files(minimal_profile, "implementer")
    for harness in ALL_HARNESSES:
        assert "чужой `attempt`" in _flat(leads[harness]), harness
        assert "номер попытки (`attempt`) и `input_revision`" in _flat(implementers[harness]), harness


def test_redispatch_needs_the_old_writer_stopped(minimal_profile):
    # An attempt id rejects a stale report but does not stop its writer:
    # before a new attempt the lead learns what the abandoned one left, and
    # without confidence that it stopped escalates instead of starting a
    # second writer in the same area.
    contract, leads = _agent_files(minimal_profile, "lead")
    for body in (contract, *leads.values()):
        body = _flat(body)
        assert "попытка брошена" in body
        assert "с новым `attempt`" in body
        assert "второго писателя в ту же область не запускай" in body
        assert "эскалируй владельцу" in body
    assert "не останавливает писателя" in _flat(contract)


def test_docs_reader_returns_working_set_after_compaction(minimal_profile):
    # Pointers alone are not working memory: after compaction (and at
    # session start) docs-reader returns the authoritative working set from
    # the cards — paths instead of file bodies; the lead trusts files only.
    contract, leads = _agent_files(minimal_profile, "lead")
    assert "рабочий набор" in _flat(contract)
    assert "из памяти — ничего" in _flat(contract)
    _, readers = _agent_files(minimal_profile, "docs-reader")
    for harness in ALL_HARNESSES:
        reader = _flat(readers[harness])
        assert "рабочий набор" in reader, harness
        for field in ("decisions_fixed", "decisions_escalate", "attempt", "input_revision"):
            assert f"`{field}`" in reader, (harness, field)
        assert "не урезает" in reader, harness
        lead = _flat(leads[harness])
        assert "рабочий набор" in lead and "из памяти — ничего" in lead, harness
