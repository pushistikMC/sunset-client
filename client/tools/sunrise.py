#!/usr/bin/env python3
"""Generate a separate, source-only Sunset mod for the pinned Sunrise SDK."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib
import zipfile

CLIENT = Path(__file__).resolve().parents[1]
SOURCE = CLIENT / "sunset"
PORT = CLIENT / "sunrise"


def read(path):
    return path.read_text(encoding="utf-8")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def rename(text):
    # Keep Sunset identifiers such as horizon_ticks and horizon_all intact.
    text = re.sub(r"\bhorizon_(?=\w+::|mod\b)", "sunrise_", text)
    return text.replace("crates/horizon-", "crates/sunrise-")


def rust(text):
    """Crate names and the nightly's explicit side and collision provider."""
    text = rename(text).replace("horizon-lan", "sunrise-lan").replace("horizon-local", "sunrise-local")
    text = text.replace("horizon-mods/", "sunrise-mods/").replace(".horizon-mod-data/", ".sunrise-mod-data/")
    text = text.replace("game.player_entity_collisions()",
                        "game.entity_collisions(crate::game::collision_source::Mover::Player)")
    return text.replace("sunrise_client::motion::MotionWorld {\n",
                        "sunrise_client::motion::MotionWorld {\n            side: &game_side!(game),\n")


def unique(rows, kind):
    ids = {r["id"] for r in rows}
    if len(ids) != len(rows):
        raise ValueError(f"duplicate {kind} id")
    return ids


def manifest(text, pin):
    mod = tomllib.loads(rename(text))
    mod["description"] = mod["description"].replace("for Horizon", "for Sunrise")
    native = mod["native"]
    if native["game"] != pin["game"] or native["mixins"] != pin["mixins"]:
        raise ValueError("game or mixins pin changed, review the Sunrise port")
    del native["horizon"]
    native["sunrise"] = pin["sunrise"]

    modules = unique(native["module"], "module")
    hooks = unique(native["mixin"], "mixin")
    skipped = set(pin["skip_modules"])
    edits = [*pin["skip_mixins"], *pin["targets"], *pin["replace"]]
    if len(edits) != len(set(edits)):
        raise ValueError("conflicting Sunrise mixin rules")
    stale = (skipped - modules) | (set(edits) - hooks)
    if stale:
        raise ValueError(f"stale Sunrise rules: {sorted(stale)}")

    native["module"] = [row for row in native["module"] if row["id"] not in skipped]
    result = []
    for row in native["mixin"]:
        name = row["id"]
        if name in pin["skip_mixins"]:
            continue
        if name in pin["targets"]:
            row["target"] = pin["targets"][name]
        if name in pin["replace"]:
            row = {"id": name, "helper": row["helper"], **pin["replace"][name]}
        result.append(row)
    native["mixin"] = result + pin["extra"]
    unique(native["mixin"], "mixin")
    return mod


def value(item):
    # The native manifest uses strings, bools, integers, arrays and inline tables.
    if isinstance(item, dict):
        return "{ " + ", ".join(f"{key} = {value(v)}" for key, v in item.items()) + " }"
    if isinstance(item, list):
        return "[" + ", ".join(map(value, item)) + "]"
    if isinstance(item, (str, int)):
        return json.dumps(item, ensure_ascii=False)
    raise ValueError(f"unsupported manifest value {item!r}")


def encode(mod):
    def fields(table, exclude):
        return [f"{k} = {value(v)}" for k, v in table.items() if k not in exclude]

    native = mod["native"]
    lines = fields(mod, ("native",)) + ["", "[native]"] + fields(native, ("module", "mixin"))
    for kind in ("module", "mixin"):
        for row in native[kind]:
            lines.extend(["", f"[[native.{kind}]]", *fields(row, ())])
    text = "\n".join(lines) + "\n"
    if tomllib.loads(text) != mod:
        raise ValueError("manifest did not survive TOML round trip")
    return text


def check_sdk(sdk, pin, native):
    meta = json.loads(read(sdk / "sdk.json"))
    if (meta["build"]["commit"] != pin["sunrise"] or meta["build"]["game"] != pin["game"]
            or meta["mixins"]["rev"] != pin["mixins"] or meta["mixins"]["patch"] != pin["mixins_patch_sha256"]):
        raise ValueError("wrong Sunrise SDK, game or patched mixins tool")
    index = json.loads(read(sdk / "build-data/functions.json"))
    if index["build"]["commit"] != pin["sunrise"]:
        raise ValueError("function index belongs to another Sunrise build")
    missing = [row["id"] for row in native["mixin"]
               if re.sub(r"<[^>]+>", "", row["target"]) not in index["functions"]]
    if missing:
        raise ValueError(f"unresolved Sunrise mixins: {missing}")


def check_checkout(tree, pin, native):
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tree, text=True).strip()
    patch = tree / "tools/mixins/narrow-reference-rule.patch"
    if rev != pin["sunrise"] or hashlib.sha256(patch.read_bytes()).hexdigest() != pin["mixins_patch_sha256"]:
        raise ValueError("wrong Sunrise source revision or mixins patch")
    for file in {row["file"] for row in native["module"]}:
        if not (tree / file).is_file():
            raise ValueError(f"missing Sunrise module target: {file}")


def check_plan(path, mod, folder):
    """Match the transformer's function replacement plan to the generated helpers."""
    plan = json.loads(read(path))
    native = mod["native"]
    revision = hashlib.sha256(native["sunrise"].encode()).hexdigest()
    if plan["inputs"].get(".horizon-revision") != revision:
        raise ValueError("plan belongs to another Sunrise revision")
    expected = {row["id"]: row for row in native["mixin"]}
    # The SDK rewrites the targets to generated traits in sunrise_patched.
    # The mod ID, injection ID, helper and call contract survive that rewrite.
    for entry in plan["injections"]:
        if entry["mod_id"] != mod["id"]:
            continue
        name = entry["injection_id"]
        row = expected.pop(name, None)
        if row is None:
            raise ValueError(f"unexpected or duplicate planned injection: {name}")
        if (entry["mod_version"] != mod["version"] or entry["kind"] != row["kind"]
                or entry["bindings"] != row.get("bindings", [])
                or entry["cancellable"] != row.get("cancellable", False)
                or entry["argument"] != row.get("argument")
                or entry["helper_source"].replace("\r\n", "\n") != read(folder / row["helper"])):
            raise ValueError(f"stale planned injection: {name}")
    if expected:
        raise ValueError(f"missing planned injections: {sorted(expected)}")


def stage(out, mod, pin):
    # Limit the package to tracked assets, the core crate and the sources the
    # generated manifest actually selects. Never pick up local SDKs or builds.
    native = mod["native"]
    selected = {row["source"] for row in native["module"]} | {row["helper"] for row in native["mixin"]}
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "src", "assets"], cwd=SOURCE)
    files = {name for name in tracked.decode("utf-8").split("\0") if name}
    core = {name for name in files if re.fullmatch(r"src/[^/]+\.rs", name)}
    skipped = set(pin["skip_sources"])
    if not skipped <= core or skipped & selected:
        raise ValueError("inconsistent Sunrise source exclusions")
    selected |= core - skipped
    overrides = {f.relative_to(PORT).as_posix() for f in (PORT / "src").rglob("*.rs")}
    if overrides - selected:
        raise ValueError(f"unused Sunrise helpers: {sorted(overrides - selected)}")
    available = files | overrides
    for name in sorted(selected):
        if name not in available or not name.startswith("src/") or not name.endswith(".rs"):
            raise ValueError(f"unknown source: {name}")
        text = read(PORT / name) if name in overrides else rust(read(SOURCE / name))
        write(out / name, text)
    for name in sorted(files):
        if name.startswith("assets/"):
            dest = out / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = (SOURCE / name).read_bytes()
            # Windows Git can also check out the font metadata with CRLF.
            if dest.suffix in (".json", ".txt"):
                data = data.replace(b"\r\n", b"\n")
            dest.write_bytes(data)
    write(out / "sunrise-mod.toml", encode(mod))
    cargo = read(SOURCE / "Cargo.toml").replace("horizon-mod-api", "sunrise-mod-api").replace(".horizon/sdk/", ".sunrise/sdk/")
    if "sunrise-mod-api" not in tomllib.loads(cargo)["dependencies"]:
        raise ValueError("unexpected Sunset Cargo dependencies")
    write(out / "Cargo.toml", cargo)
    write(out / "LICENSE", read(CLIENT.parent / "LICENSE"))

    # A context mismatch stops generation. Apply to the temporary source tree
    # only, including when the requested output directory is inside a checkout.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(out.parent)
    # Require every group so an incomplete port cannot produce a partial package.
    groups = ("world", "session", "render", "runtime")
    patch = "".join(read(PORT / "patches" / f"{name}.patch") for name in groups)
    patch = patch.replace("@SUNRISE_REVISION@", pin["sunrise"][:12])
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--no-index", "--whitespace=error", "-"],
                   input=patch.encode(), cwd=out, env=env, check=True)
    for name in selected:
        if not (out / name).is_file():
            raise ValueError(f"missing staged source: {name}")


def archive(folder, path):
    with zipfile.ZipFile(path, "x") as package:
        for file in sorted(f for f in folder.rglob("*") if f.is_file()):
            info = zipfile.ZipInfo(file.relative_to(folder).as_posix())
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def generate(output, sdk=None, checkout=None, plan=None):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError(f"output already exists: {output}")
    if any(output.resolve().is_relative_to(root) for root in (SOURCE, PORT)):
        raise ValueError("choose an output outside of the source trees")
    pin = tomllib.loads(read(PORT / "pin.toml"))
    mod = manifest(read(SOURCE / "horizon-mod.toml"), pin)
    if sdk:
        check_sdk(sdk, pin, mod["native"])
    if checkout:
        check_checkout(checkout, pin, mod["native"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".sunset-") as temp:
        folder = Path(temp) / "sunset"
        stage(folder, mod, pin)
        if plan:
            check_plan(plan, mod, folder)
        if output.suffix == ".smod":
            bundle = Path(temp) / "sunset.smod"
            archive(folder, bundle)
            os.link(bundle, output)
        else:
            folder.rename(output)
    return mod


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory or .smod archive")
    parser.add_argument("--sdk", type=Path, help="check the unpacked Sunrise SDK and every mixin target")
    parser.add_argument("--checkout", type=Path, help="check the pinned Sunrise checkout and mixins patch")
    parser.add_argument("--plan", type=Path, help="check every injection in a horizon-mixins plan JSON file")
    args = parser.parse_args()
    try:
        mod = generate(args.output, args.sdk, args.checkout, args.plan)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    native = mod["native"]
    print(f"{mod['name']} {mod['version']} for Sunrise {native['sunrise'][:12]} "
          f"({len(native['module'])} modules, {len(native['mixin'])} mixins) -> {args.output}")


if __name__ == "__main__":
    main()
