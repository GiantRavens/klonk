#!/bin/bash
# Turn on this repo's tracked git hooks (.githooks/). Run once per clone.
cd "$(git rev-parse --show-toplevel)" && git config core.hooksPath .githooks && echo "hooks on: $(git config core.hooksPath)"
