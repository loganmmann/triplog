# TripLog agent rules

Every agent and helper that works in this repository follows these rules.

## Writing or changing code

- Use Claude Code with P-Stack in poteto mode, `/pstack:poteto-mode`, for any work that writes or changes code.
- Do not use P-Stack autopilot or swarm unless Logan asks for it.
- You can skip poteto mode for small read-only work, such as reading files, checking data, or answering a question.

## Every commit

- Commit on a branch, never directly on `main`.
- Keep unrelated changes out of the branch.
- Run `/deslop` on the changes before you commit.
- Run the tests and the dbt checks. Commit only when they pass.

## Before opening a pull request

When the branch is ready, run these four checks on all of the branch's changes:

1. Run `/deslop` to clean up sloppy code.
2. Run `no-comments` to remove unnecessary comments. A reviewer who did not write the code does this.
3. Run `technical-writing` on the pull request description and the commit messages.
4. Run `unslop` on the pull request description and the docs.

Fix what the checks find, then rerun the tests. If you add commits after the checks, run the four checks again before you ask Logan to review.

Use these headings in the pull request description, in this order, and leave out any heading with nothing under it: `## Why`, `## What changed`, `## Scope`, `## Tradeoffs`, `## Blast Radius`, `## Verification`. Under `## Verification`, list each check you ran, what it found, and the test results.

## Checks for specific situations

Use these checks when the work calls for them, or when Logan asks for them at a big milestone:

- `interrogate` has different models review the changes and try to break them. Logan wants a reminder to consider it at big milestones.
- `blast-radius` checks what a change could break outside the files it touches. Logan wants a reminder to consider it at big milestones.
- `architect` settles the design when a change crosses a boundary between parts of the code.
- `arena` builds several attempts at the same brief and merges the best parts.
- `tdd` fixes a bug test-first, when a cheap local test exists.
- `how` explains how existing code works.
- `why` explains why existing code is built the way it is.
- `show-me-your-work` keeps a decision log during long or unattended work.

## Pull requests and main

- Open pull requests for Logan to review.
- Do not merge, and do not push to `main`, unless Logan says so.
- Ask Logan before any destructive action, and before you publish or deploy anything.

## Public content

- Do not put the names of the assistants or agents that work on this project in any public place. That includes files, commit messages, commit authors, pull request titles and descriptions, and comments.
- Never mention your own name or another agent's name in public content.
- Make every commit, and set its author and committer, as Logan's GitHub account, `loganmmann`. Never use an agent's name as an author.
- Open every pull request from Logan's account.
- Do not add `Co-Authored-By` lines or any other credit to an assistant, agent, or AI tool in commit messages or pull requests. Logan is the only author and contributor.
