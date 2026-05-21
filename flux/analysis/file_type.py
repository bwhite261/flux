"""
File-type weighting for hotspot/risk scoring.

A churn-heavy `.json` config or a 50KB `.svg` should not be ranked next to a
50KB churn change in `.py` source. We classify files into 4 buckets:

  CODE      = 1.0   real engineering surface (.py, .ts, .js, .rs, .go, etc.)
  CONFIG    = 0.5   structured config (.json, .yaml, .toml, package files)
  ASSET     = 0.1   binary/visual assets (.png, .svg, .jpg, fonts, etc.)
  IGNORED   = 0.0   generated/vendored output (dist/, build/, node_modules/, etc.)

Hotspot ranking and risk scoring multiply churn (and the churn-derived signal)
by this weight so assets/configs cannot dominate the report.

This module is pure and dependency-free — safe to import from anywhere in the
analysis layer.
"""
from __future__ import annotations


# Real engineering surface files are main hotspot candidates.
_CODE_EXTENSIONS: frozenset[str] = frozenset({
    # general-purpose
    ".py", ".pyi",
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".rs", ".go",
    ".java", ".kt", ".kts", ".scala",
    ".rb", ".php",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".cxx",
    ".cs",
    ".swift",
    ".m", ".mm",
    ".dart",
    ".lua",
    ".ex", ".exs",
    ".erl", ".hrl",
    ".clj", ".cljs",
    ".hs",
    ".ml", ".mli",
    ".sh", ".bash", ".zsh", ".fish",
    ".sql",
    # web front-end source (templates with logic)
    ".vue", ".svelte", ".astro",
    ".html", ".htm",
    ".css", ".scss", ".sass", ".less",
})

# Structured configuration is relevant but lower signal than code.
_CONFIG_EXTENSIONS: frozenset[str] = frozenset({
    ".json", ".jsonc", ".json5",
    ".yaml", ".yml",
    ".toml",
    ".ini", ".cfg", ".conf", ".config",
    ".env",
    ".xml",
    ".plist",
    ".properties",
    ".lock",       # package-lock.json, poetry.lock, Cargo.lock
})

# Filename-based config matches (no extension distinction).
_CONFIG_FILENAMES: frozenset[str] = frozenset({
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "requirements.txt", "requirements-dev.txt",
    "pyproject.toml", "poetry.lock", "Pipfile", "Pipfile.lock",
    "cargo.toml", "cargo.lock",
    "go.mod", "go.sum",
    "gemfile", "gemfile.lock",
    "dockerfile", "makefile",
    ".gitignore", ".dockerignore", ".editorconfig",
    "tsconfig.json", "jsconfig.json",
    ".eslintrc", ".prettierrc", ".babelrc",
})

# Binary/visual assets are almost never engineering hotspots even when churned.
_ASSET_EXTENSIONS: frozenset[str] = frozenset({
    # images
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".webp", ".ico",
    ".svg",
    # fonts
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    # video / audio
    ".mp4", ".mov", ".avi", ".webm",
    ".mp3", ".wav", ".ogg", ".flac",
    # archives / binary blobs
    ".zip", ".tar", ".gz", ".bz2", ".7z",
    ".pdf",
})

# Path segments that always indicate generated or vendored output.
# Any path that contains one of these segments is ignored entirely.
_IGNORED_PATH_SEGMENTS: tuple[str, ...] = (
    "node_modules/",
    "vendor/",
    "third_party/",
    "dist/",
    "build/",
    "out/",
    ".next/",
    ".nuxt/",
    "target/",        # rust/java
    "__pycache__/",
    ".venv/", "venv/",
    ".tox/",
    "coverage/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".gradle/",
    ".idea/",
    ".vscode/",
    "min.js",         # compiled/minified bundles
    "min.css",
    ".map",           # source maps
)

# Type-bucket → weight. Public so callers can introspect.
# 6-tier scheme (MVP2): rebalanced so config/docs noise is suppressed and
# core engineering surface dominates ranking.
WEIGHTS: dict[str, float] = {
    "CORE": 1.0,        # source code in src/, lib/, app/, packages/
    "APP_ENTRY": 0.9,   # entry-point files: main.py, app.py, index.tsx, etc.
    "CODE": 0.8,        # general code files outside core directories
    "CONFIG": 0.4,      # framework configs, package.json, etc. (was 0.5)
    "DOCS": 0.2,        # README, CHANGELOG, *.md
    "ASSET": 0.0,       # images, fonts (assets never drive risk)
    "IGNORED": 0.0,     # generated, vendored, lockfiles
}

# Lockfiles and similar files that are CONFIG-extension but pure noise.
# Never represent engineering decisions. Treated as IGNORED weight (0.0).
_LOCKFILE_NAMES: frozenset[str] = frozenset({
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "pipfile.lock",
    "cargo.lock",
    "go.sum",
    "gemfile.lock",
    "composer.lock",
    "uv.lock",
    "bun.lockb",
})

# Filenames that are typically the entry point of an application.
# Treated as APP_ENTRY (high weight).
_APP_ENTRY_NAMES: frozenset[str] = frozenset({
    "main.py", "app.py", "wsgi.py", "asgi.py", "manage.py", "__main__.py",
    "main.go", "main.rs", "main.ts", "main.js",
    "index.ts", "index.js", "index.tsx", "index.jsx",
    "app.ts", "app.js", "app.tsx", "app.jsx",
    "server.ts", "server.js", "server.py",
})

# Path segments that mark "core engineering surface". Files inside these
# directories are treated as CORE (max weight) provided they're code.
_CORE_PATH_PREFIXES: tuple[str, ...] = (
    "src/", "lib/", "app/", "packages/", "internal/", "pkg/",
)

# Documentation extensions.
_DOCS_EXTENSIONS: frozenset[str] = frozenset({
    ".md", ".mdx", ".rst", ".txt", ".adoc",
})

# Documentation filenames (case-insensitive ( _last_segment lowers the path)).
_DOCS_FILENAMES: frozenset[str] = frozenset({
    "readme", "changelog", "license", "contributing", "code_of_conduct",
    "authors", "notice", "history", "changes",
})


def _last_segment(path: str) -> str:
    return path.rsplit("/", 1)[-1].lower()


def _ext(path: str) -> str:
    name = _last_segment(path)
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1]


def _is_core_path(path: str) -> bool:
    lower = path.lower()
    return any(lower.startswith(p) or f"/{p}" in lower for p in _CORE_PATH_PREFIXES)


def classify(path: str) -> str:
    """Return one of: CORE, APP_ENTRY, CODE, CONFIG, DOCS, ASSET, IGNORED.

    Resolution order (first match wins):
      1. IGNORED path segments (node_modules/, dist/, etc.)
      2. Lockfiles (always IGNORED — pure noise)
      3. APP_ENTRY filenames (main.py, index.tsx, etc.) when paired with
         a code extension
      4. DOCS files (README, *.md, etc.)
      5. ASSET extensions
      6. CONFIG filenames / extensions
      7. CORE: code files inside src/, lib/, app/, etc.
      8. CODE: code files outside core directories
      9. Default: CONFIG (unknown extensions are conservatively
         downweighted, not ignored)
    """
    if not path:
        return "IGNORED"

    lower_path = path.lower()
    for seg in _IGNORED_PATH_SEGMENTS:
        if seg in lower_path:
            return "IGNORED"

    name = _last_segment(path)

    # Lockfiles -> IGNORED (pure noise)
    if name in _LOCKFILE_NAMES:
        return "IGNORED"

    ext = _ext(path)

    # Docs first, README.md without an extension match would otherwise
    # fall through to CONFIG.
    name_no_ext = name.rsplit(".", 1)[0]
    if name_no_ext in _DOCS_FILENAMES:
        return "DOCS"
    if ext in _DOCS_EXTENSIONS:
        return "DOCS"

    # Assets (binary-ish content)
    if ext in _ASSET_EXTENSIONS:
        return "ASSET"

    # Config filenames (specific) and config extensions
    if name in _CONFIG_FILENAMES:
        return "CONFIG"
    if ext in _CONFIG_EXTENSIONS:
        return "CONFIG"

    # Code: differentiate CORE / APP_ENTRY / general CODE
    if ext in _CODE_EXTENSIONS:
        if name in _APP_ENTRY_NAMES:
            return "APP_ENTRY"
        if _is_core_path(path):
            return "CORE"
        return "CODE"

    # Unknown extension -> keep the conservative default behavior.
    return "CONFIG"


# Strict allowlist for hotspot/task eligibility.
# Kept narrow and explicit per spec — add extensions here only with deliberate intent.
_HOTSPOT_ELIGIBLE_EXTENSIONS: frozenset[str] = frozenset({
    # TypeScript / JavaScript
    ".ts", ".tsx", ".js", ".jsx",
    # Python
    ".py",
    # Systems languages
    ".rs", ".go", ".c", ".cpp",
    # JVM
    ".java",
})


def is_code_hotspot_eligible(path: str) -> bool:
    """Return True only for files that should participate in hotspot scoring
    and task generation.

    This is a strict allowlist gate applied in aggregate_files() BEFORE
    any scoring occurs. Files that don't pass this test are silently
    dropped, so they never appear in hotspot rankings, risk scores, or tasks.

    Allowed extensions (the spec's explicit list):
        .ts  .js  .jsx  .tsx
        .py  .rs  .go
        .java  .cpp  .c

    Everything else ().html, .css, .json, .svg, .png, .lock, .config.*,
    markup, static assets, fonts, etc.) is excluded.

    Note: IGNORED paths (node_modules/, dist/, etc.) are already dropped
    upstream in aggregate_files() before this function is called.
    """
    ext = _ext(path)
    return ext in _HOTSPOT_ELIGIBLE_EXTENSIONS


def weighted_churn(path: str, churn: int) -> float:
    """Apply file-type weighting to a raw churn count."""
    return churn * file_type_weight(path)


def file_type_weight(path: str) -> float:
    """The 0.0–1.0 multiplier applied to churn for this file."""
    return WEIGHTS[classify(path)]
