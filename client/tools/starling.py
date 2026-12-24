#!/usr/bin/env python3
"""Generate a Starling 0.9.3 (arm64-v8a) native .smod package for Sunset Client.

Builds on top of Sunset's existing Sunrise port (client/tools/sunrise.py + client/sunrise/)
and retargets the manifest pin, module target files, and mixin targets to the exact
Starling 0.9.3 source tree (starling-client/starling tag v0.9.3).
"""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import zipfile

CLIENT = Path(__file__).resolve().parents[1]
PORT = CLIENT / "starling"
sys.path.insert(0, str(CLIENT / "tools"))
import sunrise  # noqa: E402


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def apply_starling_manifest(mod: dict, pin: dict) -> dict:
    mod = dict(mod)
    mod["description"] = (
        mod["description"]
        .replace("for Sunrise", "for Starling 0.9.3 (arm64-v8a)")
        .replace("for Horizon", "for Starling 0.9.3 (arm64-v8a)")
    )
    native = dict(mod["native"])
    native["game"] = pin["game"]
    native["mixins"] = pin["mixins"]
    native["sunrise"] = pin["sunrise"]

    skip_modules = set(pin.get("skip_modules", []))
    skip_mixins = set(pin.get("skip_mixins", []))
    file_map = pin.get("files", {})
    target_map = pin.get("targets", {})

    modules = []
    for row in native["module"]:
        if row["id"] in skip_modules:
            continue
        r = dict(row)
        if r["file"] in file_map:
            r["file"] = file_map[r["file"]]
        modules.append(r)

    mixins = []
    for row in native["mixin"]:
        if row["id"] in skip_mixins:
            continue
        r = dict(row)
        old_target = r["target"]
        if old_target in target_map:
            r["target"] = target_map[old_target]
        # Keep binding self/game type references aligned with split crates where applicable.
        if "bindings" in r:
            new_bindings = []
            for b in r["bindings"]:
                nb = dict(b)
                ty = nb.get("ty", "")
                if "sunrise_client::game::" in ty and r["target"].startswith("sunrise_client_gameplay::"):
                    ty = ty.replace("sunrise_client::game::Game<", "sunrise_client_gameplay::game::ClientGame<")
                    ty = ty.replace("crate::game::Game<", "crate::game::ClientGame<")
                elif "crate::game::Game<" in ty and r["target"].startswith("sunrise_client_gameplay::"):
                    ty = ty.replace("crate::game::Game<", "crate::game::ClientGame<")
                elif "crate::game::Game<" in ty and r["target"].startswith("sunrise_gameplay_common::"):
                    ty = ty.replace("crate::game::Game<", "crate::game::CommonGame<")
                nb["ty"] = ty
                new_bindings.append(nb)
            r["bindings"] = new_bindings
        mixins.append(r)

    native["module"] = modules
    native["mixin"] = mixins
    mod["native"] = native
    return mod


def check_starling_checkout(tree: Path, pin: dict, native: dict) -> None:
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree, text=True).strip()
    if rev != pin["sunrise"]:
        raise ValueError(f"Starling checkout HEAD {rev} != pinned {pin['sunrise']}")
    patch = tree / "tools/mixins/narrow-reference-rule.patch"
    if not patch.is_file():
        raise ValueError(f"Missing mixins patch: {patch}")
    actual_sha = hashlib.sha256(patch.read_bytes()).hexdigest()
    if actual_sha != pin["mixins_patch_sha256"]:
        raise ValueError(f"Mixins patch sha256 {actual_sha} != pinned {pin['mixins_patch_sha256']}")

    missing_files = sorted({row["file"] for row in native["module"] if not (tree / row["file"]).is_file()})
    if missing_files:
        raise ValueError(f"Missing Starling module target files: {missing_files}")

    missing_targets = []
    for row in native["mixin"]:
        tgt = re.sub(r"<[^>]+>", "", row["target"])
        parts = tgt.split("::")
        fn_name = parts[-1]
        crate = parts[0].replace("_", "-")
        mod_parts = [p for p in parts[1:-1] if not (p and p[0].isupper())]
        base = tree / "crates" / crate / "src"
        candidates = (
            [base / "lib.rs"]
            if not mod_parts
            else [base.joinpath(*mod_parts).with_suffix(".rs"), base.joinpath(*mod_parts, "mod.rs")]
        )
        found = False
        for c in candidates:
            if not c.is_file():
                continue
            lines = c.read_text(encoding="utf-8", errors="replace").splitlines()
            for idx, line in enumerate(lines):
                if re.match(
                    rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?fn\s+{re.escape(fn_name)}\s*[<(]",
                    line,
                ):
                    ctx = "\n".join(lines[max(0, idx - 12):idx])
                    if "replaceable" in ctx:
                        found = True
                        break
            if found:
                break
        if not found:
            missing_targets.append((row["id"], row["target"]))
    if missing_targets:
        raise ValueError(f"Unresolved Starling mixin targets: {missing_targets}")


def prune_unused_sources(folder: Path, native: dict) -> None:
    """Keep sunrise-mod.toml sources and helpers consistent with the generated manifest."""
    referenced_helpers = {row["helper"] for row in native["mixin"]}
    referenced_modules = {row["source"] for row in native["module"]}
    for path in list((folder / "src/mixins").rglob("*.rs")):
        rel = path.relative_to(folder).as_posix()
        if rel not in referenced_helpers:
            path.unlink()
    for path in list((folder / "src/game").rglob("*.rs")):
        rel = path.relative_to(folder).as_posix()
        if rel not in referenced_modules:
            path.unlink()


def archive(folder: Path, path: Path) -> None:
    with zipfile.ZipFile(path, "x") as package:
        for file in sorted(f for f in folder.rglob("*") if f.is_file()):
            info = zipfile.ZipInfo(file.relative_to(folder).as_posix())
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def generate(output: Path, starling_tree: Path | None = None) -> tuple[dict, dict]:
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError(f"output already exists: {output}")
    pin = tomllib.loads(read(PORT / "pin.toml"))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".sunset-starling-") as temp:
        staged = Path(temp) / "sunset"
        sunrise.generate(staged)
        base_mod = tomllib.loads(read(staged / "sunrise-mod.toml"))
        mod = apply_starling_manifest(base_mod, pin)
        if starling_tree is not None:
            check_starling_checkout(starling_tree, pin, mod["native"])
        prune_unused_sources(staged, mod["native"])
        write(staged / "sunrise-mod.toml", sunrise.encode(mod))
        # Include the port note inside the package root.
        note = PORT / "README.md"
        if note.is_file():
            write(staged / "STARLING.md", read(note))
        if output.suffix == ".smod":
            bundle = Path(temp) / "sunset-starling.smod"
            archive(staged, bundle)
            output.write_bytes(bundle.read_bytes())
        else:
            staged.rename(output)
    return mod, pin


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="output .smod archive or directory")
    parser.add_argument("--starling", type=Path, help="validate every module file and mixin target against a Starling v0.9.3 checkout")
    args = parser.parse_args()
    try:
        mod, pin = generate(args.output, args.starling)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as err:
        parser.error(str(err))
    native = mod["native"]
    print(
        f"{mod['name']} {mod['version']} for Starling {pin['starling_version']} "
        f"({pin['abi']}, {native['sunrise'][:12]}): "
        f"{len(native['module'])} modules, {len(native['mixin'])} mixins -> {args.output}"
    )


if __name__ == "__main__":
    main()
