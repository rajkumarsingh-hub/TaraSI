# Tara diagnostics

Tara appends local records to `~/.tara/diagnostics.jsonl` (or
`$TARA_DATA_DIR/diagnostics.jsonl` when configured). The existing video timeline
remains in `video-generation-runs.jsonl`; parallel scheduler events also remain
in the video projects database.

Records include timestamps, operations, task and run IDs when available,
exception types, messages and full Python tracebacks. Local tool output and
exit codes are recorded for video rendering and scene operations. Native
broker errors and panic backtraces are recorded in the same file. Known
credential patterns are redacted. Logs are local and can contain file paths
and tool output; review them before sharing.

The file is append only and is not automatically rotated. Archive or remove
it when Tara is closed if it grows too large. Earlier runs cannot recover
exception details that were never recorded.
