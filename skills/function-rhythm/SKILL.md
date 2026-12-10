---
name: function-rhythm
description: Write and refactor function bodies in the four-beat paragraph rhythm — fail-fast guard block on top, grouped logic paragraphs mid-body, one blank line before the single final return, single-expression helpers at the module bottom. Applies to any programming language. Use when writing or reworking hand-written function bodies.
---

# Function Rhythm

Apply when writing or editing hand-written function bodies in any language. Never
retro-format generated code or vendored output.

## The four beats

1. **Fail-fast block (top).** All preconditions, guards, and throws go first,
   one blank line after the block. Never `else` after a returning guard.
2. **Grouped paragraphs (middle).** 2–3 tightly-coupled statements per block;
   blank line only on a phase transition (parse → transform → I/O). One
   declaration per statement.
3. **Isolated exit (bottom).** A single blank line immediately before the
   final `return`; keep the returned expression shallow.
4. **Helpers sink (module bottom).** Reusable single-expression formatters,
   encoders, and parsers become named functions below the functions using
   them. Never invoke a module-level helper at module scope before its
   declaration — in languages with temporal dead zones or load-order
   dependencies that is a crash, not a style issue.

## Before / after (synthetic, language-neutral)

```py
# BEFORE — guard buried mid-function, dense slab, return glued
def sign_payload(payload, key):
    body = json.dumps(payload)
    raw = f"{body}.{key}".encode()
    digest = hashlib.sha256(raw).digest()
    if len(key) < 16:
        raise ValueError("signing key too short")
    signature = digest.hex()
    return f"{body}.{signature}"
```

```py
# AFTER — four beats
def encode(value):
    return value.encode()

def sign_payload(payload, key):
    if len(key) < 16:
        raise ValueError("signing key too short")

    body = json.dumps(payload)
    raw = encode(f"{body}.{key}")

    digest = hashlib.sha256(raw).digest()
    signature = digest.hex()

    return f"{body}.{signature}"
```

What changed: guard moved to the top before any work; encode phase and digest
phase separated by one blank line; blank line before the return; `encode`
sank to the bottom as a single-expression helper.

## Enforcement boundary

Your linter and formatter cover the mechanical half (no-else-return,
prefer-ternary, consistent function scoping, blank-line rules) where the
ecosystem provides them. Phase-boundary paragraphing — where beats split
into paragraphs 2 and 3 — stays prose and rests on this skill.
