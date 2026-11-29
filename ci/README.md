# ci: how this repo is tested

`ci/macos-test.sh` is the test. It exits non-zero if any check fails, and it
reports checks it cannot verify (UNV) separately: those neither pass nor fail.

- **Tier 1** runs anywhere: structure, generators, unit tests.
- **Tier 2** needs a logged-in macOS desktop and changes app setup, so it only
  runs inside a virtual machine.

## Hooks

Turn them on once per clone: `ci/install-hooks.sh` (sets `core.hooksPath` to `.githooks`).

| Hook | Runs | Where | Time |
|---|---|---|---|
| pre-commit | Tier 1 (`MACOS_TEST_TIERS=1`) | this Mac, working tree | seconds |
| pre-push | both tiers | a fresh clean-Mac VM, exact pushed commit | about a minute |

The pre-push hook calls `macfactory-gate` from
[macfactory](https://github.com/GiantRavens/macfactory), found via
`$MACFACTORY_GATE`, `PATH`, or a `macfactory` checkout next to this repo. The VM
image and timeout are in `ci/macfactory.conf`; build the image once with
`macfactory bootstrap <GOLDEN>` (it prints its plan first).

On a machine that cannot run the VM test (Intel, Linux, no tart, image disk not
mounted, image not built) the push goes ahead with a loud
`VM tests SKIPPED: <reason>` and how to fix it; set `MACFACTORY_REQUIRED=1` to
block instead. A failed test or a broken VM run blocks the push.
`git commit --no-verify` and `git push --no-verify` bypass on purpose.

GitHub Actions (`.github/workflows/tier1.yml`) runs Tier 1 on a hosted macOS
runner for every push and pull request. Tier 2 needs a VM and runs only in the
pre-push gate.
