"""Offline port checks. Run from a Sunset Git checkout, with Python 3.11+ and Git."""

import hashlib
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
import zipfile

import sunrise


class SunriseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = sunrise.read(sunrise.SOURCE / "horizon-mod.toml")
        cls.pin = tomllib.loads(sunrise.read(sunrise.PORT / "pin.toml"))

    def test_manifest_preserves_unrelated_hooks_and_late_modules(self):
        original = tomllib.loads(self.text)
        port = sunrise.manifest(self.text, self.pin)
        self.assertEqual(tomllib.loads(sunrise.encode(port)), port)
        self.assertEqual(port["version"], original["version"])
        self.assertEqual(port["id"], "sunset")
        src, dest = original["native"], port["native"]
        self.assertEqual(dest["sunrise"], self.pin["sunrise"])
        self.assertNotIn("horizon", dest)
        self.assertEqual(dest["mixins"], src["mixins"])
        self.assertEqual([row["id"] for row in dest["module"]],
                         [row["id"] for row in src["module"] if row["id"] not in self.pin["skip_modules"]])
        hooks = {row["id"]: row for row in dest["mixin"]}
        self.assertEqual(set(hooks), ({r["id"] for r in src["mixin"]} - set(self.pin["skip_mixins"]))
                         | {r["id"] for r in self.pin["extra"]})
        for row in src["mixin"]:
            key = row["id"]
            if key in self.pin["skip_mixins"] or key in self.pin["replace"]:
                continue
            expected = json.loads(sunrise.rename(json.dumps(row)))
            expected["target"] = self.pin["targets"].get(key, expected["target"])
            self.assertEqual(hooks[key], expected)
        self.assertNotIn("selector", hooks["screen_keys"])
        self.assertEqual(hooks["screen_keys"]["kind"], "RETURN")

    def test_rejects_stale_or_conflicting_pin(self):
        for change in ({"mixins": "0" * 40}, {"game": "0"},
                       {"targets": {"missing": "foo"}}, {"skip_mixins": ["screen_keys"]},
                       {"extra": [{"id": "screen_keys"}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sunrise.manifest(self.text, {**self.pin, **change})

    def test_wrong_sdk_or_missing_target_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = {"commit": self.pin["sunrise"], "game": self.pin["game"]}
            mixins = {"rev": self.pin["mixins"], "patch": self.pin["mixins_patch_sha256"]}
            sunrise.write(root / "sdk.json", json.dumps({"build": build, "mixins": mixins}))
            sunrise.write(root / "build-data/functions.json", json.dumps({"build": build, "functions": {}}))
            native = {"mixin": [{"id": "sample", "target": "game::Game<'_>::tick"}]}
            with self.assertRaisesRegex(ValueError, "sample"):
                sunrise.check_sdk(root, self.pin, native)
            with self.assertRaisesRegex(ValueError, "wrong Sunrise SDK"):
                sunrise.check_sdk(root, {**self.pin, "mixins_patch_sha256": "0" * 64}, native)

    def test_plan_requires_this_revision_and_each_helper_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "plan.json"
            mod = {"id": "sunset", "version": "1", "native": {
                "sunrise": self.pin["sunrise"],
                "mixin": [{"id": "hook", "kind": "HEAD", "helper": "src/hook.rs"}],
            }}
            code = "fn hook() {}\n"
            sunrise.write(folder / "src/hook.rs", code)
            entry = {"mod_id": "sunset", "mod_version": "1", "injection_id": "hook",
                     "kind": "HEAD", "cancellable": False, "argument": None,
                     "bindings": [], "helper_source": code}
            inputs = {".horizon-revision": hashlib.sha256(self.pin["sunrise"].encode()).hexdigest()}

            def check(rows, hashes=inputs):
                sunrise.write(path, json.dumps({"inputs": hashes, "injections": rows}))
                sunrise.check_plan(path, mod, folder)

            check([entry, {**entry, "mod_id": "other"}])
            with self.assertRaisesRegex(ValueError, "another Sunrise revision"):
                check([entry], {})
            for rows in ([], [entry, entry], [{**entry, "helper_source": "different"}],
                         [{**entry, "kind": "RETURN"}], [{**entry, "bindings": [{"name": "old"}]}]):
                with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "hook"):
                    check(rows)

    def test_archive_is_reproducible_and_only_contains_mod_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "Sunset port.smod"
            mod = sunrise.generate(archive)
            second = root / "second.smod"
            sunrise.generate(second)
            self.assertEqual(hashlib.sha256(archive.read_bytes()).digest(),
                             hashlib.sha256(second.read_bytes()).digest())
            with zipfile.ZipFile(archive) as z:
                files = set(z.namelist())
                self.assertIsNone(z.testzip())
                self.assertEqual(tomllib.loads(z.read("sunrise-mod.toml").decode()), mod)
                self.assertIn(self.pin["sunrise"][:12].encode(), z.read("src/game/debug.rs"))
                self.assertIn(b"aim::horizon_ticks(", z.read("src/game/aura.rs"))
                self.assertTrue({"Cargo.toml", "src/lib.rs", "LICENSE"} <= files)
                self.assertIn("sunrise-mod-api", tomllib.loads(z.read("Cargo.toml").decode())["dependencies"])
                self.assertTrue(any(f.endswith(".ttf") for f in files))
                self.assertFalse(any(b"\r\n" in z.read(f) for f in files
                                     if f.endswith((".rs", ".json", ".txt", ".toml"))))
                self.assertTrue(all(f.startswith(("src/", "assets/")) or
                                    f in ("Cargo.toml", "sunrise-mod.toml", "LICENSE") for f in files))
                self.assertFalse(any(f.endswith((".exe", ".dll", ".so", ".dylib", ".jar")) for f in files))
                for group, field in (("module", "source"), ("mixin", "helper")):
                    selected = {r[field] for r in mod["native"][group]}
                    directory = "src/game/" if group == "module" else "src/mixins/"
                    self.assertEqual({f for f in files if f.startswith(directory)}, selected)
                for path in ("src/client_brand.rs", "src/game/session.rs", "src/game/mod_rows.rs",
                             "src/game/client_spoofer.rs", "src/game/streamer_mode.rs",
                             "src/game/ore_sim_source.rs"):
                    self.assertNotIn(path, files)
                state = z.read("src/game/runtime_state.rs")
                self.assertNotIn(b"installed.remove", state)
                self.assertNotIn(b"sunset_session::hide", state)
            with self.assertRaisesRegex(ValueError, "already exists"):
                sunrise.generate(archive)
            self.assertEqual(sunrise.read(sunrise.SOURCE / "horizon-mod.toml"), self.text)

    def test_never_generates_inside_source_trees(self):
        for root in (sunrise.PORT, sunrise.SOURCE):
            with self.subTest(root=root), self.assertRaisesRegex(ValueError, "outside"):
                sunrise.generate(root / "forbidden-output")


if __name__ == "__main__":
    unittest.main()
