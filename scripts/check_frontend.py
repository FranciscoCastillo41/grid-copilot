"""Frontend guardrails for the operator dashboard (ADR 0020). Standard library only.

Always, even before dashboard/ exists:
1. design/tokens.json is valid: both themes define the same colour roles; text, graphics, focus rings and
   alarm glyphs meet WCAG 2.2 AA contrast; no non-alarm colour borrows an alarm hue; every alarm priority has
   a unique shape, mark and label (colour is never the only signal, ISA-101); no two tokens map to the same
   CSS variable.
2. DESIGN.md documents every token.

Once dashboard/ exists:
3. dashboard/package.json names only allowlisted dependencies (docs/standards/07-dashboard-deps.json), pinned
   to exact versions.
4. Source under dashboard/src (except src/gen) and dashboard/replay is TypeScript, has no raw colours, sizes, durations, z-indexes
   or inline style literals (tokens only), no network calls or key listeners outside their one home, no
   imports across layers, and no type-safety escapes.

Also `--install-command "<shell command>"` (the guard-bash hook): fails if the command installs a package
that is not on the allowlist.

Run from the repo root: `just check-frontend`. The edit hook runs `--files <path>` on each file an agent
writes. A line may waive one design rule with a trailing `design-allow <rule>: <reason>` comment.
"""

import argparse
import json
import math
import posixpath
import re
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

TOKENS = Path("design/tokens.json")
DESIGN_DOC = Path("DESIGN.md")
DEPS_ALLOWLIST = Path("docs/standards/07-dashboard-deps.json")
DASHBOARD = Path("dashboard")
SCANNED = ("src", "replay")  # the console, and the public replay around it (ADR 0023)
TS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts"}
JS_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs"}
STYLE_SUFFIXES = {".css", ".scss"}
SOURCE_SUFFIXES = TS_SUFFIXES | JS_SUFFIXES | STYLE_SUFFIXES

TEXT_MIN = 4.5  # WCAG 1.4.3, normal-size text
GRAPHIC_MIN = 3.0  # WCAG 1.4.11, non-text: focus rings, control edges, glyph outlines, plotted lines
ALARM_HUE_GAP = 40.0  # degrees a non-alarm colour must keep from any alarm hue
CHROMATIC = 0.03  # OKLCH chroma above which a colour visibly reads as a hue rather than a grey
BACKGROUNDS = ("bg.canvas", "bg.surface", "bg.raised", "bg.hover", "bg.selected")
TEXTS = ("text.primary", "text.secondary", "text.tertiary")
TOKEN_GROUPS = ("font", "type", "space", "radius", "stroke", "focus", "motion", "density", "z")

OKLCH = re.compile(r"^oklch\(\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\)$")


# ---------- colour maths (OKLCH -> sRGB, WCAG contrast) ----------


def oklch_to_srgb(value: str) -> tuple[float, float, float]:
    match = OKLCH.match(value)
    if not match:
        raise ValueError(f"not an oklch(L C h) colour: {value}")
    lightness, chroma, hue = (float(g) for g in match.groups())
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    r, g, b = (min(1.0, max(0.0, c)) for c in linear)
    return r, g, b


def relative_luminance(value: str) -> float:
    r, g, b = oklch_to_srgb(value)  # already linear light
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg: str, bg: str) -> float:
    hi, lo = sorted((relative_luminance(fg), relative_luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def chroma_hue(value: str) -> tuple[float, float]:
    match = OKLCH.match(value)
    if not match:
        raise ValueError(f"not an oklch(L C h) colour: {value}")
    return float(match.group(2)), float(match.group(3))


def hue_gap(h1: float, h2: float) -> float:
    gap = abs(h1 - h2) % 360
    return min(gap, 360 - gap)


# ---------- 1 + 2: tokens and DESIGN.md ----------


def check_tokens(tokens: dict, design_doc: str) -> list[str]:
    try:
        return _check_tokens(tokens, design_doc)
    except (KeyError, ValueError, TypeError) as error:
        return [f"design/tokens.json is malformed: {type(error).__name__} {error}"]


def _check_tokens(tokens: dict, design_doc: str) -> list[str]:
    problems: list[str] = []
    themes: dict[str, dict[str, str]] = tokens["color"]
    for group in ("color", "shadow"):
        light, dark = set(tokens[group]["light"]), set(tokens[group]["dark"])
        if light != dark:
            problems.append(f"light and dark define different {group} roles: {sorted(light ^ dark)}")
    if problems:
        return problems
    alarms: dict[str, dict] = tokens["alarm"]

    def need(theme: str, fg: str, bg: str, minimum: float) -> None:
        ratio = contrast(themes[theme][fg], themes[theme][bg])
        if ratio < minimum:
            problems.append(f"{theme}: {fg} on {bg} is {ratio:.2f}:1, needs {minimum}:1")

    for theme, colours in themes.items():
        for bg in BACKGROUNDS:
            for text in TEXTS:
                need(theme, text, bg, TEXT_MIN)
            need(theme, "accent", bg, GRAPHIC_MIN)
            need(theme, "border.control", bg, GRAPHIC_MIN)
            need(theme, "alarm.edge", bg, GRAPHIC_MIN)
        for graphic in ("process.line", "process.equipment-edge", "trend.primary", "trend.secondary"):
            need(theme, graphic, "bg.surface", GRAPHIC_MIN)
        need(theme, "process.equipment-edge", "process.equipment", GRAPHIC_MIN)
        need(theme, "text.primary", "range.normal", TEXT_MIN)
        for key in alarms:
            need(theme, f"alarm.{key}.on", f"alarm.{key}", TEXT_MIN)
        alarm_hues = [chroma_hue(colours[f"alarm.{key}"])[1] for key in alarms]
        for name, value in colours.items():
            if name.startswith("alarm."):
                continue
            chroma, hue = chroma_hue(value)
            close = [h for h in alarm_hues if hue_gap(hue, h) < ALARM_HUE_GAP]
            if chroma >= CHROMATIC and close:
                problems.append(
                    f"{theme}: {name} (hue {hue:g}) is within {ALARM_HUE_GAP:g} degrees of an alarm hue"
                )

    for field in ("shape", "mark", "label"):
        values = [spec.get(field) for spec in alarms.values()]
        if None in values or len(set(values)) != len(values):
            problems.append(f"every alarm priority needs a unique {field} (colour is never the only signal)")

    seen: dict[str, str] = {}
    for name in css_variables(tokens):
        variable = css_variable(name)
        if variable in seen:
            problems.append(f"tokens `{seen[variable]}` and `{name}` both become {variable}")
        seen[variable] = name

    for name in documented_names(tokens):
        if f"`{name}`" not in design_doc:
            problems.append(f"DESIGN.md does not document token `{name}`")
    return problems


def documented_names(tokens: dict) -> list[str]:
    names = sorted(tokens["color"]["light"])
    for group in TOKEN_GROUPS:
        names += [f"{group}.{key}" for key in tokens[group]]
    names += [f"shadow.{key}" for key in tokens["shadow"]["light"]]
    return names


def css_variables(tokens: dict) -> list[str]:
    """Every name the generator turns into a CSS variable; composite type tokens become one per field."""
    names = []
    for name in documented_names(tokens):
        group, _, key = name.partition(".")
        if group == "type":
            names += [f"{name}.{field}" for field in tokens["type"][key]]
        else:
            names.append(name)
    return names


def css_variable(name: str) -> str:
    """The naming rule (DESIGN.md): dots become hyphens. `space.0.5` -> `--space-0-5`."""
    return "--" + name.replace(".", "-")


# ---------- 3: dependency allowlist and install commands ----------

EXACT_VERSION = re.compile(r"^\d+\.\d+\.\d+(-[\w.]+)?$")
PACKAGE_MANAGERS = {"pnpm", "npm", "yarn", "bun"}
INSTALL_VERBS = {"add", "install", "i", "in"}
FLAGS_WITH_VALUE = {"-C", "--dir", "--filter", "-F", "--prefix", "--workspace", "--cwd"}


def allowed_packages(allowlist: dict) -> set[str]:
    return set(allowlist["dependencies"]) | set(allowlist["devDependencies"])


def check_dependencies(package: dict, allowlist: dict) -> list[str]:
    allowed = allowed_packages(allowlist)
    problems = []
    for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        for name, version in package.get(section, {}).items():
            if name not in allowed:
                problems.append(
                    f"dashboard/package.json: {name} is not allowlisted (ADR + 07-dashboard-deps.json)"
                )
            if section == "dependencies" and name in allowlist["devDependencies"]:
                problems.append(f"dashboard/package.json: {name} is a dev-only dependency")
            if not EXACT_VERSION.match(str(version)):
                problems.append(f"dashboard/package.json: {name} must be pinned exactly, not {version}")
    return problems


def package_name(spec: str) -> str | None:
    """`react@19.2.0` -> `react`, `@scope/x@1` -> `@scope/x`; None for aliases, URLs, git and paths."""
    scoped = spec.startswith("@")
    name = "@" + spec[1:].split("@", 1)[0] if scoped else spec.split("@", 1)[0]
    if ":" in spec or name.count("/") != (1 if scoped else 0) or name.startswith((".", "~")):
        return None
    return name


def check_install_command(command: str, allowlist: dict) -> list[str]:
    allowed = allowed_packages(allowlist)
    problems = []
    for segment in re.split(r"[;&|\n]+|\$\(|`", command):
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        managers = [i for i, word in enumerate(words) if Path(word).name in PACKAGE_MANAGERS]
        if not managers:
            continue
        args, verb, skip = words[managers[0] + 1 :], None, False
        for word in args:
            if skip:
                skip = False
            elif word in FLAGS_WITH_VALUE:
                skip = True
            elif word.startswith("-"):
                continue
            elif verb is None:
                verb = word
                if verb not in INSTALL_VERBS:
                    break
            else:
                name = package_name(word)
                if name is None:
                    problems.append(f"{word}: install only registry packages by name, not aliases or URLs")
                elif name not in allowed:
                    problems.append(f"{name} is not in docs/standards/07-dashboard-deps.json")
    return problems


# ---------- 4: source scan ----------


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    message: str
    home: str | None = None  # where under dashboard/src the pattern is allowed: a folder/ prefix or one file
    design: bool = False  # may be waived on one line with `design-allow <rule>: <reason>`
    suffixes: frozenset[str] = frozenset(SOURCE_SUFFIXES)
    in_comments: bool = False  # also look inside comments (for suppressions, which live there)
    skip_before: re.Pattern[str] | None = None  # ignore a match when the text before it matches this


PALETTE = (
    "red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose"
)
GREYS = "slate|gray|zinc|neutral|stone"
NAMED = "red|orange|yellow|lime|green|teal|cyan|blue|navy|purple|magenta|pink|black|white|gr[ae]y"
JSX = frozenset({".tsx", ".jsx"})
STYLES = frozenset(STYLE_SUFFIXES)
NUMBER = r"-?(?:\d+(?:\.\d+)?|\.\d+)"
RULES = (
    Rule(
        "raw-colour",
        re.compile(
            r"#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b(?!-)"
            r"|(?<![\w.-])(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb|color-mix)\(",
            re.IGNORECASE,
        ),
        "raw colour: use a colour role from design/tokens.json",
        design=True,
        skip_before=re.compile(r"""(?:\b(?:href|id|to|for|htmlFor)\s*=\s*[{]?\s*["'`]?|url\(\s*["']?)$"""),
    ),
    Rule(
        "raw-size",
        re.compile(rf"(?<![\w.#-])(?!-?0(?:\.0+)?(?:px|rem|em)\b|1px\b){NUMBER}(?:px|rem|em)\b"),
        "raw size: use space/type/radius/stroke/focus/density tokens (1px hairlines excepted)",
        design=True,
    ),
    Rule(
        "raw-duration",
        re.compile(rf"(?<![\w.-]){NUMBER}m?s\b(?=[\s;,'\")])"),
        "raw duration: use motion tokens",
        design=True,
    ),
    Rule(
        "raw-z-index",
        re.compile(r"z-?index\s*:\s*-?\d", re.IGNORECASE),
        "raw z-index: use z tokens",
        design=True,
    ),
    Rule(
        "utility-escape",
        re.compile(
            rf"\b[a-z]+(?:-[a-z]+)*-\[[^\]]+\]|\b[a-z]+-(?:{PALETTE}|{GREYS})-\d{{2,3}}\b"
            r"|\b(?:bg|text|border|fill|stroke|ring|outline)-(?:black|white)\b"
        ),
        "framework palette or arbitrary value: map tokens, never a library palette",
        design=True,
    ),
    Rule(
        "named-colour",
        re.compile(rf":[^;{{}}]*\b(?:{NAMED})\b", re.IGNORECASE),
        "named colour: use a colour role from design/tokens.json",
        design=True,
        suffixes=STYLES,
    ),
    Rule(
        "named-colour",
        re.compile(rf"""\b(?:fill|stroke|color|stopColor)=\{{?\s*["'](?:{NAMED})["']""", re.IGNORECASE),
        "named colour: use a colour role from design/tokens.json",
        design=True,
        suffixes=JSX,
    ),
    Rule(
        "inline-style",
        re.compile(rf"""\bstyle=\{{\{{[^}}]*:\s*(?:["'][^"'`]*["']|{NUMBER}\b)"""),
        "inline style literal: use a CSS module class over tokens (computed values only, e.g. positions)",
        design=True,
        suffixes=JSX,
    ),
    Rule(
        "network-outside-api",
        re.compile(r"\bfetch\(|new\s+(?:EventSource|WebSocket|XMLHttpRequest)\b|\baxios\b"),
        "network calls live only in src/api (validated with zod there)",
        home="api/",
    ),
    Rule(
        "key-listener-outside-keymap",
        re.compile(r"""addEventListener\(\s*['"]key(?:down|up|press)['"]"""),
        "global keyboard shortcuts register only in src/app/keymap.ts",
        home="app/keymap.ts",
    ),
    Rule("inner-html", re.compile(r"dangerouslySetInnerHTML|\.innerHTML\s*="), "no raw HTML injection"),
    Rule("any", re.compile(r"(?::|\bas)\s+any\b|<any>"), "no `any`: use `unknown` and narrow"),
    Rule(
        "suppression",
        re.compile(r"@ts-ignore|@ts-nocheck|@ts-expect-error\s*(?:\*/|$)|biome-ignore(?!.*:\s*\S{3,})"),
        "type/lint suppression without a written reason",
        in_comments=True,
    ),
)
DESIGN_RULES = {rule.name for rule in RULES if rule.design}

IMPORT = re.compile(r"""(?:\bfrom|\bimport|\brequire)\s*\(?\s*['"]([^'"]+)['"]""")
ALLOW = re.compile(r"design-allow\s+([\w-]+):\s*\S.{4,}")
COMMENT = re.compile(r"/\*.*?\*/|(?:^|(?<=\s))//.*$")
MEDIA = re.compile(r"^\s*@(?:media|container)\b")
PX = re.compile(r"\d+(?:\.\d+)?px")


def layer_of(path: str) -> tuple[str, str | None]:
    """('features', 'alerts') for features/alerts/x.tsx and its barrel; ('ui', None) for ui/."""
    parts = path.split("/")
    if parts[0] == "features" and len(parts) >= 2:
        return "features", parts[1]
    return parts[0], None


def import_problem(src_rel: str, spec: str) -> str | None:
    if spec.startswith(("src/", "~/", "/")):
        return f"import {spec}: use the @/ alias or a relative path"
    if spec.startswith("@/"):
        target = spec[2:]
    elif spec.startswith("."):
        target = posixpath.normpath(posixpath.join(posixpath.dirname(src_rel), spec))
    else:
        return None
    if target.startswith(".."):
        return f"import {spec} leaves dashboard/src"
    (layer, feature), (to_layer, to_feature) = layer_of(src_rel), layer_of(target)
    banned = {
        "lib": {"app", "features", "ui", "api"},
        "ui": {"app", "features", "api"},
        "api": {"app", "features", "ui"},
        "features": {"app"},
    }
    if to_layer in banned.get(layer, set()):
        return f"layer {layer}/ may not import {to_layer}/ ({spec})"
    if feature and to_feature and feature != to_feature:
        return (
            f"feature {feature} may not import feature {to_feature} ({spec}); lift shared code to ui/ or lib/"
        )
    return None


def at_home(rule: Rule, rel: str) -> bool:
    if rule.home is None:
        return False
    return rel.startswith(rule.home) if rule.home.endswith("/") else rel == rule.home


def matches(rule: Rule, text: str) -> bool:
    for match in rule.pattern.finditer(text):
        if rule.skip_before is None or not rule.skip_before.search(text[: match.start()]):
            return True
    return False


def scan_source(path: Path, text: str, viewports: frozenset[str] = frozenset()) -> list[str]:
    """`viewports`: px values of the density.viewport.* tokens, the only sizes allowed in a media query
    (CSS variables cannot be used there)."""
    rel = path.as_posix().split("dashboard/src/", 1)[-1]
    if rel.startswith("gen/"):
        return []
    if path.suffix in JS_SUFFIXES:
        return [f"{path.as_posix()}: [typescript] dashboard source is TypeScript only"]
    problems = []
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{path.as_posix()}:{number}"
        code = COMMENT.sub("", line)
        waived = {m.group(1) for m in ALLOW.finditer(line)}
        if "design-allow" in line and not waived:
            problems.append(f"{where}: design-allow needs a rule and a reason: `design-allow raw-size: why`")
        for name in waived - DESIGN_RULES:
            problems.append(f"{where}: design-allow names {name}, which is not a design rule")
        is_breakpoint = bool(MEDIA.match(code)) and set(PX.findall(code)) <= viewports
        for rule in RULES:
            if (
                path.suffix not in rule.suffixes
                or at_home(rule, rel)
                or (rule.design and rule.name in waived)
            ):
                continue
            if rule.name == "raw-size" and is_breakpoint:
                continue
            if matches(rule, line if rule.in_comments else code):
                problems.append(f"{where}: [{rule.name}] {rule.message}")
        if path.suffix not in STYLES:
            for spec in IMPORT.findall(code):
                issue = import_problem(rel, spec)
                if issue:
                    problems.append(f"{where}: [layer] {issue}")
    return problems


def source_files(paths: list[Path]) -> list[Path]:
    return [
        p
        for p in paths
        if p.suffix in SOURCE_SUFFIXES
        and any(f"dashboard/{folder}/" in p.as_posix() for folder in SCANNED)
        and "/node_modules/" not in p.as_posix()
    ]


# ---------- entry point ----------


def load_allowlist() -> dict:
    return json.loads(DEPS_ALLOWLIST.read_text())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--files", nargs="*", type=Path, help="only check these files (the edit hook)")
    mode.add_argument("--install-command", help="check a shell command's package installs (the bash hook)")
    args = parser.parse_args(argv)

    if args.install_command is not None:
        problems = check_install_command(args.install_command, load_allowlist())
        for problem in problems:
            print(problem)
        return 1 if problems else 0

    tokens = json.loads(TOKENS.read_text())
    viewports = frozenset(v for k, v in tokens["density"].items() if k.startswith("viewport."))
    problems: list[str] = []
    files = [p.resolve().relative_to(Path.cwd()) if p.is_absolute() else p for p in args.files or []]
    whole_repo = args.files is None
    if whole_repo or any(p in (TOKENS, DESIGN_DOC) for p in files):
        problems += check_tokens(tokens, DESIGN_DOC.read_text())
    package = DASHBOARD / "package.json"
    if package.is_file() and (whole_repo or package in files or DEPS_ALLOWLIST in files):
        problems += check_dependencies(json.loads(package.read_text()), load_allowlist())
    targets = sorted(p for d in SCANNED for p in (DASHBOARD / d).rglob("*")) if whole_repo else files
    for path in source_files(targets):
        if path.is_file():
            problems += scan_source(path, path.read_text(), viewports)

    for problem in problems:
        print(problem)
    print(f"check_frontend: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
