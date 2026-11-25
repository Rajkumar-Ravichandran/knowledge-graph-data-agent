---
description: Check that the data agent's environment works and report each check with a fix
---

Run the environment health check and report the result. Read-only: do not install,
upgrade or change configuration unless the user asks after seeing the report.

1. Run the doctor:

   ```bash
   spa doctor
   ```

   In a plugin install, run `"${CLAUDE_PLUGIN_ROOT}/scripts/spa" doctor`. The first run of the
   plugin launcher creates its virtual environment; say so if it takes a minute.
2. Validate the knowledge graph:

   ```bash
   spa kg validate
   ```

3. If the doctor reports a missing demo database, suggest `spa data generate`.
4. If it reports a warehouse configuration problem, load the `warehouse` skill. Name the
   missing environment variables; never print their values.

Report a table of checks (Python and dependencies, knowledge graph, warehouse backend, demo
data, scratch and output directories) with pass, warning or fail, and the fix for each non-pass.
