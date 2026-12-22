---
# A staged draft is the complete proposed node plus one `staging:` block. The agent writes
# drafts here (via `spa kg review`'s stage step) and never edits live nodes mid-analysis.
# A person runs `spa kg review diff|approve|reject <id>`. Approve validates the node against
# its target type, strips the `staging:` block and writes it to `target_node`.
# Reject moves the draft to `_staged/_rejected/` with a note.
#
# Put the draft in a folder named after the target directory, e.g. _staged/findings/<id>.md.
id: my-node
title: <Proposed node title>
type: finding               # must match the type of target_node's directory
last_verified: YYYY-MM-DD
related: []
# ... every field the target type requires ...
staging:
  status: staged            # staged while waiting for review
  change_type: new          # new | update | deprecate
  target_node: log/findings/YYYY-MM-DD-my-node.md   # path relative to knowledge_graph/
  evidence: One line - the query, tool output or source the proposal rests on.
  proposed: YYYY-MM-DD
---

## Summary

The full proposed body, exactly as it should read once approved.
