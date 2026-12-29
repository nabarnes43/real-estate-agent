# How we work on this agent

A small version of how Follicle tracks work: levels, a ranked task list, naming, and a few rules. No blocks, experiments or time tracking. The live list is [TASKS.md](TASKS.md).

## The levels

| Level | What it is | Example |
| --- | --- | --- |
| Goal | What the agent is for. Rarely changes | Find a house or 2-4 unit building in Atlanta that covers itself, and tell me daily |
| Epic | One capability we build. Numbered A1, A2... | A3: West-side watch list |
| Task | One concrete step, small enough to finish and check in a session | A3.2 West map on the west page |

Repeating work (the daily run, weekly comps refresh) is not a task. It lives in `scripts/daily_run.ps1` and the README. Tasks are one-time.

## Rules

1. **One ranked list.** `TASKS.md` has an Open table sorted by Rank (1 = next). Rank is the only priority; reordering means changing Rank, never rewriting the task. New work goes in at the rank it deserves, with a one-line reason.
2. **Bugs are ranked with features**, by impact (a wrong number that could cost money beats a nicer page), not by whether a fix is easy. Bugs live under epic A0 and never close.
3. **Every task has a "Done when"** line you can check (a command that prints the right thing, a page that shows it, an email that arrives). If it can't be checked, it isn't a task yet.
4. **Every number has a real source.** A new assumption goes in `agent/analysis/underwrite.py` with its source in a comment, and in the README assumptions table. No guessed constants.
5. **Plan, then build, then check live.** For anything touching the daily run or the email, run it for real (`scripts/daily_run.ps1 -Force -SkipSearch`) and look at the result before calling it done. Tests that only parse code are not enough.
6. **Done means written down.** When a task finishes, move its row to Done with the date and the commit, and fix the README if behaviour changed.
7. **Commit and push only when asked.** Never commit anything from `data/`, `debug/`, `.auth/` or `.env`: MLS data and keys stay local (the repo is public).
8. **Don't guess pronouns, names or emails into the repo.** Personal details live in git-ignored `data/profile.json`.

## Naming

- Tasks start with the kind of work: `Build:` (new capability), `Fix:` (bug), `Check:` (look at a result and decide), `Decide:` (needs the owner's call).
- Epics: `A<number>: plain name`. Tasks: `A<epic>.<n>`.
- Statuses: Open, In progress, Blocked (say what it waits on), Done.

## Priority order, in practice

1. Wrong or misleading numbers, and anything that breaks the daily run or email.
2. Things the owner is waiting on (asked for, not yet delivered).
3. Data we can only collect now (history, snapshots), because it can't be recovered later.
4. Better coverage (more areas, more property types).
5. Polish.

## Where things live

- The task list: `TASKS.md`. How it runs: `README.md`. How we work: this file.
- Assumptions and sources: `agent/analysis/underwrite.py` and the README table.
- The daily job: `scripts/daily_run.ps1` (Windows Task Scheduler, 7:30 AM).
