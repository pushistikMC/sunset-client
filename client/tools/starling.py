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
            target_type = None
            if r["target"].startswith("sunrise_client_gameplay::"):
                target_type = "ClientGame"
            elif r["target"].startswith("sunrise_gameplay_common::"):
                target_type = "CommonGame"
            new_bindings = []
            for b in r["bindings"]:
                nb = dict(b)
                ty = nb.get("ty", "")
                if target_type is not None:
                    ty = ty.replace("sunrise_client::game::Game<", f"{r['target'].split('::')[0]}::game::{target_type}<")
                    ty = ty.replace("crate::game::Game<", f"crate::game::{target_type}<")
                    ty = re.sub(r"(?<!::)\bGame<", f"crate::game::{target_type}<", ty)
                nb["ty"] = ty
                new_bindings.append(nb)
            r["bindings"] = new_bindings
        if r.get("id") == "hud":
            r["kind"] = "RETURN"
            r.pop("selector", None)
            r.pop("ordinal", None)
            r.pop("require", None)
            r["bindings"] = [
                {"name": "value", "ty": "()", "value": "$value"},
                *[b for b in r.get("bindings", []) if b.get("name") not in ("corners", "value")],
            ]
        elif r.get("id") == "turn":
            for b in r.get("bindings", []):
                if b.get("value") == "xo":
                    b["value"] = "dx"
                elif b.get("value") == "yo":
                    b["value"] = "dy"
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

    def crate_lib_path(crate_folder: str) -> Path:
        cargo = tree / "crates" / crate_folder / "Cargo.toml"
        if not cargo.is_file():
            return tree / "crates" / crate_folder / "src" / "lib.rs"
        txt = cargo.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'\[lib\][^\[]*?path\s*=\s*"([^"]+)"', txt, re.S)
        if m:
            return (cargo.parent / m.group(1)).resolve()
        return (cargo.parent / "src" / "lib.rs").resolve()

    path_attr_re = re.compile(r'#\[path\s*=\s*"([^"]+)"\]')
    include_re = re.compile(r'\binclude!\s*\(\s*"([^"]+)"\s*\)')
    mod_cache: dict[str, dict[str, list[Path]]] = {}

    def crate_modules(crate_key: str) -> dict[str, list[Path]]:
        if crate_key in mod_cache:
            return mod_cache[crate_key]
        lib_rs = crate_lib_path(crate_key.replace("_", "-"))
        mod_to_files: dict[str, list[Path]] = {}
        visited: set[tuple[Path, str]] = set()

        def walk(rs_file: Path, mod_path: str) -> None:
            rs_file = rs_file.resolve()
            if not rs_file.is_file():
                return
            visit_key = (rs_file, mod_path)
            if visit_key in visited:
                return
            visited.add(visit_key)
            mod_to_files.setdefault(mod_path, [])
            if rs_file not in mod_to_files[mod_path]:
                mod_to_files[mod_path].append(rs_file)
            text = rs_file.read_text(encoding="utf-8", errors="replace")
            pending_path: str | None = None
            brace_depth = 0
            is_root_file = (rs_file == lib_rs) or (rs_file.name == "mod.rs")
            for raw_line in text.splitlines():
                s = raw_line.strip()
                if s.startswith("//"):
                    continue
                if brace_depth == 0:
                    m_inc = include_re.search(s)
                    if m_inc:
                        walk((rs_file.parent / m_inc.group(1)).resolve(), mod_path)
                        continue
                    m_path = path_attr_re.search(s)
                    if m_path:
                        pending_path = m_path.group(1)
                    m_mod = re.match(r'(?:pub(?:\([^)]*\))?\s+)?mod\s+([a-zA-Z0-9_]+)\s*;', s)
                    if m_mod:
                        name = m_mod.group(1)
                        if pending_path:
                            if is_root_file:
                                child = rs_file.parent / pending_path
                            else:
                                alt = rs_file.parent / rs_file.stem / pending_path
                                child = alt if alt.is_file() else (rs_file.parent / pending_path)
                        else:
                            base = rs_file.parent if is_root_file else (rs_file.parent / rs_file.stem)
                            c1 = base / f"{name}.rs"
                            c2 = base / name / "mod.rs"
                            child = c1 if c1.is_file() else c2
                        walk(child, f"{mod_path}::{name}")
                        pending_path = None
                    elif s and not s.startswith("#["):
                        pending_path = None
                brace_depth += s.count("{") - s.count("}")
                if brace_depth < 0:
                    brace_depth = 0

        walk(lib_rs, crate_key)
        mod_cache[crate_key] = mod_to_files
        return mod_to_files

    rep_re = re.compile(r'#\[(?:sunrise_mod_api_macros::)?replaceable(?:\([^)]*\))?\]')
    impl_re = re.compile(r"^\s*impl(?:<[^>]*>)?\s+(?:[A-Za-z0-9_:'\s<>]+?\s+for\s+)?([A-Za-z0-9_:<>'_ ]+?)\s*\{")
    missing_targets = []
    for row in native["mixin"]:
        raw_tgt = row["target"]
        tgt = re.sub(r"<[^>]+>", "", raw_tgt)
        # Split module path vs literal impl self_ty (which may be qualified, e.g. crate::game::ClientGame<'_>).
        m_qual = re.match(r"^(.*?)::((?:crate::game::)?[A-Z][A-Za-z0-9_]*(?:<[^>]*>)?)::([a-zA-Z0-9_]+)$", raw_tgt)
        if m_qual:
            mod_path, expected_owner, fn_name = m_qual.group(1), m_qual.group(2), m_qual.group(3)
        else:
            parts = tgt.split("::")
            mod_path, expected_owner, fn_name = "::".join(parts[:-1]), None, parts[-1]
        crate_key = mod_path.split("::")[0]
        candidates = crate_modules(crate_key).get(mod_path, [])
        fn_re = re.compile(
            rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?fn\s+{re.escape(fn_name)}\s*[<(]"
        )
        found = False
        for c in candidates:
            lines = c.read_text(encoding="utf-8", errors="replace").splitlines()
            brace_depth = 0
            cur_impl = None
            for idx, line in enumerate(lines):
                stripped = line.strip()
                if stripped.startswith("//"):
                    continue
                if brace_depth == 0:
                    m_imp = impl_re.match(line)
                    if m_imp:
                        cur_impl = m_imp.group(1).strip()
                if fn_re.match(line):
                    ctx = "\n".join(lines[max(0, idx - 15):idx])
                    if rep_re.search(ctx):
                        actual_owner = cur_impl if brace_depth == 1 else None
                        if actual_owner == expected_owner:
                            found = True
                            break
                brace_depth += stripped.count("{") - stripped.count("}")
                if brace_depth <= 0:
                    brace_depth = 0
                    cur_impl = None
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


def rewrite_game_imports(text: str, game_type: str, *, add_imports: bool = True) -> str:
    """Move imported game types to the paths used by Starling's split game crates."""
    dim_crate = "sunrise_client" if game_type == "ClientGame" else "sunrise_gameplay_common"
    moved = {
        "Game": f"crate::game::{game_type}",
        "Dim": f"{dim_crate}::game::Dim",
        "Screen": "sunrise_gameplay_common::game::Screen",
    }
    imports: set[str] = set()

    def split_items(items: str) -> list[str]:
        result = []
        depth = 0
        start = 0
        for index, char in enumerate(items):
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == "," and depth == 0:
                result.append(items[start:index].strip())
                start = index + 1
        result.append(items[start:].strip())
        return [item for item in result if item]

    def rewrite_group(match: re.Match[str]) -> str:
        root, grouped_items = match.groups()
        items = split_items(grouped_items)
        keep = []
        for item in items:
            if item in moved:
                imports.add(moved[item])
            else:
                keep.append(item)
        if not keep:
            return ""
        return f"use {root}::{{" + ", ".join(keep) + "};"

    text = re.sub(r"use (super|crate::game)::\{((?:[^{}]|\{[^{}]*\})*)\};", rewrite_group, text)
    for name, path in moved.items():
        for root in ("super", "crate::game"):
            text = re.sub(rf"\buse {root}::{name}\s*;", "", text)
            text = re.sub(rf"\b{root}::{name}\b", path, text)
    if add_imports and re.search(rf"\b{game_type}\b", text) and f"use crate::game::{game_type};" not in text:
        imports.add(f"crate::game::{game_type}")
    if add_imports and imports:
        text = "\n".join(f"use {path};" for path in sorted(imports)) + "\n" + text
    return text


def rewrite_screen_effect_inputs(text: str) -> str:
    return text.replace("        fire_lower: input.fire_lower,\n", "")


def rewrite_game_types(folder: Path, native: dict) -> None:
    """Align Game<...>/Game:: type references in staged helpers and modules with Starling 0.9.3 split crates."""
    helper_targets: dict[str, set[str]] = {}
    for row in native["mixin"]:
        target = row["target"]
        if target.startswith("sunrise_client_gameplay::"):
            ty_name = "ClientGame"
        elif target.startswith("sunrise_gameplay_common::"):
            ty_name = "CommonGame"
        else:
            continue
        helper_targets.setdefault(row["helper"], set()).add(ty_name)

    for helper, ty_names in helper_targets.items():
        if len(ty_names) != 1:
            raise ValueError(f"Helper {helper} is shared across incompatible game types: {sorted(ty_names)}")
        ty_name = next(iter(ty_names))
        path = folder / helper
        text = read(path)
        text = text.replace("sunrise_client::game::Game<", f"sunrise_client_gameplay::game::{ty_name}<")
        text = text.replace("crate::game::Game<", f"crate::game::{ty_name}<")
        text = re.sub(r"(?<!::)\bGame<", f"crate::game::{ty_name}<", text)
        text = re.sub(r"(?<![A-Za-z0-9_:])Game::", f"crate::game::{ty_name}::", text)
        text = text.replace(
            "super::spear::sunset_combat_collision::",
            "sunrise_gameplay_common::game::spear::sunset_combat_collision::",
        )
        text = rewrite_game_imports(text, ty_name, add_imports=False)
        if helper == "src/mixins/hud.rs":
            text = (
                "// The HUD: ESP, tracers, name tags, then the watermark, module list and\n"
                "// coordinates in their corners.\n"
                "fn sunset_hud(\n"
                "    value: (),\n"
                "    game: &mut crate::game::ClientGame<'_>,\n"
                "    batch: &mut sunrise_client::hud::HudBatch,\n"
                ") {\n"
                "    let _ = value;\n"
                "    if !::sunset_core::lifecycle::RUNTIME.running() { return; }\n\n"
                "    let mut corners = sunrise_client::extras_hud::Corners::new(\n"
                "        batch.width,\n"
                "        batch.height,\n"
                "        game.effect_rows_height(),\n"
                "    );\n"
                "    crate::game::sunset::hud(game, batch, &mut corners);\n"
                "}\n"
            )
        elif helper in ("src/mixins/chat_suggest_key.rs", "src/mixins/chat_suggest_click.rs", "src/mixins/turn.rs"):
            text = text.replace("std::ops::ControlFlow<()>", "std::ops::ControlFlow<bool>")
            text = text.replace("std::ops::ControlFlow::Break(())", "std::ops::ControlFlow::Break(true)")
        elif helper == "src/mixins/atmosphere_stars_hook.rs":
            text = text.replace(
                "std::ops::ControlFlow<(Vec<Vertex>, Option<(glam::Mat4, f32)>)>",
                "std::ops::ControlFlow<(Vec<Vertex>, Vec<CelestialBody>, Option<(glam::Mat4, f32)>)>",
            )
        write(path, text)

    for row in native["mixin"]:
        if row["helper"] == "src/mixins/overlay_hook.rs":
            path = folder / row["helper"]
            write(path, rewrite_screen_effect_inputs(read(path)))

    particle_add = folder / "src/mixins/particle_add.rs"
    if particle_add.is_file():
        text = read(particle_add)
        text = text.replace("std::ops::ControlFlow<()>", "std::ops::ControlFlow<bool>")
        text = text.replace("std::ops::ControlFlow::Break(())", "std::ops::ControlFlow::Break(false)")
        write(particle_add, text)

    # Fix hand_item.rs call to removed sunrise_client::first_person::is_modern_flat_display
    hand_item_helper = folder / "src/mixins/hand_item.rs"
    if hand_item_helper.is_file():
        text = read(hand_item_helper)
        text = re.sub(
            r"(?:horizon_client|sunrise_client)::first_person::is_modern_flat_display\([^)]*\)",
            "false",
            text,
        )
        write(hand_item_helper, text)

    side_game_ext_imports = "\n".join(
        f"#[allow(unused_imports)] use {path} as _;"
        for path in (
            "sunrise_gameplay_common::game::pick_ray::PickRayGameExt1",
            "sunrise_gameplay_common::game::side_ops::presentation::PresentationSideGameExt",
            "sunrise_gameplay_common::game::held_items::HeldItemsGameExt1",
            "sunrise_gameplay_common::game::tables::GameItems",
            "sunrise_gameplay_common::game::tables::WorldTablesExt",
            "sunrise_gameplay_common::game::native_hooks::base::BaseGameExt1",
            "sunrise_gameplay_common::game::native_server::NativeServerGameExt1",
            "sunrise_gameplay_common::game::game_mode_common::GameModeCommonGameExt1",
            "sunrise_gameplay_common::game::spear::SpearGameExt1",
            "sunrise_gameplay_common::game::native_entity_refs_common::NativeEntityRefsCommonGameExt1",
            "sunrise_gameplay_common::game::native_hooks::mod_settings::ModSettingsGameExt",
            "sunrise_gameplay_common::game::collision_source::CollisionSourceGameExt1",
        )
    )

    for row in native["module"]:
        target_file = row["file"]
        if target_file.startswith("crates/sunrise-client-gameplay/"):
            ty_name = "ClientGame"
        elif target_file.startswith("crates/sunrise-gameplay-common/"):
            ty_name = "CommonGame"
        else:
            continue
        path = folder / row["source"]
        text = read(path)
        text = text.replace("sunrise_client::game::Game<", f"sunrise_client_gameplay::game::{ty_name}<")
        text = text.replace("crate::game::Game<", f"crate::game::{ty_name}<")
        text = re.sub(r"\bGame<", f"{ty_name}<", text)
        text = re.sub(r"(?<![A-Za-z0-9_])Game::", f"{ty_name}::", text)
        text = text.replace(
            "super::spear::sunset_combat_collision::",
            "sunrise_gameplay_common::game::spear::sunset_combat_collision::",
        )
        text = rewrite_game_imports(text, ty_name)
        if ty_name == "ClientGame":
            text = side_game_ext_imports + "\n" + text
        write(path, text)

    # Verify every binding's name and type match the helper parameter list in declaration order.
    bad_bindings = []
    for row in native["mixin"]:
        bindings = row.get("bindings", [])
        if not bindings:
            continue
        code = read(folder / row["helper"])
        m_fn = re.search(r"\bfn\s+[a-zA-Z0-9_]+\s*\(", code)
        if not m_fn:
            bad_bindings.append((row["id"], "no fn signature"))
            continue
        start = m_fn.end()
        pdepth = 1
        end = start
        while end < len(code) and pdepth > 0:
            if code[end] == "(":
                pdepth += 1
            elif code[end] == ")":
                pdepth -= 1
            end += 1
        sig = code[start:end - 1]
        params = []
        depth = 0
        buf = []
        for i, ch in enumerate(sig):
            if ch in "<([":
                depth += 1
            elif ch == ">" and (i == 0 or sig[i - 1] != "-"):
                depth -= 1
            elif ch in ")]":
                depth -= 1
            elif ch == "," and depth == 0:
                part = "".join(buf).strip()
                if part:
                    params.append(part)
                buf = []
                continue
            buf.append(ch)
        tail = "".join(buf).strip()
        if tail:
            params.append(tail)
        parsed = []
        for p in params:
            if ":" not in p:
                continue
            pname, pty = p.split(":", 1)
            parsed.append((pname.strip(), re.sub(r"\s+", "", pty.strip())))
        for idx, b in enumerate(bindings):
            bname = b["name"].strip()
            bty = re.sub(r"\s+", "", b["ty"].strip())
            if idx >= len(parsed) or parsed[idx] != (bname, bty):
                got = parsed[idx] if idx < len(parsed) else None
                bad_bindings.append((row["id"], f"param #{idx} expected ({bname!r}, {bty!r}), got {got!r}"))
    if bad_bindings:
        raise ValueError(f"Mismatched mixin bindings vs helper signatures: {bad_bindings[:10]}")


def rewrite_game_fields(folder: Path, native: dict, tree: Path) -> None:
    """Rewrite direct game.<field> / this.<field> accesses for Starling v0.9.3's split ClientGame { common, client }."""
    def parse_struct_fields(text: str, header_pat: str) -> dict[str, str]:
        m = re.search(header_pat, text, re.S)
        if not m:
            raise ValueError(f"Could not locate struct matching {header_pat}")
        out: dict[str, str] = {}
        for line in m.group(1).splitlines():
            s = line.strip()
            if s.startswith("//") or s.startswith("#[") or not s:
                continue
            mf = re.match(r"(?:pub(?:\([^)]*\))?\s+)?([a-z_][a-z0-9_]*)\s*:\s*(.+?)(?:,\s*)?$", s)
            if mf:
                out[mf.group(1)] = mf.group(2).strip().rstrip(",")
        return out

    cs_text = read(tree / "crates/sunrise-client-gameplay/src/game/client_side.rs")
    cg_text = read(tree / "crates/sunrise-gameplay-common/src/game.rs")
    es_text = read(tree / "crates/sunrise-gameplay-common/src/game/entities/entity_store.rs")
    client_types = parse_struct_fields(cs_text, r"pub struct ClientState\s*\{(.*?)\n\}")
    common_types = parse_struct_fields(cg_text, r"pub struct CommonGame<[^>]*>\s*\{(.*?)\n\}")
    entity_types = parse_struct_fields(es_text, r"pub struct EntityStore\s*\{(.*?)\n\}")

    field_map: dict[str, str] = {}
    for name, ty in client_types.items():
        if name in common_types:
            continue
        suffix = ".0" if ("ClientOnly<" in ty or "ClientShared<" in ty) else ""
        field_map[name] = f"client.{name}{suffix}"
    for name in common_types:
        if name in client_types:
            continue
        field_map[name] = f"common.{name}"
    for name in entity_types:
        if name not in field_map:
            field_map[name] = f"common.entities.{name}"

    pat = re.compile(r"(?<![.\w])(game|this)\.([a-z_][a-z0-9_]*)\b(?!\s*\()")

    def rewrite_code(text: str) -> str:
        out_lines = []
        for line in text.splitlines(keepends=True):
            if line.lstrip().startswith("//"):
                out_lines.append(line)
                continue
            # Preserve inline // comments untouched
            comment_idx = -1
            in_str = False
            i = 0
            while i < len(line):
                ch = line[i]
                if in_str:
                    if ch == "\\":
                        i += 2
                        continue
                    if ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                        comment_idx = i
                        break
                i += 1
            code_part = line if comment_idx < 0 else line[:comment_idx]
            comment_part = "" if comment_idx < 0 else line[comment_idx:]

            def repl(m: re.Match[str]) -> str:
                recv, fld = m.group(1), m.group(2)
                mapped = field_map.get(fld)
                if mapped is None:
                    return m.group(0)
                return f"{recv}.{mapped}"

            out_lines.append(pat.sub(repl, code_part) + comment_part)
        return "".join(out_lines)

    client_files: set[str] = set()
    for row in native["mixin"]:
        if row["target"].startswith("sunrise_client_gameplay::"):
            client_files.add(row["helper"])
    for row in native["module"]:
        if row["file"].startswith("crates/sunrise-client-gameplay/"):
            client_files.add(row["source"])

    for rel in sorted(client_files):
        path = folder / rel
        if path.is_file():
            write(path, rewrite_code(read(path)))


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
        rewrite_game_types(staged, mod["native"])
        if starling_tree is not None:
            rewrite_game_fields(staged, mod["native"], starling_tree)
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
