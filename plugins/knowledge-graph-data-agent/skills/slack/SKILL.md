---
name: slack
description: Format an analysis for a chat channel and deliver it through the approval-gated Slack bridge. Use for "post this to Slack", "format for Slack", "send the summary to the team channel", "Slack version of the review". Dry run is the default; nothing is posted without an explicit confirmation of the exact message.
---

# slack

## When to use

The user wants a finished result shared in a chat channel, or wants a chat-ready version
of a deliverable. The source deliverable must already exist and have passed `spa judge`.

## Gates

1. **Judge first.** The deliverable the message summarises has passed `spa judge`.
2. **Dry run by default.** Always render the message and show it to the user exactly as it
   will be posted, with the target channel. The bridge runs in dry-run mode unless told
   otherwise.
3. **Explicit confirmation.** Post only after the user confirms this message and this
   channel in the current turn ("yes, post it"). A confirmation for an earlier draft does not
   carry over to an edited one.
4. **Configured destinations only.** Channels and webhooks come from the environment (see
   `.env.example`); never type a webhook URL into a command or a message.

## Content rules

- No credentials, connection strings, file system paths, customer identifiers or personal data.
- No raw SQL, stack traces or tool logs in the message body.
- No numbers that are not in the judged deliverable.
- Lead with the answer in one sentence, then at most five bullets of evidence, then one line
  of caveats. Link to the full deliverable instead of pasting it.
- Use the chat platform's markup: `*bold*`, `_italic_`, bullet lines starting with `•` or `-`,
  no markdown tables (use aligned bullets instead).
- Direction markers follow the metric's `direction`: say "improved" or "worsened", not only
  "up" or "down".
- Build the payload with a JSON library, never by string concatenation, so quotes and
  newlines are escaped.

## Steps

1. Draft the message from the judged deliverable.
2. Dry run:

   ```bash
   python scripts/slack_bridge.py post --file "$SPA_HOME/output/fcr_rca_slack.txt"
   ```

   The bridge prints the payload and its digest and posts nothing.
3. Show the rendered message to the user and ask for confirmation.
4. The send itself is the person's step, not yours. Either they run
   `post --file ... --approve <digest>` at their own terminal and answer the `Send? [y/N]`
   prompt, or, if they keep `SPA_SLACK_APPROVAL_KEY` in their own shell, they run
   `token --file ...` and give you the token for `post --file ... --approve <token>`. The
   bridge refuses non-interactive sends without a valid token; do not try to work around it.

   Run `python scripts/slack_bridge.py --help` for the exact flags. In a plugin install use
   `"${CLAUDE_PLUGIN_ROOT}/scripts/spa-python"` to run it.

## Output

The rendered message, the target channel, and either "dry run, not posted" or the bridge's
confirmation that it posted.
