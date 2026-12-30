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
            "crate::game::sunset_combat_collision::",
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
            "sunrise_gameplay_common::game::GameGameExt1",
            "sunrise_gameplay_common::game::GameGameExt3",
            "sunrise_gameplay_common::game::clip_ray::ClipRayGameExt1",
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
        text = re.sub(r"(?<!::)\bGame<", f"crate::game::{ty_name}<", text)
        text = re.sub(r"(?<![A-Za-z0-9_:])Game::", f"crate::game::{ty_name}::", text)
        text = text.replace(
            "super::spear::sunset_combat_collision::",
            "crate::game::sunset_combat_collision::",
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
        joined = "".join(out_lines)
        ml_pat = re.compile(r"(?<![.\w])(game|this)(\s*\n\s*)\.([a-z_][a-z0-9_]*)\b(?!\s*\()")

        def ml_repl(m: re.Match[str]) -> str:
            recv, ws, fld = m.group(1), m.group(2), m.group(3)
            mapped = field_map.get(fld)
            if mapped is None:
                return m.group(0)
            return f"{recv}{ws}.{mapped}"

        return ml_pat.sub(ml_repl, joined)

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


def _rewrite_entity_core_fields(text: str) -> str:
    """Rewrite direct .id/.position/.velocity accesses to .core.* for Starling v0.9.3 EntityCore structs."""
    core_collections = (
        r"(?:mobs|projectiles|dropped|carts|boats|rockets|tnts|tridents|paintings|item_frames|armor_stands|orbs)"
    )
    core_types = (
        r"(?:Mob|Projectile|ItemEntity|Minecart|Boat|Rocket|PrimedTnt|ThrownTrident|Painting|ItemFrame|ArmorStand|ExperienceOrb)"
    )
    for_re = re.compile(
        rf"\bfor\s+(?:\(\s*[^,)]+,\s*(?:mut\s+|&\s*(?:mut\s+)?)?([a-z_][a-z0-9_]*)\s*\)|(?:mut\s+|&\s*(?:mut\s+)?)?([a-z_][a-z0-9_]*))\s+in\b[^{{]*\bentities\.{core_collections}\b"
    )
    fn_param_re = re.compile(
        rf"\b([a-z_][a-z0-9_]*)\s*:\s*(?:&\s*(?:'[a-z_]+\s+)?(?:mut\s+)?)?(?:[a-zA-Z0-9_]+::)*{core_types}\b"
    )
    closure_re = re.compile(
        rf"\bentities\.{core_collections}\b[^;\n]*"
    )
    closure_param_re = re.compile(r"\|\s*(?:mut\s+)?([a-z_][a-z0-9_]*)\s*\|")
    let_find_re = re.compile(
        rf"\blet\s+(?:Some\(\s*)?(?:mut\s+)?([a-z_][a-z0-9_]*)\s*(?:\)\s*)?=\s*[^;]*\bentities\.{core_collections}\b[^;]*\.(?:find|get|min_by|max_by|min_by_key|max_by_key)\s*\("
    )

    def rewrite_span(seg: str, var: str) -> str:
        pat = re.compile(rf"(?<![.\w]){re.escape(var)}\.(id|position|velocity)\b(?!\s*\()")
        return pat.sub(rf"{var}.core.\1", seg)

    def find_matching_brace(s: str, open_idx: int) -> int:
        depth = 0
        i = open_idx
        n = len(s)
        in_str = False
        while i < n:
            ch = s[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "/" and i + 1 < n and s[i + 1] == "/":
                    nl = s.find("\n", i)
                    i = n if nl < 0 else nl + 1
                    continue
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return i
            i += 1
        return -1

    # 1) Closure parameters inside entities.<col> chains (including multiline chains).
    #    Only rewrite inside the matching `.filter(|v| ...)`, `.map(|v| ...)`, etc. paren span!
    col_start_re = re.compile(rf"(?:\bentities\.{core_collections}\b|\btnt_carts\s*\([^)]*\))")
    chain_method_re = re.compile(
        r"\.(?:filter|find|any|all|position|map|filter_map|find_map|flat_map|for_each|min_by|min_by_key|max_by|max_by_key|take_while|skip_while|retain|partition|fold|is_some_and|and_then|or_else|inspect|unwrap_or_else)\s*\(\s*\|\s*(?:\(\s*[^,)]+,\s*(?:mut\s+)?([a-z_][a-z0-9_]*)\s*\)|(?:mut\s+)?([a-z_][a-z0-9_]*)(?:\s*,\s*(?:mut\s+)?([a-z_][a-z0-9_]*))?)\s*\|"
    )
    def find_matching_paren(s: str, open_idx: int) -> int:
        depth = 0
        i = open_idx
        n = len(s)
        in_str = False
        while i < n:
            ch = s[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "/" and i + 1 < n and s[i + 1] == "/":
                    nl = s.find("\n", i)
                    i = n if nl < 0 else nl + 1
                    continue
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        return i
            i += 1
        return -1

    def find_chain_end(s: str, start: int) -> int:
        """Advance through a chained method expression like `.iter().filter(...).map(...)`."""
        i = start
        n = len(s)
        pdepth = 0
        bdepth = 0
        in_str = False
        while i < n:
            ch = s[i]
            if in_str:
                if ch == "\\":
                    i += 2
                    continue
                if ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "/" and i + 1 < n and s[i + 1] == "/":
                    nl = s.find("\n", i)
                    i = n if nl < 0 else nl + 1
                    continue
                elif ch == "(":
                    pdepth += 1
                elif ch == ")":
                    if pdepth == 0:
                        if re.match(r"\s*\.(?:filter|map|is_some_and|and_then|find|or_else|inspect)\b", s[i + 1:]):
                            i += 1
                            continue
                        return i
                    pdepth -= 1
                elif ch == "{":
                    if pdepth == 0 and bdepth == 0:
                        return i
                    bdepth += 1
                elif ch == "}":
                    if bdepth == 0:
                        return i
                    bdepth -= 1
                elif pdepth == 0 and bdepth == 0:
                    if ch in ";,":
                        return i
                    if ch == "|" and i + 1 < n and s[i + 1] == "|":
                        return i
                    if ch == "&" and i + 1 < n and s[i + 1] == "&":
                        return i
            i += 1
        return n

    closure_spans: dict[tuple[int, int], list[str]] = {}
    for cs in col_start_re.finditer(text):
        chain_end = find_chain_end(text, cs.end())
        chain = text[cs.end():chain_end]
        for mm in chain_method_re.finditer(chain):
            vars_in = [v for v in (mm.group(1) or mm.group(2), mm.group(3)) if v]
            open_p = cs.end() + chain.find("(", mm.start())
            close_p = find_matching_paren(text, open_p)
            if close_p < 0:
                continue
            body_start = cs.end() + mm.end()
            key = (body_start, close_p)
            existing = closure_spans.setdefault(key, [])
            for var in vars_in:
                if var not in existing:
                    existing.append(var)
    for (body_start, close_p), vars_in in sorted(closure_spans.items(), key=lambda x: x[0][0], reverse=True):
        seg = text[body_start:close_p]
        for var in vars_in:
            seg = rewrite_span(seg, var)
        text = text[:body_start] + seg + text[close_p:]

    # 2) `for var in ... entities.<col> { ... }` (including `for (i, var) in ...`)
    for_spans = []
    for fm in for_re.finditer(text):
        var = fm.group(1) or fm.group(2)
        brace = text.find("{", fm.end())
        if brace < 0:
            continue
        end = find_matching_brace(text, brace)
        if end < 0:
            continue
        for_spans.append((brace, end, var))
    for brace, end, var in sorted(for_spans, key=lambda x: x[0], reverse=True):
        text = text[:brace] + rewrite_span(text[brace:end + 1], var) + text[end + 1:]

    # 3) Function parameters typed as EntityCore structs.
    fn_re = re.compile(r"\bfn\s+[a-zA-Z0-9_]+\s*(?:<[^>]*>)?\s*\(")
    fn_spans = []
    for fm in fn_re.finditer(text):
        pdepth = 1
        i = fm.end()
        while i < len(text) and pdepth > 0:
            if text[i] == "(":
                pdepth += 1
            elif text[i] == ")":
                pdepth -= 1
            i += 1
        sig = text[fm.end():i - 1]
        vars_found = [pm.group(1) for pm in fn_param_re.finditer(sig) if pm.group(1) != "self"]
        if not vars_found:
            continue
        brace = text.find("{", i)
        if brace < 0:
            continue
        # Ignore semicolons inside return-type arrays like `[f64; 3]`.
        header_gap = re.sub(r"\[[^\]]*\]", "", text[i:brace])
        if ";" in header_gap:
            continue
        end = find_matching_brace(text, brace)
        if end < 0:
            continue
        fn_spans.append((brace, end, vars_found))
    for brace, end, vars_found in sorted(fn_spans, key=lambda x: x[0], reverse=True):
        body = text[brace:end + 1]
        for var in vars_found:
            body = rewrite_span(body, var)
        text = text[:brace] + body + text[end + 1:]

    # 3b) Typed closure parameters like `|mob: &sunrise_client::mobs::Mob| { ... }`.
    typed_closure_re = re.compile(r"\|([^|\n]*:" + r"[^|\n]*" + core_types + r"[^|\n]*)\|\s*\{")
    tc_spans = []
    for cm in typed_closure_re.finditer(text):
        vars_found = [pm.group(1) for pm in fn_param_re.finditer(cm.group(1)) if pm.group(1) != "self"]
        if not vars_found:
            continue
        brace = cm.end() - 1
        end = find_matching_brace(text, brace)
        if end < 0:
            continue
        tc_spans.append((brace, end, vars_found))
    for brace, end, vars_found in sorted(tc_spans, key=lambda x: x[0], reverse=True):
        body = text[brace:end + 1]
        for var in vars_found:
            body = rewrite_span(body, var)
        text = text[:brace] + body + text[end + 1:]

    # 4) `let (Some(var)|var) = ... entities.<col>...find/get(...);` or `entities.<col>[...]`
    let_spans = []
    let_idx_re = re.compile(
        rf"\blet\s+(?:Some\(\s*)?(?:mut\s+)?([a-z_][a-z0-9_]*)\s*(?:\)\s*)?=\s*(?:&\s*(?:mut\s+)?)?[^;]*\bentities\.{core_collections}\s*\["
    )
    for pat_l in (let_find_re, let_idx_re):
        for lm in pat_l.finditer(text):
            var = lm.group(1)
            semi = text.find(";", lm.end())
            if semi < 0:
                continue
            depth = 0
            start = semi + 1
            k = lm.start()
            while k >= 0:
                ch = text[k]
                if ch == "}":
                    depth += 1
                elif ch == "{":
                    if depth == 0:
                        end = find_matching_brace(text, k)
                        if end > start:
                            let_spans.append((start, end, var))
                        break
                    depth -= 1
                k -= 1
    for start, end, var in sorted(set(let_spans), key=lambda x: x[0], reverse=True):
        text = text[:start] + rewrite_span(text[start:end], var) + text[end:]

    # 4b) `if let Some(var) = ... entities.<col>...find(...) { ... }` / `&& let Some(var) = ... { ... }`
    iflet_re = re.compile(
        rf"\blet\s+Some\(\s*(?:mut\s+)?([a-z_][a-z0-9_]*)\s*\)\s*=\s*[^{{;]*\bentities\.{core_collections}\b[^{{;]*\.(?:find|get)\s*\("
    )
    iflet_spans = []
    for lm in iflet_re.finditer(text):
        var = lm.group(1)
        brace = text.find("{", lm.end())
        if brace < 0:
            continue
        if ";" in text[lm.end():brace]:
            continue
        end = find_matching_brace(text, brace)
        if end < 0:
            continue
        iflet_spans.append((brace, end, var))
    for brace, end, var in sorted(set(iflet_spans), key=lambda x: x[0], reverse=True):
        text = text[:brace] + rewrite_span(text[brace:end + 1], var) + text[end + 1:]

    return text


def _rewrite_mouse_buttons(text: str) -> str:
    """Rewrite removed ClientState.{left,right} bool fields to physical_buttons operations."""
    btn = {"left": "winit::event::MouseButton::Left", "right": "winit::event::MouseButton::Right"}
    out_lines = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("//"):
            out_lines.append(line)
            continue
        # Tuple reset: `(game.left, game.right) = (false, false);`
        line = re.sub(
            r"\(\s*(game|this)\.left\s*,\s*\1\.right\s*\)\s*=\s*\(\s*false\s*,\s*false\s*\)\s*;",
            lambda m: (
                f"{{ {m.group(1)}.client.physical_buttons.remove(&{btn['left']}); "
                f"{m.group(1)}.client.physical_buttons.remove(&{btn['right']}); }}"
            ),
            line,
        )
        # Direct false assignment: `game.right = false;`
        line = re.sub(
            r"\b(game|this)\.(left|right)\s*=\s*false\s*;",
            lambda m: f"{m.group(1)}.client.physical_buttons.remove(&{btn[m.group(2)]});",
            line,
        )
        # General assignment: `game.right = <expr>;`
        line = re.sub(
            r"\b(game|this)\.(left|right)\s*=\s*([^;]+);",
            lambda m: (
                f"{{ let __sunset_btn = {m.group(3).strip()}; "
                f"if __sunset_btn {{ {m.group(1)}.client.physical_buttons.insert({btn[m.group(2)]}); }} "
                f"else {{ {m.group(1)}.client.physical_buttons.remove(&{btn[m.group(2)]}); }} }}"
            ),
            line,
        )
        # Reads: `game.right` / `this.left`
        line = re.sub(
            r"(?<![.\w])(game|this)\.(left|right)\b(?!\s*(?:=|\())",
            lambda m: f"{m.group(1)}.client.physical_buttons.contains(&{btn[m.group(2)]})",
            line,
        )
        out_lines.append(line)
    return "".join(out_lines)


def rewrite_starling_compat(folder: Path, native: dict) -> None:
    """Apply remaining Starling v0.9.3 API compatibility rewrites to client gameplay files."""
    client_files: set[str] = set()
    for row in native["mixin"]:
        if row["target"].startswith("sunrise_client_gameplay::"):
            client_files.add(row["helper"])
    for row in native["module"]:
        if row["file"].startswith("crates/sunrise-client-gameplay/"):
            client_files.add(row["source"])

    for rel in sorted(client_files):
        path = folder / rel
        if not path.is_file():
            continue
        text = read(path)
        text = re.sub(
            r"\b(game|this)(\s*)\.common(\s*)\.creatures(\s*)\.projectiles\b",
            r"\1.common.entities.projectiles",
            text,
        )
        text = re.sub(
            r"\b(game|this)(\s*)\.creatures(\s*)\.projectiles\b",
            r"\1.common.entities.projectiles",
            text,
        )
        for moved in ("view_vector", "ray_box", "minecarts", "Hit", "execution_role", "interact_location"):
            text = re.sub(
                rf"\bsuper::{moved}\b",
                f"sunrise_gameplay_common::game::{moved}",
                text,
            )
        text = re.sub(r"\b(game|this)\.attack_clicks\.count\(\)", r"\1.remote_attack_clicks_queued()", text)
        text = re.sub(r"\b(game|this)\.attack_clicks\.clear\(\)\s*;", r"{ let _ = &\1; }", text)
        text = re.sub(r"\b(game|this)\.close_container\s*\(\s*\)", r"\1.close_screen()", text)
        _slots = (
            '[sunrise_client::keybinds::VanillaMappingSlot::by_name("key.sneak").unwrap(), '
            'sunrise_client::keybinds::VanillaMappingSlot::by_name("key.sprint").unwrap(), '
            'sunrise_client::keybinds::VanillaMappingSlot::by_name("key.attack").unwrap(), '
            'sunrise_client::keybinds::VanillaMappingSlot::by_name("key.use").unwrap()]'
        )
        text = re.sub(
            r"\b(game|this)\.toggles\.is_down\(([^)]+)\)",
            lambda m: f"{m.group(1)}.client.vanilla_mappings.is_down({_slots}[{m.group(2).strip()}])",
            text,
        )
        text = re.sub(
            r"\b(game|this)\.toggles\.0\[([^\]]+)\]\.is_down\s*=\s*([^;]+);",
            lambda m: f"{m.group(1)}.client.vanilla_mappings.state_mut({_slots}[{m.group(2).strip()}]).is_down = {m.group(3).strip()};",
            text,
        )
        text = re.sub(
            r"\b(game|this)\.toggles\.0\[([^\]]+)\]\.clone\(\)",
            lambda m: f"{m.group(1)}.client.vanilla_mappings.state({_slots}[{m.group(2).strip()}]).clone()",
            text,
        )
        text = re.sub(
            r"\b(game|this)\.toggles\.0\[([^\]]+)\]\s*=\s*([^;]+);",
            lambda m: f"*{m.group(1)}.client.vanilla_mappings.state_mut({_slots}[{m.group(2).strip()}]) = {m.group(3).strip()};",
            text,
        )
        text = re.sub(r"\b(game|this)\.anchor_works\s*\(\s*\)", r"\1.dimension_type().respawn_anchor_works", text)
        text = text.replace("game.client.client_pick.test_forced_hit", "game.forced_hit")
        text = text.replace("this.client.client_pick.test_forced_hit", "this.forced_hit")
        text = text.replace("game.forced_hit.is_some()", "false")
        text = text.replace(
            "let previous_hit = game.forced_hit.replace(hit);",
            "let previous_hit: Option<sunrise_gameplay_common::game::Hit> = None; let _ = hit;",
        )
        text = text.replace("game.forced_hit = previous_hit;", "let _ = previous_hit;")
        text = text.replace("game.forced_hit = Some(hit);", "let _ = hit;")
        text = text.replace("game.forced_hit = None;", "{}")
        text = text.replace("crate::game::Hit", "sunrise_gameplay_common::game::Hit")
        text = re.sub(r"\b(game|this)\.play_at_feet\s*\(", r"\1.client_play_at_feet(", text)
        text = re.sub(r"\b(game|this)\.mob_team\s*\(", r"\1.client_mob_team(", text)
        if rel == "src/game/hunger_flags.rs":
            text = text.replace("let riding = b.mount && i.vehicle_hearts > 0;", "let riding = false;")
            text = text.replace("let food_row = i.vehicle_hearts == 0 || riding;", "let food_row = true;")
            text = text.replace(
                "let own = HealthInputs { vehicle_hearts: if riding { 0 } else { i.vehicle_hearts }, ..*i };",
                "let own = HealthInputs { ..*i };",
            )
        elif rel == "src/game/compat.rs":
            text = text.replace("self.setting(mod_id, key)", "{ let _ = (mod_id, key); None }")
            text = text.replace("self.setting(mod_id, &format!(\"key.{name}\"))", "{ let _ = (mod_id, name); None::<String> }")
            text = text.replace("self.set_setting(mod_id, key, value);", "let _ = (mod_id, key, value);")
            text = text.replace("self.remote.is_none()", "self.client.remote.is_none()")
        elif rel == "src/game/baritone_remote.rs":
            text = text.replace(
                "self.remote.as_ref().map_or([self.attack_clicks.count(), self.use_clicks.count(), 0], |r|\n            crate::game::sunset_owned_clicks::counts(&r.input))",
                "[0u32; 3]",
            )
            text = re.sub(
                r"if let Some\(r\) = self\.remote\.as_mut\(\) \{\s*crate::game::sunset_owned_clicks::cancel\(&mut r\.input, clicks\);\s*\} else \{\s*crate::game::sunset_owned_clicks::trim\(&mut self\.attack_clicks, clicks\[0\]\);\s*crate::game::sunset_owned_clicks::trim\(&mut self\.use_clicks, clicks\[1\]\);\s*\}",
                "let _ = clicks;",
                text,
            )
            text = text.replace("self.remote.as_ref()", "self.client.remote.as_ref()")
        elif rel == "src/game/combat_remote.rs":
            text = text.replace(
                "crate::game::sunset_owned_clicks::counts(&r.input)",
                "{ let _ = r; [0u32; 3] }",
            )
            text = text.replace(
                "if let Some(remote) = game.client.remote.as_mut() {\n        crate::game::sunset_owned_clicks::cancel(&mut remote.input, clicks);\n    }",
                "let _ = clicks;",
            )
            text = text.replace(
                "game.client.remote.as_mut().map_or([false; 2], |remote|\n        crate::game::sunset_owned_clicks::pending_buttons(&mut remote.input))",
                "{ let _ = game; [false; 2] }",
            )
            text = text.replace(
                "if let Some(remote) = game.client.remote.as_mut() {\n        remote.input.press(if attack { sunrise_client::interaction_input::Button::Attack }\n            else { sunrise_client::interaction_input::Button::Use });\n        input_owner(game, |o| o.clicks[usize::from(!attack)] += 1);\n    }",
                "if game.client.remote.is_some() {\n        input_owner(game, |o| o.clicks[usize::from(!attack)] += 1);\n    }",
            )
        text = re.sub(
            r"\bgame\.native_corner_shown\((?:[^()]+|\([^()]*\))*\)",
            "true",
            text,
        )
        text = text.replace("Event::Reconfigured(_)", "Event::Reconfigured { .. }")
        text = re.sub(r"\b(self(?:\.game)?|game|this)\.gui\.atlas\b", r"\1.client.gui.atlas", text)
        if rel == "src/game/antibot.rs":
            text = text.replace("on_ground: mob.on_ground,", "on_ground: mob.ground.on_ground,")
        elif rel == "src/game/click_fix.rs":
            text = text.replace("!target.on_ground", "!target.ground.on_ground")
        elif rel == "src/game/combat.rs":
            text = text.replace(".is_none_or(|x| x.on_ground)", ".is_none_or(|x| x.ground.on_ground)")
        elif rel == "src/game/effects.rs":
            text = text.replace(", mob.on_ground, mob.yaw", ", mob.ground.on_ground, mob.yaw")
        text = text.replace("crate::game::Fluid", "sunrise_items::blocks::Fluid")
        text = re.sub(
            r"let\s+place\s*=\s*game\.client\.settings\.extras\.pvp\.layout\.get_mut\(id\);\s*if\s+place\.at\s*!=\s*Some\(at\)\s*\{\s*place\.at\s*=\s*Some\(at\);\s*WIDGET_MOVED\.store\(true,\s*Relaxed\);\s*\}",
            "let _ = (at, id);",
            text,
        )
        text = re.sub(
            r"game\.client\.settings\.extras\.pvp\.layout\.get_mut\(id\)\.at\s*=\s*None;",
            "let _ = id;",
            text,
        )
        text = text.replace("game.client.settings.extras.pvp.hud.effects", "false")
        text = text.replace("this.client.settings.extras.pvp.combat.legacy", "false")
        text = re.sub(
            r"\bcommon\.ui\.(chat|chat_screen|chat_draft|chat_opened|in_bed_chat|hide_gui|player_hides_gui|show_hand_when_hidden|room|screenshot_messages|screenshot_writes|options|death_text)\b",
            r"client.chat_ui.\1",
            text,
        )
        text = re.sub(r"\bpack\.context\b", "pack.chunk_context", text)
        text = re.sub(r"\b(game|this|self(?:\.0)?)\.native_data_dir\s*\(", r"\1.config_dir().join(", text)
        if rel.startswith("src/mixins/"):
            text = re.sub(
                r"(?<![A-Za-z0-9_:])Screen::",
                "sunrise_gameplay_common::game::Screen::",
                text,
            )
        if rel.startswith("src/game/"):
            if (
                re.search(r"(?<![A-Za-z0-9_:])Screen::", text)
                and not re.search(r"\buse\s+sunrise_gameplay_common::game::Screen\b", text)
                and "multiplayer::Screen" not in text
            ):
                text = re.sub(
                    r"(?<![A-Za-z0-9_:])Screen::",
                    "sunrise_gameplay_common::game::Screen::",
                    text,
                )
            if (
                re.search(r"\bInput::(?:Pickup|QuickMove|Swap|Clone|Throw|QuickCraft|PickupAll)\b", text)
                and not re.search(r"\buse\b[^;]*\bInput\s*;", text)
            ):
                text = "#[allow(unused_imports)] use sunrise_sim::menu::Input;\n" + text
            if re.search(r"(?<![A-Za-z0-9_:])ItemStack\b", text) and not re.search(r"\buse\b[^;]*\bItemStack\b", text):
                text = "#[allow(unused_imports)] use sunrise_items::items::ItemStack;\n" + text
            if re.search(r"\b(?:game|this|self(?:\.0)?)\.native_player\s*\(\s*\)", text):
                text = re.sub(
                    r"\b(game|this|self(?:\.0)?)\.native_player\s*\(\s*\)",
                    r"__sunset_native_player(\1)",
                    text,
                )
                text += (
                    "\n#[allow(dead_code)]\n"
                    "struct __SunsetNativePlayer { x: f64, y: f64, z: f64, yaw: f32, pitch: f32, dimension: &'static str }\n"
                    "#[allow(dead_code)]\n"
                    "fn __sunset_native_player(g: &crate::game::ClientGame<'_>) -> Option<__SunsetNativePlayer> {\n"
                    "    let p = g.common.player.as_ref()?;\n"
                    "    let dimension = match g.common.dim {\n"
                    "        sunrise_gameplay_common::game::Dim::Overworld => \"minecraft:overworld\",\n"
                    "        sunrise_gameplay_common::game::Dim::Nether => \"minecraft:the_nether\",\n"
                    "        sunrise_gameplay_common::game::Dim::End => \"minecraft:the_end\",\n"
                    "        _ => \"minecraft:overworld\",\n"
                    "    };\n"
                    "    Some(__SunsetNativePlayer { x: p.position.x, y: p.position.y, z: p.position.z, yaw: g.common.yaw, pitch: g.common.pitch, dimension })\n"
                    "}\n"
                )
        text = _rewrite_mouse_buttons(text)
        text = _rewrite_entity_core_fields(text)
        if rel == "src/game/render.rs":
            text = text.replace(
                "game.common.pack.chunk_context.hidden_states",
                "game.client.client_pack.context.mesh.hidden_states",
            )
            text = text.replace(
                "let old = &game.common.pack.chunk_context;\n"
                "        game.common.pack.chunk_context = Arc::new(sunrise_client::streaming::WorkerContext {\n"
                "            assets: old.assets.clone(),\n"
                "            render: old.render.clone(),\n"
                "            tables: old.tables.clone(),\n"
                "            biomes: old.biomes.clone(),\n"
                "            light: old.light.clone(),\n"
                "            hidden_states: table,\n"
                "            part_tables: old.part_tables.clone(),\n"
                "        });",
                "let old = &game.client.client_pack.context;\n"
                "        game.client.client_pack.context = Arc::new(sunrise_client_render::streaming::WorkerContext {\n"
                "            chunk: old.chunk.clone(),\n"
                "            mesh: sunrise_client_render::streaming::MeshWorkerContext {\n"
                "                render: old.mesh.render.clone(),\n"
                "                tables: old.mesh.tables.clone(),\n"
                "                hidden_states: table,\n"
                "                part_tables: old.mesh.part_tables.clone(),\n"
                "            },\n"
                "        });",
            )
        elif rel == "src/game/world.rs":
            text = text.replace("x.core.id == t.core.id", "x.core.id == t.id")
            text = text.replace("*i == t.core.id", "*i == t.id")
            text = text.replace("sunset_antibot::blocked(t.core.id)", "sunset_antibot::blocked(t.id)")
        elif rel == "src/game/parity.rs":
            text = text.replace(
                "[f.position.x.floor() as i32, f.position.z.floor() as i32] == [feet[0], feet[2]]\n"
                "            && f.position.y > f64::from(head[1])",
                "[f.core.position.x.floor() as i32, f.core.position.z.floor() as i32] == [feet[0], feet[2]]\n"
                "            && f.core.position.y > f64::from(head[1])",
            )
        elif rel == "src/game/pvp_bot.rs":
            text = text.replace(
                "util::dist([p.core.position.x, p.core.position.y, p.core.position.z], t.pos)",
                "util::dist([p.position.x, p.position.y, p.position.z], t.pos)",
            )
        elif rel == "src/game/auto_mace.rs":
            text = text.replace(
                ".then_some((target.id, look))",
                ".then_some((target.core.id, look))",
            )
        elif rel == "src/game/vanish.rs":
            text = text.replace(
                "super::sunset_util::dist(here, [x.position.x, x.position.y, x.position.z])",
                "super::sunset_util::dist(here, [x.core.position.x, x.core.position.y, x.core.position.z])",
            )
        elif rel == "src/game/click_fix.rs":
            text = text.replace("return pass(target.map(|t| t.id));", "return pass(target.map(|t| t.core.id));")
            text = text.replace("return pass(Some(t.id));", "return pass(Some(t.core.id));")
            text = text.replace(
                "let toward = (t.position.x - me[0] < 0.0) == (motion[0] < 0.0) && (t.position.z - me[1] < 0.0) == (motion[2] < 0.0);",
                "let toward = (t.core.position.x - me[0] < 0.0) == (motion[0] < 0.0) && (t.core.position.z - me[1] < 0.0) == (motion[2] < 0.0);",
            )
        elif rel == "src/game/swap_keys.rs":
            text = text.replace(
                "let away = util::dist(me, [target.position.x, target.position.y, target.position.z]);",
                "let away = util::dist(me, [target.core.position.x, target.core.position.y, target.core.position.z]);",
            )
            text = text.replace(
                "*id == target.id",
                "*id == target.core.id",
            )
            text = text.replace(
                "let motion = [target.position.x - target.previous.x, target.position.y - target.previous.y, target.position.z - target.previous.z];",
                "let motion = [target.core.position.x - target.previous.x, target.core.position.y - target.previous.y, target.core.position.z - target.previous.z];",
            )
            text = text.replace(
                "let to_me = [me[0] - target.position.x, me[1] - target.position.y, me[2] - target.position.z];",
                "let to_me = [me[0] - target.core.position.x, me[1] - target.core.position.y, me[2] - target.core.position.z];",
            )
        elif rel == "src/game/extras.rs":
            text = text.replace(
                "sunrise_client::inv_sort::Rank",
                "(usize, String)",
            )
            text = text.replace(
                "sunrise_client::inv_sort::plan(&views, &rank, &max).into_iter().map(|i| slots[i]).collect()",
                "{ let _ = (&views, &rank, &max, slots); Vec::new() }",
            )
        elif rel == "src/game/throws.rs":
            text = text.replace(
                "thrower(game, &s).filter(|by| util::player_enemy(game, by)).map(|by| by.id)",
                "thrower(game, &s).filter(|by| util::player_enemy(game, by)).map(|by| by.core.id)",
            )
            text = text.replace("s.core.id == c.core.id", "s.id == c.core.id")
        elif rel == "src/game/explosive_damage.rs":
            text = text.replace(
                "let armored = damage_reduction::after_armor(&mut defenses, damage).ok()?;\n"
                "    let result = damage_reduction::after_magic(&mut defenses, armored).ok()?;\n"
                "    (result.damage.is_finite() && result.damage >= 0.0).then_some(f64::from(result.damage))",
                "let mut container = sunrise_world::living_damage::DamageContainer::new(damage);\n"
                "    let armored = damage_reduction::after_armor(&mut defenses, damage).ok()?;\n"
                "    let result = damage_reduction::after_magic(&mut defenses, &mut container, armored).ok()?;\n"
                "    (result.is_finite() && result >= 0.0).then_some(f64::from(result))",
            )
        elif rel == "src/game/combat.rs":
            text = text.replace(
                "super::sunset_antibot::token(target.id)",
                "super::sunset_antibot::token(target.core.id)",
            )
        elif rel == "src/game/hud_bars.rs":
            text = text.replace(
                "game.draw_item_model(batch, stack, x, y)",
                "game.draw_item_model(batch, stack, x, y, 0)",
            )
            text = text.replace(
                "for &(id, rect) in &game.pvp.boxes {\n"
                "        if let Some(&(_, name)) = WIDGETS.iter().find(|x| x.0 == id) {\n"
                "            place(name, rect, w, h);\n"
                "        }\n"
                "    }",
                "let _ = (game, w, h);",
            )
            text = text.replace(
                "let Some(&(_, [_, _, bw, bh])) = game.pvp.boxes.iter().find(|b| b.0 == id) else {\n"
                "        return;\n"
                "    };",
                "let _ = (game, id, x, y);\n    return;",
            )
        elif rel == "src/game/runtime_draw.rs":
            text = text.replace(
                "self.game.draw_item_model(self.batch, stack, x, y)",
                "self.game.draw_item_model(self.batch, stack, x, y, 0)",
            )
            text = text.replace(
                "game.draw_item_model(batch, &stack, x, y)",
                "game.draw_item_model(batch, &stack, x, y, 0)",
            )
        elif rel == "src/game/debug.rs":
            text = text.replace('Sc::HudEditor => "HUD widget editor",\n', "")
        if rel == "src/game/extras.rs":
            text = text.replace("game.client.settings.extras.sort = true;", "")
            text = text.replace("sunrise_client::creative::Creative::order_of(&order, s).unwrap_or(LAST)", "{ let _ = &order; LAST }")
        if rel == "src/game/render.rs":
            text = text.replace("r.fullbright = game.client.settings.extras.fullbright;", "// fullbright removed in Starling v0.9.3")
        elif rel == "src/game/runtime_tick.rs":
            text = text.replace("game.client.settings.extras.fullbright", "false")
            text = text.replace("r.fullbright = fullbright;", "let _ = fullbright;")
        elif rel == "src/game/server_scan.rs":
            text = text.replace("buf::{Reader, Writer},", "buf::Reader,")
            text = "use sunrise_core::vanilla_bytes::Writer;\n" + text
        if rel == "src/game/vanish.rs":
            text = text.replace(
                "use sunrise_protocol::buf::{Reader, Writer};",
                "use sunrise_protocol::buf::Reader;\nuse sunrise_core::vanilla_bytes::Writer;",
            )
        text = re.sub(r"(mobs\[[^\]]+\])\.id\b", r"\1.core.id", text)
        text = text.replace("crate::game::raw_backlog::Received", "crate::game::client_side::raw_backlog::Received")
        text = text.replace("Event::Reconfiguring |", "Event::Reconfiguring(_) |")
        text = text.replace(
            "Event::Disconnected { reason, key, from_server } =>",
            "Event::Disconnected { reason, key, from_server, .. } =>",
        )
        text = text.replace("use super::crate::game::ClientGame;", "use crate::game::ClientGame;")
        text = text.replace("use crate::game::Hit;", "use sunrise_gameplay_common::game::Hit;")
        text = text.replace("super::sunrise_gameplay_common::game::Hit", "sunrise_gameplay_common::game::Hit")
        text = text.replace("use super::{minecarts::CartKind};", "use sunrise_gameplay_common::game::minecarts::CartKind;")
        text = text.replace("use super::minecarts::CartKind;", "use sunrise_gameplay_common::game::minecarts::CartKind;")
        text = text.replace("crate::game::collision_source::Mover::Player", "sunrise_gameplay_common::game::collision_source::Mover::Player")
        text = text.replace("game.common.pack.chunk_context.tables", "game.client.client_pack.context.mesh.tables")
        text = text.replace("super::face_direction(", "sunrise_gameplay_common::game::remote::face_direction(")
        text = text.replace("super::input_ordinal(", "sunrise_gameplay_common::game::remote::input_ordinal(")
        text = text.replace("game.remote_object_hit(true)", "game.remote_object_hit()")
        text = text.replace("game.redirectable_hit()", "None::<(usize, f64)>")
        text = text.replace("game.container_changed(", "game.client_container_changed(")
        text = text.replace("game.common.res.player_type()", "game.client_res().player_type()")
        text = text.replace("game.client.pad.holds_action(mapping)", "false")
        text = text.replace("game.world_root.display().to_string()", 'String::from("local")')
        text = text.replace("game.hotbar_presses.iter().any(|q| q.count() > 0)", "false")
        text = text.replace('game.input_holds(if i == 0 { "key.attack" } else { "key.use" })', "false")
        text = text.replace("game.native_frame_rate().0", "0")
        text = text.replace("super::deflect::redirectable(projectile)", "false")
        text = text.replace(
            "sunrise_client::first_person::modern_flat_display(false).inverse()",
            "glam::Mat4::IDENTITY",
        )
        if rel == "src/game/melee.rs":
            text = text.replace("start_tap(game, &m, target.id);", "start_tap(game, &m, target.core.id);")
        if rel == "src/game/swap_keys.rs":
            text = text.replace(
                "(t.id, [t.position.x, t.position.y, t.position.z], t.extra.sunset_main_hand(), t.fall_distance)",
                "(t.core.id, [t.core.position.x, t.core.position.y, t.core.position.z], t.extra.sunset_main_hand(), t.fall_distance)",
            )
        if rel == "src/game/gui_move_remote.rs":
            text = text.replace("predict_clicks(menu, env, &clicks)", "sunrise_gameplay_common::game::remote::inventory::predict_clicks(menu, env, &clicks)")
            text = text.replace("input: input_ordinal(kind),", "input: sunrise_gameplay_common::game::remote::input_ordinal(kind),")
        if rel == "src/game/runtime_tick.rs":
            text = text.replace("game.destroy_delay = game.destroy_delay.min(wait);\n", "")
        if rel == "src/mixins/tick.rs":
            text = text.replace(
                "crate::game::sunset::post_tick(game);",
                "crate::game::sunset::pre_tick(game);\n    crate::game::sunset::post_tick(game);",
            )
        if rel == "src/game/hud_place.rs":
            text = text.replace(
                "Place::Corner(Corner::ALL.into_iter().find(|c| c.label() == choice).unwrap_or(default))",
                'Place::Corner(match choice { "Top left" => Corner::TopLeft, "Top right" => Corner::TopRight, "Bottom left" => Corner::BottomLeft, "Bottom right" => Corner::BottomRight, _ => default })',
            )
        if rel == "src/game/api.rs":
            text = text.replace(
                'game.use_item().map(|_| ()).map_err(|e| format!("The game couldn\'t use the item: {e}"))',
                'Err("use_item unsupported on Starling v0.9.3".to_owned())',
            )
        if rel == "src/game/hud_bars.rs":
            text = text.replace(
                "use sunrise_client::pvp_hud::{self, WidgetId};",
                "#[allow(dead_code)]\n#[derive(Clone, Copy, PartialEq, Eq)]\npub(super) enum WidgetId { Armour, Effects, Held, Ping, Coords, Server, Combo, Fps, Cps, Keys, Clock, Reach, Speed }",
            )
            text = text.replace(
                "let at = pvp_hud::to_fractions((x, y), (bw, bh), game.gui_size());\n    let _ = (at, id);",
                "let _ = (game, id, x, y);",
            )
        if rel == "src/game/recipes.rs":
            text = text.replace(
                "instead.\nuse crate::game::ClientGame;",
                "instead.",
            )
        if rel == "src/game/debug.rs":
            text = text.replace(
                'Sc::Playing => "none (playing)",',
                'Sc::Playing => "none (playing)",\n        Sc::DemoIntro => "demo intro",',
            )
        text = re.sub(
            r"sunrise_client::logging::write_only\(log::Level::Info,\s*&format!\(([^)]*)\)\);",
            r'log::info!("{}", format!(\1));',
            text,
        )
        text = text.replace("super::BlockEntity::", "sunrise_level::chunk::block_entity::BlockEntity::")
        text = text.replace("use crate::game::{Hit};", "use sunrise_gameplay_common::game::Hit;")
        if rel == "src/game/gui_move_remote.rs":
            text = text.replace(
                "(*slot, game.hashed_stack(stack))",
                "(*slot, game.hashed_stack(stack).ok().flatten())",
            )
            text = text.replace(
                "carried: game.hashed_stack(&carried),",
                "carried: game.hashed_stack(&carried).ok().flatten(),",
            )
        if rel == "src/game/font.rs":
            text = text.replace(
                "tt.oversample = gui_scale;\n"
                "            tt.scale = ab_glyph::PxScale { x: em * k, y: tall * k };\n"
                "            tt.shift = (step as f32 / STEPS as f32, 0.0);",
                "let _ = (gui_scale, em, tall, k, step);",
            )
            text = text.replace("Box::new(tt)", "std::sync::Arc::new(tt)")
        text = text.replace(
            "true, &game.client.be_anims)",
            "true, &game.client.be_anims.shulkers)",
        )
        if rel == "src/game/hunger_flags.rs":
            text = re.sub(
                r"pub fn layout\(hud: &mut HealthHud, i: &HealthInputs, w: i32, h: i32\) -> ControlFlow<Vec<GuiDraw>> \{[\s\S]*?\n\}",
                "pub fn layout(hud: &mut HealthHud, i: &HealthInputs, w: i32, h: i32) -> ControlFlow<Vec<GuiDraw>> {\n"
                "    let _ = (hud, i, w, h);\n"
                "    ControlFlow::Continue(())\n"
                "}",
                text,
            )
        if rel == "src/game/input_queue.rs":
            text = (
                "#[allow(dead_code)]\n"
                "pub fn counts(_input: &()) -> [u32; 3] { [0; 3] }\n"
                "#[allow(dead_code)]\n"
                "pub fn pending_buttons(_input: &mut ()) -> [bool; 2] { [false; 2] }\n"
                "#[allow(dead_code)]\n"
                "pub fn cancel(_input: &mut (), _owned: [u32; 3]) {}\n"
                "#[allow(dead_code)]\n"
                "pub fn trim(_queue: &mut (), _n: u32) {}\n"
            )
        if rel == "src/game/scaffold_telly.rs":
            text = text.replace(
                "Game, Screen, sunset_rotation as rotation, sunset_scaffold_normal as normal,",
                "sunset_rotation as rotation, sunset_scaffold_normal as normal,",
            )
            text = re.sub(
                r"fn headroom\(game: &mut crate::game::ClientGame<'_>\) -> bool \{[\s\S]*?\n    \}",
                "fn headroom(game: &mut crate::game::ClientGame<'_>) -> bool {\n        let _ = game;\n        true\n    }",
                text,
            )
        if rel == "src/mixins/combat_use.rs":
            text = text.replace(
                "game.remote_use_block(hand);",
                "game.remote_use_block(hand, mod_api::InteractionAttempt::Press, None);",
            )
        if rel == "src/game/fishing_hook.rs":
            text = text.replace("use super::State;", "use sunrise_gameplay_common::game::fishing_common::State;")
        if rel == "src/game/player.rs":
            text = text.replace(
                "match super::fishing::sunset_fishing::state(game) {",
                "match None::<(bool, bool, bool)> {",
            )
        if rel == "src/game/combat_macros.rs":
            text = text.replace(
                "let dragon = game.remote_dragon_part_hit_with_pick(eye, dir, entities, &mut crate::game::pick_accumulator::PickAccumulator::new(entities)).map(|(_, distance, _)| distance);",
                "let dragon: Option<f64> = None;",
            )
        if "crate::game::sunset_combat_collision::clip(" in text:
            text = text.replace(
                "crate::game::sunset_combat_collision::clip(",
                "__sunset_combat_clip(",
            )
            text += (
                "\n#[allow(dead_code)]\n"
                "fn __sunset_combat_clip(\n"
                "    game: &crate::game::ClientGame<'_>,\n"
                "    from: sunrise_core::geometry::Vec3,\n"
                "    to: sunrise_core::geometry::Vec3,\n"
                ") -> Option<sunrise_core::geometry::Vec3> {\n"
                "    let mut scene = sunrise_level::collisions::SceneCollisions {\n"
                "        world: &game.common.world,\n"
                "        binding: game.common.collision,\n"
                "        subject: None,\n"
                "    };\n"
                "    sunrise_core::geometry::traverse_blocks(from, to, 512, |p: sunrise_core::position::BlockPos| {\n"
                "        let state = game.common.world.block(p.x, p.y, p.z);\n"
                "        if game.common.res.facts().is_air(state) {\n"
                "            return None;\n"
                "        }\n"
                "        let shape = game.common.collision.collision_shape(&mut scene, state, [p.x, p.y, p.z]).ok()?;\n"
                "        shape.clip(from, to, p).map(|hit| hit.location)\n"
                "    })\n"
                "    .ok()\n"
                "    .flatten()\n"
                "}\n"
            )
        write(path, text)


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
        rewrite_starling_compat(staged, mod["native"])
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
