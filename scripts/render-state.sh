#!/usr/bin/env bash
# Regenerate the two diagrams inside docs/STATE.md from machine.toml.
#
# The page carries the render verbatim between markers, and tests/test_machine.py compares them, so
# this script is a convenience rather than the guarantee: editing the page by hand fails the suite.
set -u
cd "$(dirname "$0")/.." || exit 2

python3 - <<'PY'
import re
import kwf

path = "docs/STATE.md"
with open(path, encoding="utf-8") as f:
    text = f.read()

for name in ("slice", "batch"):
    block = "```mermaid\n%s\n```" % kwf.render_mermaid(kwf.load_machine(), name)
    pattern = re.compile(r"(<!-- BEGIN GENERATED %s -->\n)(.*?)(\n<!-- END GENERATED %s -->)"
                         % (name, name), re.S)
    text, count = pattern.subn(lambda m: m.group(1) + block + m.group(3), text)
    if count != 1:
        raise SystemExit("render-state: %d blocks for '%s', want 1" % (count, name))

with open(path, "w", encoding="utf-8") as f:
    f.write(text)
print("render-state: docs/STATE.md regenerated from machine.toml")
PY
