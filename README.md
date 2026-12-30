![Worktree Crew](assets/cover.svg)

# Worktree Crew

**Give each worker a clean copy of the same Git commit.** Two or three people or agents can work side by side without editing the same checkout. Before cleanup, Worktree Crew checks every copy for changes that need to be kept.

**[Download ZIP](../../releases/download/v1.0.0/worktree-crew-1.0.0.zip)** &nbsp; · &nbsp; [SHA-256](../../releases/download/v1.0.0/SHA256SUMS.txt) &nbsp; · &nbsp; [Release notes](../../releases/tag/v1.0.0)

**One Python file** · **No third-party packages** · **No automatic merges**

## How can two people edit the same file independently?

Two designers want to try different checkout layouts. Give each a separate folder. They can both edit the same template and compare screenshots against a shared starting point. If either folder still contains edits, the cleanup check stops.

- **Parallel debugging** — Let one person reproduce a bug while another tries a fix. Keep the original failing version available for comparison.
- **Independent review** — Give a reviewer a clean checkout for baseline tests while a developer experiments in another folder.

> [!TIP]
> Use a clean disposable Git project for [the two-worker walkthrough](#try-a-two-worker-run). Add a text file to one folder and run `inspect` to see it flagged.

The folders share Git history. Save the work you want to keep and decide what to merge yourself.

## Compare two navigation designs from the same starting point

Switching branches in one folder can mix preview files from two designs. A leftover screenshot may show yesterday’s menu even though the source code has changed.

**Worked example** — Create two working folders from the same clean commit. Try a sidebar in one and a top menu in the other. Save each preview locally. Inspect both folders before cleanup. Even an ignored screenshot in one folder should block automatic cleanup for the run. Preserve the preferred changes and review both folders by hand.

**What you gain** — Compare the recorded starting commit and both previews. You can tell which files belong to each design and keep unfinished work available.

**When to keep it simple** — For a single edit, stay in your usual checkout. The folders share Git history and configuration.

[Compare related tools](../../../genesis-suite/blob/codex/initial-release/TOOLS.md) · [Test against your current workflow](../../../genesis-suite/blob/codex/initial-release/WORKFLOWS.md)

## Try a two-worker run

Use Python 3.10 or newer and a recent Git release. Save `workspaces.py` outside the project. From the folder containing the script, replace `./project` with the path to a trusted, clean Git repository.

```sh
python workspaces.py create --repo ./project --run issue-42 --workers 2
```

Read the **workers** array in the JSON response. Assign the first path to the person fixing a bug and the second to the person writing a regression test. Both start on detached HEAD at the reported **base** commit. The original checkout stays in place.

| Command | Result |
| --- | --- |
| `create` | Creates separate checkouts and a local receipt. Each run needs a new ID. |
| `inspect` | Checks the receipt, base and worker directories without removing them. |
| `finish` | Removes unchanged checkouts after all pass inspection. Retains the receipt and a completion record. |

For a dry run, leave both copies untouched. Stop all workers and any processes writing into their directories. Run these commands in order.

```sh
python workspaces.py inspect --repo ./project --run issue-42
python workspaces.py finish --repo ./project --run issue-42
```

**Expected result** — `inspect` returns `unchanged` and `finish` returns `finished`. Both use exit code 0. A blocked operation returns an error on standard error and a nonzero exit code.

## What happens when someone edits a file?

An edit in just one checkout blocks cleanup for the whole team at preflight. The same applies to staged or untracked work, ignored files, empty folders, a moved base commit, changed HEAD history, locked workers and unexpected receipt contents.

**Keep changed worktrees for manual integration.** Use `git worktree list` to locate them. Review each worker's changes, including ignored files. Give valuable detached commits a branch before integrating them. After preserving the work, manage those checkouts with Git. Worktree Crew has no force option.

## Operating limits

- Worktrees share the Git object database, refs and configuration. They isolate directories only. Use trusted repositories and trusted workers.
- Keep the original checkout clean. Existing ignored files there stay in place. Worker copies start from committed files. The tool rejects tracked symbolic links, submodules and disabled reflogs.
- Every inspection reads the checkout contents. Large binary files take longer. Keep all writers stopped throughout cleanup. Git removes checkouts in sequence, so an interruption can leave a partial run. If creation or cleanup is interrupted, use `git worktree list` and review remaining copies by hand.
- The run folder sits next to the project. Keep receipts local. They contain absolute paths and file fingerprints.

## Run the tests

```sh
python -B -m unittest -v test_workspaces
```

The suite builds disposable Git repositories, including a project with spaces in its name. It also tests an edit deliberately hidden from `git status`.
