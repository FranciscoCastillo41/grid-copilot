"""Tests for check_frontend.py (standard library unittest). Run from the repo root: `just check-frontend`."""

import copy
import json
import sys
import unittest
from pathlib import Path

# Run with python3 -I, which keeps the script's own folder off sys.path; add it back to import the checker.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_frontend as cf

TOKENS = json.loads(Path("design/tokens.json").read_text())
DOC = Path("DESIGN.md").read_text()
ALLOWLIST = json.loads(Path("docs/standards/07-dashboard-deps.json").read_text())


VIEWPORTS = frozenset(v for k, v in TOKENS["density"].items() if k.startswith("viewport."))


def scan(rel: str, line: str) -> list[str]:
    return cf.scan_source(Path("dashboard/src") / rel, line, VIEWPORTS)


class ColourMaths(unittest.TestCase):
    def test_black_and_white_are_21_to_1(self) -> None:
        self.assertAlmostEqual(cf.contrast("oklch(0 0 0)", "oklch(1 0 0)"), 21.0, places=2)

    def test_white_converts_to_white(self) -> None:
        for channel in cf.oklch_to_srgb("oklch(1 0 0)"):
            self.assertAlmostEqual(channel, 1.0, places=4)

    def test_hue_gap_wraps(self) -> None:
        self.assertEqual(cf.hue_gap(350, 10), 20)


class Tokens(unittest.TestCase):
    def test_committed_tokens_pass(self) -> None:
        self.assertEqual(cf.check_tokens(TOKENS, DOC), [])

    def test_low_contrast_text_fails(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        tokens["color"]["light"]["text.tertiary"] = "oklch(0.70 0.005 85)"
        self.assertTrue(any("text.tertiary on bg.canvas" in p for p in cf.check_tokens(tokens, DOC)))

    def test_non_alarm_colour_on_alarm_hue_fails(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        tokens["color"]["dark"]["accent"] = "oklch(0.70 0.15 30)"
        self.assertTrue(any("accent (hue 30)" in p for p in cf.check_tokens(tokens, DOC)))

    def test_shared_alarm_shape_fails(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        tokens["alarm"]["p2"]["shape"] = tokens["alarm"]["p1"]["shape"]
        self.assertTrue(any("unique shape" in p for p in cf.check_tokens(tokens, DOC)))

    def test_theme_mismatch_fails(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        del tokens["color"]["dark"]["accent"]
        self.assertTrue(any("different color roles" in p for p in cf.check_tokens(tokens, DOC)))

    def test_malformed_tokens_report_instead_of_crashing(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        for theme in ("light", "dark"):
            del tokens["color"][theme]["alarm.edge"]
        self.assertTrue(cf.check_tokens(tokens, DOC)[0].startswith("design/tokens.json is malformed"))
        tokens = copy.deepcopy(TOKENS)
        tokens["color"]["light"]["accent"] = "oklch(50% 0.1 255)"
        self.assertTrue(cf.check_tokens(tokens, DOC)[0].startswith("design/tokens.json is malformed"))

    def test_css_variable_collision_fails(self) -> None:
        tokens = copy.deepcopy(TOKENS)
        tokens["space"]["0-5"] = "2px"
        problems = cf.check_tokens(tokens, DOC + " `space.0-5`")
        self.assertIn("tokens `space.0.5` and `space.0-5` both become --space-0-5", problems)

    def test_css_variable_names(self) -> None:
        self.assertEqual(cf.css_variable("space.0.5"), "--space-0-5")
        self.assertIn("type.base.size", cf.css_variables(TOKENS))

    def test_undocumented_token_fails(self) -> None:
        problems = cf.check_tokens(TOKENS, DOC.replace("`radius.lg`", "radius large"))
        self.assertIn("DESIGN.md does not document token `radius.lg`", problems)


class Dependencies(unittest.TestCase):
    def test_allowlisted_exact_pins_pass(self) -> None:
        package = {"dependencies": {"react": "19.2.0"}, "devDependencies": {"vite": "7.1.0"}}
        self.assertEqual(cf.check_dependencies(package, ALLOWLIST), [])

    def test_unlisted_dependency_fails(self) -> None:
        problems = cf.check_dependencies({"dependencies": {"lodash": "4.17.21"}}, ALLOWLIST)
        self.assertTrue(any("lodash is not allowlisted" in p for p in problems))

    def test_range_fails(self) -> None:
        problems = cf.check_dependencies({"dependencies": {"react": "^19.2.0"}}, ALLOWLIST)
        self.assertTrue(any("pinned exactly" in p for p in problems))

    def test_dev_tool_in_runtime_deps_fails(self) -> None:
        problems = cf.check_dependencies({"dependencies": {"vitest": "3.2.0"}}, ALLOWLIST)
        self.assertTrue(any("dev-only" in p for p in problems))


class InstallCommand(unittest.TestCase):
    def blocked(self, command: str) -> list[str]:
        return cf.check_install_command(command, ALLOWLIST)

    def test_unlisted_installs_blocked(self) -> None:
        for command in (
            "pnpm add lodash",
            "pnpm add -D lodash",
            "npm install --save-dev lodash",
            "pnpm -C dashboard add lodash",
            "pnpm --filter dashboard add lodash",
            "npm i lodash; pnpm add react",
            "pnpm add react@npm:evil-pkg",
            "pnpm add github:evil/pkg",
            "cd dashboard && pnpm add @radix-ui/react-dialog @evil/pkg",
            "pnpm add 'lodash'",
        ):
            self.assertTrue(self.blocked(command), command)

    def test_allowed_commands_pass(self) -> None:
        for command in (
            "pnpm install --frozen-lockfile",
            "pnpm add -D vitest@3.2.0",
            "cd dashboard && pnpm add @tanstack/react-query@5.0.0 && pnpm test",
            'git commit -m "docs: npm install foo"',
            "pnpm exec playwright test",
            "pnpm run build",
        ):
            self.assertEqual(self.blocked(command), [], command)


class SourceScan(unittest.TestCase):
    def assert_flags(self, rel: str, line: str, rule: str) -> None:
        problems = scan(rel, line)
        self.assertTrue(
            any(f"[{rule}]" in p for p in problems), f"{rule} not flagged in {line!r}: {problems}"
        )

    def assert_clean(self, rel: str, line: str) -> None:
        self.assertEqual(scan(rel, line), [], line)

    def test_raw_values_flagged(self) -> None:
        self.assert_flags("ui/Row.tsx", 'const c = "#ff0000";', "raw-colour")
        self.assert_flags("ui/row.css", "color: rgb(255 0 0);", "raw-colour")
        self.assert_flags("ui/row.css", "padding: 12px;", "raw-size")
        self.assert_flags("ui/row.css", "transition: opacity 120ms;", "raw-duration")
        self.assert_flags("ui/row.css", "z-index: 50;", "raw-z-index")
        self.assert_flags("ui/Row.tsx", '<div className="p-[13px]" />', "utility-escape")
        self.assert_flags("ui/Row.tsx", '<div className="bg-green-500 text-sm" />', "utility-escape")
        self.assert_flags("ui/row.css", "color: red;", "named-colour")
        self.assert_flags("ui/row.css", "border: 1px solid white;", "named-colour")
        self.assert_flags("ui/row.css", "color: RGB(1 2 3);", "raw-colour")
        self.assert_flags("ui/row.css", "margin: -4px;", "raw-size")
        self.assert_flags("ui/row.css", "gap: .75rem;", "raw-size")
        self.assert_flags("ui/row.css", "transition: opacity .2s;", "raw-duration")
        self.assert_flags("ui/Glyph.tsx", '<path fill="red" />', "named-colour")
        self.assert_flags("ui/Row.tsx", "<div style={{ padding: 12 }} />", "inline-style")
        self.assert_flags("ui/Row.tsx", '<div style={{ color: "red" }} />', "inline-style")
        self.assert_flags("ui/row.css", "@media (min-width: 900px) {", "raw-size")

    def test_tokens_and_hairlines_pass(self) -> None:
        self.assert_clean(
            "ui/row.css", "padding: var(--space-3); border-bottom: 1px solid var(--border-subtle);"
        )
        self.assert_clean("ui/row.css", "margin: 0px;")
        self.assert_clean("ui/Row.tsx", '<a href="#main">Skip</a>')
        self.assert_clean("ui/Row.tsx", '<a href="#feed">Skip to the alert feed</a>')
        self.assert_clean("ui/Row.tsx", "const id = 1; // see issue #123 and #add")
        self.assert_clean("ui/row.css", "white-space: nowrap; color: var(--text-primary);")
        self.assert_clean("ui/Row.tsx", "<div style={{ transform: `translateY(${offset}px)` }} />")
        self.assert_clean("ui/Row.tsx", 'const label = "Severity: red square";')
        self.assert_clean("ui/row.css", "@media (min-width: 1280px) {")

    def test_design_allow_needs_reason(self) -> None:
        self.assert_clean(
            "ui/Logo.tsx", 'const w = "96px"; // design-allow raw-size: fixed print width of the logo'
        )
        self.assert_flags(
            "ui/Logo.tsx", 'const w = "96px"; // design-allow raw-colour: wrong rule named', "raw-size"
        )
        self.assertTrue(
            any(
                "needs a rule and a reason" in p
                for p in scan("ui/Logo.tsx", 'const w = "96px"; // design-allow:')
            )
        )

    def test_waiver_must_name_a_design_rule(self) -> None:
        problems = scan("lib/x.ts", "const v = data as any; // design-allow any: legacy payload shape")
        self.assertTrue(any("not a design rule" in p for p in problems))
        self.assertTrue(any("[any]" in p for p in problems))

    def test_javascript_rejected(self) -> None:
        self.assertTrue(any("[typescript]" in p for p in scan("ui/B.jsx", "export const B = 1;")))

    def test_the_public_replay_is_checked_too(self) -> None:
        found = cf.source_files([Path("dashboard/replay/bar.css"), Path("dashboard/mocks/data.ts")])
        self.assertEqual(found, [Path("dashboard/replay/bar.css")])

    def test_generated_tokens_exempt(self) -> None:
        self.assert_clean("gen/tokens.css", "--bg-canvas: oklch(0.935 0.004 85); --space-3: 12px;")

    def test_network_only_in_api(self) -> None:
        self.assert_flags(
            "features/alerts/Feed.tsx", 'const r = await fetch("/alerts");', "network-outside-api"
        )
        self.assert_flags("ui/Live.tsx", 'const s = new EventSource("/stream");', "network-outside-api")
        self.assert_clean("api/client.ts", 'const r = await fetch("/alerts");')

    def test_key_listener_only_in_keymap(self) -> None:
        line = 'window.addEventListener("keydown", onKey);'
        self.assert_flags("features/alerts/Feed.tsx", line, "key-listener-outside-keymap")
        self.assert_clean("app/keymap.ts", line)
        self.assert_flags("app/keymapHelpers.ts", line, "key-listener-outside-keymap")

    def test_type_escapes_flagged(self) -> None:
        self.assert_flags("lib/x.ts", "const v = data as any;", "any")
        self.assert_flags("lib/x.ts", "function f(x: any) {}", "any")
        self.assert_flags("lib/x.ts", "// @ts-ignore", "suppression")
        self.assert_flags("lib/x.ts", "/* @ts-expect-error */ call();", "suppression")
        self.assert_clean("lib/x.ts", "// @ts-expect-error the library's types miss the overload")
        self.assert_flags("lib/x.ts", "// biome-ignore lint/style/noNonNullAssertion", "suppression")
        self.assert_clean(
            "lib/x.ts", "// biome-ignore lint/style/noNonNullAssertion: checked by the guard above"
        )
        self.assert_flags("ui/Md.tsx", "<div dangerouslySetInnerHTML={{ __html: html }} />", "inner-html")

    def test_layers(self) -> None:
        self.assert_flags("ui/Row.tsx", 'import { useAlerts } from "@/api/alerts";', "layer")
        self.assert_flags("features/alerts/Feed.tsx", 'import { Chart } from "../trends/Chart";', "layer")
        self.assert_flags("lib/time.ts", 'import { Row } from "../ui/Row";', "layer")
        self.assert_flags("features/alerts/Feed.tsx", 'import x from "../../../../etc";', "layer")
        self.assert_clean("features/alerts/Feed.tsx", 'import { Row } from "@/ui/Row";')
        self.assert_clean("features/alerts/Feed.tsx", 'import { useAlerts } from "@/api/alerts";')
        self.assert_clean("features/alerts/Feed.tsx", 'import { byPriority } from "./sort";')
        self.assert_clean("app/App.tsx", 'import { Feed } from "@/features/alerts/Feed";')
        self.assert_clean("features/alerts/Feed.tsx", 'import { Feed } from "@/features/alerts";')
        self.assert_flags("features/alerts/Feed.tsx", 'import { Chart } from "@/features/trends";', "layer")
        self.assert_flags("ui/Row.tsx", 'import { useAlerts } from "src/api/alerts";', "layer")
        self.assert_clean("ui/Row.tsx", '// moved from "@/api/alerts"')


if __name__ == "__main__":
    unittest.main()
