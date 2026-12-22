# Brief: <agent name>

**Goal:** <the outcome, in one or two sentences, and why it's wanted>

**Work in:** <this agent's worktree path; run every command from there>

**Files you own:** <same globs as orchestration.json>
Change nothing else. If the task needs another file changed, stop and report which one and why.

**Do not touch:** <frozen files, shared config, anything another agent owns>

**Interface:** <exact signatures, routes, types or file formats shared with other parts. These are fixed. Name the frozen
file that holds them, if there is one. If the interface turns out to be wrong, stop and say so.>

**Read first:** <paths, not pasted contents>

**Already known:** <facts established, approaches ruled out and why>

**Project rules that apply:** <copied in; you may not have the project's instruction files>

**Scratch folder:** <a path only this agent uses>

**Not in scope:** <nearby work to leave alone>

**Done when:** <command> exits 0, and <observable behaviour>

**Report back:**
- files changed
- each command you ran, with its exit code
- anything skipped, unfinished or uncertain, stated plainly
