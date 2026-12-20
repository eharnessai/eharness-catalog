#!/usr/bin/env bash
# install.sh — install the scaffold plugin's skill for one agent runtime.
#
# Usage:
#   ./install.sh --runtime claude-code|opencode|kilo|dsh|all [--copy] [--force]
#
#   ./install.sh --runtime kilo          # link + register the path in kilo.jsonc
#   ./install.sh --runtime opencode --copy   # copy instead of symlink
#   ./install.sh --runtime dsh --force       # replace a foreign directory
#
# Runtime actions:
#   claude-code : claude plugin marketplace add <this dir> and install scaffold@scaffold-dev
#   opencode    : link the skill into ~/.config/opencode/skill
#   kilo        : link into ~/.agents/skills, then scripts/kilo_paths.py add
#   dsh         : link into ~/.agents/skills
#
# Idempotent: safe to re-run. Links keep updating with `git pull`.
set -u

RUNTIME=""
MODE=""
FORCE=0

case "${OSTYPE:-}" in
  msys*|mingw*) DEFAULT_MODE="copy" ;;   # MSYS ln -s actually copies; be explicit
  *)            DEFAULT_MODE="link" ;;
esac

usage() { sed -n '2,18p' "$0"; exit 0; }

while [ $# -gt 0 ]; do
  case "$1" in
    --runtime) RUNTIME="${2:?}"; shift 2 ;;
    --copy) MODE="copy"; shift ;;
    --link) MODE="link"; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage ;;
    *) echo "unknown arg: $1 (-h for help)"; exit 2 ;;
  esac
done

[ -n "$RUNTIME" ] || { echo "no --runtime given (-h for help)"; exit 2; }

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="${HERE}/skills/scaffold"
MODE="${MODE:-$DEFAULT_MODE}"

fail=0

install_skill() { # $1 = target base dir; installs scaffold under it
  dst="$1/scaffold"
  if [ -e "$dst" ] || [ -L "$dst" ]; then
    ours=0
    if [ -L "$dst" ] && [ "$(readlink "$dst" 2>/dev/null)" = "$SRC" ]; then ours=1; fi
    if [ "$ours" = 1 ]; then
      if [ "$MODE" = "copy" ]; then
        rm "$dst"   # never copy THROUGH our own symlink - it would dump into the catalog
      fi
    elif [ "$FORCE" = 1 ]; then
      rm -rf "$dst"
    else
      echo "skip: $dst exists (use --force to replace)"
      return 1
    fi
  fi
  mkdir -p "$1"
  if [ "$MODE" = "link" ]; then
    if ln -sfn "$SRC" "$dst"; then echo "linked: $dst -> $SRC"; else echo "FAILED: link $dst"; return 1; fi
  else
    if cp -a "$SRC" "$dst"; then echo "copied: $dst"; else echo "FAILED: copy $dst"; return 1; fi
  fi
}

register_kilo_path() { # $1 = skills dir to add to kilo.jsonc via kilo_paths.py
  PY="$(command -v python3 || command -v python || true)"
  if [ -z "$PY" ]; then
    echo "note: python not found - add \"$1\" to skills.paths in ~/.config/kilo/kilo.jsonc"
    return 1
  fi
  # kilo_paths.py prints its own manual snippet on any refusal; no silent success.
  if "$PY" "${HERE}/scripts/kilo_paths.py" add "$1"; then :; else
    echo "kilo_paths.py failed - fix skills.paths in ~/.config/kilo/kilo.jsonc as printed above"
    return 1
  fi
}

case "$RUNTIME" in
  all) runtimes="claude-code opencode kilo dsh" ;;
  *)   runtimes="$RUNTIME" ;;
esac

for rt in $runtimes; do
  case "$rt" in
    claude-code)
      echo "== claude-code (plugin marketplace) =="
      if command -v claude >/dev/null 2>&1; then
        claude plugin marketplace add "$HERE" \
          && claude plugin install scaffold@scaffold-dev \
          && echo "scaffold installed from the scaffold-dev marketplace" \
          || echo "claude CLI rejected marketplace/plugin steps - use the manual commands below"
      else
        echo "claude CLI not found - use the manual commands below"
      fi
      cat <<EOF
Manual (paste into Claude Code):
  /plugin marketplace add ${HERE}
  /plugin install scaffold@scaffold-dev
EOF
      ;;
    opencode) install_skill "${HOME}/.config/opencode/skill" || fail=1 ;;
    dsh)      install_skill "${HOME}/.agents/skills" || fail=1 ;;
    kilo)
      if install_skill "${HOME}/.agents/skills"; then
        register_kilo_path "${HOME}/.agents/skills/scaffold" || fail=1
      else
        fail=1
      fi
      ;;
    *) echo "unknown --runtime $rt"; exit 2 ;;
  esac
done

echo
echo "Done. Skills activate automatically when a task matches their SKILL.md description."
exit $fail
