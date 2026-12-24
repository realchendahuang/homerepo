# Contributing to HomeRepo

Thank you for your interest in contributing to **HomeRepo**!

## Core Design Principles
1. **Zero third-party dependencies**: Keep `lib/homerepo/` and `bin/homerepo` strictly Python 3.10+ standard library only.
2. **Zero LLM tokens in the engine**: Indexing, routing, auditing, worktree management, and health checks must stay deterministic and fast.
3. **Zero-secret red line**: Never commit private keys, credentials, `.env` files, personal machine paths, or private `local/` data into the public repository.
4. **Cross-platform friendliness**: Support macOS and Linux cleanly (macOS-specific checks such as `launchctl` must degrade gracefully on Linux).

## Local Development & Verification

```bash
python3 -m unittest discover -s tests -v
python3 bin/homerepo doctor --public-only
```

Please include focused unit tests under `tests/` for every new CLI flag or behavior change.
