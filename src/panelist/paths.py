"""Every path is resolved here, nowhere else."""

from pathlib import Path

PACKAGE = Path(__file__).resolve().parent  # the panelist package itself (this file is in it)
# The built canvas (canvas.js, index.html) the standalone editor shows. `npm run build` in editor/
# writes it here, inside the package, so an installed panelist carries it like a checkout does.
CANVAS = PACKAGE / "canvas_dist"
PRESETS = PACKAGE / "presets"  # built-in text style presets (package data)
PRESET_SCHEMA = PACKAGE / "schema" / "preset.schema.json"  # JSON Schema of a preset file
