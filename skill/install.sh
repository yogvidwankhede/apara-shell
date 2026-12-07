#!/bin/sh
# Copy the iphone skill into every agent that should know how to drive the phone.
# Run again after editing skill/SKILL.md.
set -e
SRC="$(cd "$(dirname "$0")" && pwd)/SKILL.md"
for d in "$HOME/.claude/skills/iphone" "$HOME/.codex/skills/iphone" "$HOME/.apara/skills/iphone"; do
  mkdir -p "$d" && cp "$SRC" "$d/SKILL.md" && echo "installed: $d/SKILL.md"
done
