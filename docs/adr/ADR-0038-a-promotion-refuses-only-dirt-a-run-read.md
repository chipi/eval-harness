# ADR-0038 — A promotion refuses only the dirt a run read

**Status:** Accepted (owner, 2026-12-27), with RFC-044; built in 0.9.0.
**Date:** 2026-12-27
**Detail:** [RFC-044](../rfc/RFC-044-items-an-adapter-can-trust.md) (H), [ADR-0033](ADR-0033-surfaces-call-the-core.md)
(the core is the one place a rule lives)

## Context

A run records the commit it was made from and whether the tree was dirty (`build.dirty`: what `git status --porcelain` says, less
untracked run output). A promotion refuses a dirty run, because a ref that does not describe what ran cannot name the baseline.
The rule is blunt: any change in the tree, read or not. Recce's benchmark (issue #79) kept a reporting script beside its adapter;
editing it, or adding a new one, made every later run dirty and every promotion refuse, though the run never opened the file.
The way out, `--allow-dirty`, loosens the check for every file at once, the one that mattered included.

## Decision

- **`build.dirty` stays what git says of the tree.** A run also records `build.dirt_read`: the changed paths (the lines
  `filter_dirt` keeps) among the files the run read, and `build.dirt_count`, how many paths were changed.
- **What a run read is observed, not guessed.** A `sys.addaudithook` (PEP 578) records, while a command runs, every `open`, `import`
  and `exec` of a file, the program and arguments of every process started, and a `sqlite3.connect` or `ctypes.dlopen`; and at the
  end the project's modules in `sys.modules` count as read (an editable harness installed from inside the project is read like any
  project file). A hook cannot be removed, so it is installed once per process and records only while a command runs; it does no
  I/O (a flag test, a set add) and resolves paths once, at the end. Its cost on a 200-item echo run is within the run-to-run noise.
- **An adapter declares what a child process of its own reads**: `READS = [...]`, paths from the project's root; a directory counts
  every changed file under it. They join the set.
- **A resume adds its process's reads to the stopped run's, never replaces them**, and a run that was dirty when it stopped stays
  dirty when it is resumed on a clean tree (the edit was committed between): its `dirt_read` is the stopped run's, or `dirt_unobserved`
  when that recorded none. A replay's code is imported from
  `.build/code/<id>/`, pinned by its commit, and git ignores that folder, so it is never changed. A re-score's record carries its
  parent's `dirt_read` plus what the re-score read (its scorer file and what that imports).
- **A promotion of a dirty run refuses only when `dirt_read` is not empty**, or when the run does not say what it read: no
  `dirt_read` (a run made before 0.9.0), or `dirt_unobserved` (the hook could not be installed or raised; git could not name the
  project's top folder; the run it resumed recorded none; a path git quotes with escapes cannot be matched). `--allow-dirty` stays
  as it was. `evh label from-run` keeps refusing every dirty run: this changes the promotion of a baseline and nothing else.
- **Every answer that says a run is dirty says which**: "dirty: N files it did not read", or the paths it read, or that it
  recorded none (`run list`, `run compare`, the refusals).

## Consequences

- Recce's case, a script the run never opened, promotes without `--allow-dirty`, and the baseline records the build's `dirt_read`
  and `dirt_count`.
- A modified config, module, or script the run read is still refused, and now says which file.
- **The limit: an undeclared read of a child process is not seen.** An adapter that runs another program, which reads a changed
  file the adapter neither names in the command nor declares in `READS`, is promoted as a run that read nothing changed. INTEGRATION
  says so and says to declare it. A command's own arguments are matched against the changed paths, loosely (a word, the part after
  `=`, a directory), so most programs that take their input as a path are caught without a declaration.
- Every uncertainty fails closed: it refuses the promotion as before, and the record says why. The cost is a refusal that more
  care would have avoided, and the way out is the flag, as before.
- A gate changed: this is the owner's choice of 2026-12-27, recorded here. Runs written by 0.8.x and earlier 0.9 builds have no
  `dirt_read` and are refused as before.

## Alternatives

- **Refuse any dirty run (as before).** Safe and blunt; the flag taught people to pass `--allow-dirty` always.
- **`sys.modules` after the run.** Misses a file opened and not imported, and a process started; kept only as an addition.
- **Trace with `strace` or `ptrace`.** Sees a child's reads, and needs a privilege and a platform the harness does not assume.
- **Hash the files the run read and store the hashes.** Answers "which version", not "was it committed", and needs the same
  observation.
- **Accept a baseline's `--allow-dirty` per path.** A flag that names files is a longer flag; the run knows which it read.
