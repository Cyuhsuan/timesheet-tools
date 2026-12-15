# Hours come from Claude sessions; commits only map the work

A row's hours used to be estimated from commit times: (last − first commit) plus a fixed lead. That missed reading, debugging and discussion, and a single squashed commit always came out as 0.5 h. We now measure each Repo's hours per day from the timestamps of the Claude sessions that ran inside it, because nearly all of the user's work goes through Claude and those timestamps cover the whole working span. Commits keep the two jobs they do well: mapping work to a work item and weighting the split by changed lines.

## Consequences

- Measured hours are per Repo and day, not per branch: worktree branch names in a Claude session rarely match the branch the commits end up on, so the day's hours are shared over its Commit sessions by √(changed lines).
- A day with commits but no Claude session falls back to the commit estimate and is marked as such; this includes dates older than Claude Code's transcript retention.
- A day with Claude sessions but no commits becomes an Unmapped row instead of being dropped.
- Idle gaps over the limit (2 h by default) are left out; a shorter limit removes breaks but also long agent runs with no messages.
- Top-up still fills the day to the Daily target, now covering only what happened away from Claude.
