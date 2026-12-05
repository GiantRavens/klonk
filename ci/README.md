# How klonk is tested

All of klonk's checks live in one script, `ci/macos-test.sh`. Each check
reports one of three results. It passes, it fails, or it reports that it could
not be verified, which is marked UNV. An unverifiable check is neither a pass
nor a failure: it means the test had no honest way to know. The script exits
with an error if any check fails, and only then.

The checks come in two tiers.

**Tier 1** runs on any Mac and needs nothing but the repository and a
standalone `lua`. It confirms that the Spoon is present and declares a version,
counts the keyboard sound sets and ambient sounds, and runs the unit tests in
`tests/`. One of them, `ambient_mix_test.lua`, adds every bundled ambient sound
to the mix one at a time and checks that each one plays while the others keep
playing. Another, `settings_actions_test.js`, needs `node`: it operates the
Settings page and checks that Klonk has a handler for every action the page can
send.

**Tier 2** tests klonk the way a user meets it. It follows the documented
install steps, copying the Spoon into `~/.hammerspoon/Spoons/`, then restarts
Hammerspoon and exercises klonk's features inside the running app. Because it
rewrites the Hammerspoon setup, it runs only inside a virtual machine, never on
your working Mac. A few features cannot be checked there and report UNV rather
than fail: sound playback needs a real audio device, and the keyboard taps need
the Accessibility permission a user grants by hand on first run.

## The hooks

Git runs this repository's hooks only after you turn them on, which you do once
for each clone by running `ci/install-hooks.sh`. That script tells git to use
the hooks kept in `.githooks/`.

| Hook | What it runs | Where it runs | How long |
|---|---|---|---|
| pre-commit | Tier 1 (`MACOS_TEST_TIERS=1`) | on your own Mac, against your working files | a few seconds |
| pre-push | both tiers | in a fresh virtual Mac, against the exact commits being pushed | about a minute |

The pre-commit hook tests your working files, so edits you have not staged
still count. The pre-push hook is stricter: it tests a fresh export of each
commit you are about to push, so the result describes exactly what will reach
GitHub.

The pre-push hook hands its work to `macfactory-gate`, which comes from
[macfactory](https://github.com/GiantRavens/macfactory). The hook looks for it
in `$MACFACTORY_GATE`, then on your `PATH`, and then in a `macfactory` folder
next to this repository. The file `ci/macfactory.conf` names the virtual
machine image the test uses, `clean-mac-27.2-hammerspoon`, and how long it may run. You build
that image once with `macfactory bootstrap clean-mac-27.2-hammerspoon`, which shows you its plan
before it does anything.

If the test fails, or the virtual machine breaks down, the push stops. Some
machines cannot run the test at all, because they are not Apple-silicon Macs,
or tart is missing, or the disk holding the image is not connected, or the
image has not been built yet. On those machines the hook says plainly that the
test was skipped, explains how to make it run, and lets the push go ahead. If
you would rather such a push stopped, set `MACFACTORY_REQUIRED=1`. To skip the
hooks on purpose, use `git commit --no-verify` or `git push --no-verify`.

## On GitHub

GitHub Actions runs Tier 1 on a hosted macOS runner for every push and pull
request (`.github/workflows/tier1.yml`). Tier 2 cannot run there, because those
runners cannot start a virtual machine inside themselves, so it runs only in
the pre-push hook on your own Mac.
