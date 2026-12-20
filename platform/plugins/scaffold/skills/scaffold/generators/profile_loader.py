"""Load, validate, and save the scaffold profile (Contract 1).

``load_profile`` reads scaffold.profile.yaml and validates it against
scaffold.profile.schema.yaml (jsonschema Draft 7), then runs cross-field
checks the schema cannot express. ``save_profile`` is the init gate path:
the draft profile (scan + interview result) is written to the client repo
root BEFORE human review — the human reads and edits the file, not the chat.
Collects ALL violations before failing, with jq-style field paths.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import jsonschema
import yaml

from generators.harness import unsupported_capabilities
from generators.paths import PROFILE_NAME

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "scaffold.profile.schema.yaml"

# Capability names = keys of render.TARGET_PATHS plus opt-ins (claude-shim,
# module-agents). Duplicated literally (not imported) to keep this module
# importable without the jinja2 render chain.
KNOWN_TARGETS = (
    "agents-md", "module-index", "contracts-map", "docs-map", "risks",
    "owners", "build", "testing", "claude-shim", "module-agents",
    "granularity", "workflow", "review", "evidence", "task-card",
    "orchestration", "conduct",
)

# Harness capabilities that cannot be made mandatory via
# harness_enforcement: the capability table marks their delivery there
# ``unsupported`` or ``prose`` — neither is ever CI-verifiable. ``harness``
# imports only the standard library, so this keeps the loader importable
# without the jinja2 render chain. Read at validation time (see
# _check_harness_enforcement), never bound at import: a table that changes
# between import and load must be honoured.


class ProfileError(ValueError):
    """Scaffold profile failed schema validation or cross-field checks."""


def _atomic_write(path: Path, content: str) -> None:
    # Same pattern as generators/manifest._atomic_write; kept local so the
    # loader stays importable without the jinja2 render chain.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".scaffold-tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _jq_path(error: jsonschema.ValidationError) -> str:
    """Format a jsonschema error location as a jq-style path ($-rooted)."""
    parts = list(error.absolute_path)
    if error.validator == "required":
        # jsonschema reports `required` at the parent node; surface the missing
        # field in the path so it reads $.stack.commands.build, not $.stack.commands
        match = re.search(r"'([^']+)' is a required property", error.message)
        if match:
            parts.append(match.group(1))
    if error.validator == "additionalProperties":
        # Same parent-node problem: name the offending property so the path
        # reads $.testing.notes, not $.testing.
        match = re.search(r"\('([^']+)' was unexpected\)", error.message)
        if match:
            parts.append(match.group(1))
    if not parts:
        return "$"
    return "$." + ".".join(str(p) for p in parts)


def _read_yaml(path: Path):
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _check_mode(profile: dict) -> list[str]:
    mode = (profile.get("meta") or {}).get("mode")
    if mode is None or mode == "":
        return ["$.meta.mode: required, must be one of augment | adopt"]
    return []


def _check_targets(profile: dict) -> list[str]:
    targets = profile.get("targets") or []
    if not any(t in KNOWN_TARGETS for t in targets):
        return [
            f"$.targets: must contain at least one known target {list(KNOWN_TARGETS)},"
            f" got {targets!r}"
        ]
    return []


def _check_docs_map(profile: dict) -> list[str]:
    """docs_layout == existing means the repo HAS a map; its path is known
    from the scan and must be recorded (ISSUES #4) — Navigation links to it."""
    conventions = profile.get("conventions") or {}
    if conventions.get("docs_layout") != "existing":
        return []
    if not (conventions.get("docs_map_path") or "").strip():
        return [
            "$.conventions.docs_map_path: required when docs_layout is"
            " 'existing' — путь существующей карты документации (из скана)"
        ]
    return []


def _check_skip_forbidden(profile: dict) -> list[str]:
    """Skip zones must not overlap forbidden_zones (same path or nested)."""
    forbidden = [zone.get("path", "") for zone in profile.get("forbidden_zones") or []]
    errors = []
    for skip_path in profile.get("skip") or []:
        skip_norm = str(skip_path).strip("/")
        for zone_path in forbidden:
            zone_norm = str(zone_path).strip("/")
            if not skip_norm or not zone_norm:
                continue
            if skip_norm == zone_norm or skip_norm.startswith(
                zone_norm + "/"
            ) or zone_norm.startswith(skip_norm + "/"):
                errors.append(
                    f"$.skip[{skip_path!r}]: intersects forbidden_zones path"
                    f" {zone_path!r} — a zone cannot be both forbidden and skipped"
                )
    return errors


def _check_harness_enforcement(profile: dict) -> list[str]:
    """A capability made mandatory on a harness that cannot deliver it
    (delivery is unsupported) is an unsatisfiable requirement — reject it
    naming the capability, so the human fixes the profile at the gate."""
    errors = []
    unsupported = unsupported_capabilities()
    for entry in profile.get("harness_enforcement") or []:
        harness = entry.get("harness")
        for capability in entry.get("capabilities") or []:
            if capability in unsupported.get(harness, ()):
                errors.append(
                    f"$.harness_enforcement[{harness!r}].capabilities:"
                    f" mandatory capability '{capability}' is unsupported on"
                    f" harness '{harness}' (no CI-verifiable delivery) — it"
                    " cannot be made mandatory there"
                )
    return errors


def _check_conduct(profile: dict) -> list[str]:
    """Conduct opt-in gate, loader half (schema allOf covers the other
    half): the machine write gate reads task cards, so a conduct section
    without the target is a contradiction, and skipping task-card under
    an active conduct removes the very cards the gate reads."""
    errors = []
    targets = profile.get("targets") or []
    conduct = profile.get("conduct")
    if conduct is not None and "conduct" not in targets:
        errors.append(
            "$.conduct: секция conduct задана без таргета conduct в"
            " targets — добавь conduct в targets или убери секцию"
        )
    if "conduct" in targets:
        skipped = {
            entry.get("target") for entry in profile.get("target_skips") or []
        }
        if "task-card" in skipped:
            errors.append(
                "$.target_skips[task-card]: conduct требует task-card —"
                " машинный гейт записи читает карточки задач, скипнутый"
                " task-card conduct не работает"
            )
    return errors


def _schema_violations(profile) -> list[str]:
    schema = _read_yaml(SCHEMA_PATH)
    validator = jsonschema.Draft7Validator(schema)
    return [
        f"{_jq_path(err)}: {err.message}" for err in validator.iter_errors(profile)
    ]


def save_profile(profile: dict, root: str) -> Path:
    """Validate the draft profile against the schema and write it atomically.

    Init gate path: the scan + interview draft becomes
    ``.scaffold/scaffold.profile.yaml`` in the client repo BEFORE human
    review, so the person edits a file, not a chat. The draft must already
    contain ``meta.mode`` — the schema requires it (mode is decided during
    the interview, before this gate), so a mode-less draft fails here.
    This validation is schema-only; ``load_profile`` adds the cross-field /
    mode-consistency layer on top.

    Returns the written path. Raises ProfileError on schema violations,
    writing nothing.
    """
    violations = _schema_violations(profile)
    if violations:
        raise ProfileError(
            "invalid scaffold profile draft:\n"
            + "\n".join(f"- {v}" for v in violations)
        )
    path = Path(root) / PROFILE_NAME
    _atomic_write(path, yaml.safe_dump(profile, sort_keys=False, allow_unicode=True))
    return path


def load_profile(path: str) -> dict:
    """Load and validate a scaffold profile. Returns the profile dict.

    Raises ProfileError with every violation found (schema + cross-field),
    each on its own line, paths in jq style.
    """
    profile_path = Path(path)
    if not profile_path.is_file():
        raise ProfileError(f"scaffold profile not found: {path}")

    try:
        profile = _read_yaml(profile_path)
    except yaml.YAMLError as exc:
        raise ProfileError(f"invalid YAML in {path}: {exc}") from exc

    violations = _schema_violations(profile)

    if isinstance(profile, dict):
        violations.extend(_check_mode(profile))
        violations.extend(_check_targets(profile))
        violations.extend(_check_docs_map(profile))
        violations.extend(_check_skip_forbidden(profile))
        violations.extend(_check_harness_enforcement(profile))
        violations.extend(_check_conduct(profile))

    if violations:
        raise ProfileError(
            f"invalid scaffold profile {path}:\n"
            + "\n".join(f"- {v}" for v in violations)
        )
    return profile
