# installkit

A small, **standard-library-only** toolkit of installer primitives, designed to be **vendored** (copied
in at a pinned commit) rather than pip-installed — so a project's bootstrap has zero third-party
dependency to reach these helpers.

## What's here

- **`wizard`** — pure-stdlib interactive primitives: prompt / choose / confirm / save-confirm, plus simple
  terminal panels. No `prompt_toolkit`, no `rich` — nothing to install.
- **`deps`** — the system-dependency engine: Linux distro detection, `uv` presence, per-distro package-name
  resolution, and an elevate-aware install command builder.
- **`hardware`** — one-shot hardware detection that **returns** values (never writes config): the GPU probe
  reports the vendor triple `amd | nvidia | none`.
- **`templating`** — the artifact engine: render + atomic, mode-safe writers for `.env`, systemd units and
  `.desktop` files. The unit renderers are a structural boot-safety chokepoint (a hard dependency, a mount path,
  a pre/post action or a retrying job cannot be expressed), and `plan_writes` / `plan_text` / `apply_plan` give
  a preview-then-apply diff: planning reads, only applying writes.
- **`secrets`** — the token engine: `ensure_tokens` (mint when absent) and `require_tokens` (fail loud, never mint
  a secret a server has not heard of).

## Invariants

1. **Import isolation** — installkit imports **only** the Python standard library (plus itself). It never
   imports a consuming application. The consuming app owns all app-specific configuration and file writes.
   Enforced by `tests/test_import_isolation.py`.
2. **Detection returns, it never writes** — `hardware` reports what it finds; the caller decides what to
   persist. This keeps the toolkit portable and side-effect-free.

## Use it

Vendor the `installkit/` package into your repo at a pinned commit, then:

```python
from installkit import wizard, deps, hardware
```

## Tests

```bash
python -m pytest tests/ -q
```

## License

GPL-3.0. See [LICENSE](LICENSE).
