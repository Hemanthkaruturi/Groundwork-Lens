"""Bundled GroundWork engine (standard library only)."""

ENGINE_VERSION = "0.1.30"
SCHEMA_VERSION = "1.0"
# Raised when the export's output changes without a new engine release, so Lens
# re-exports commits it already read instead of showing snapshots made by older code.
EXPORT_REVISION = 3
