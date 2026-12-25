# Sunset Client for Starling 0.9.3 (arm64-v8a)

This directory adapts Sunset Client's Sunrise `.smod` port (`client/sunrise/` + `client/tools/sunrise.py`)
to **Starling v0.9.3** (`starling-client/starling` tag `v0.9.3`, commit
`e8f7d1528fd3384287110e52b62f770e0bae0df6`, `arm64-v8a`).

## What Changed From Sunrise `9425651`

- **Pin updated** in `client/starling/pin.toml`:
  - `sunrise = "e8f7d1528fd3384287110e52b62f770e0bae0df6"` (Starling `v0.9.3`)
  - `game = "26.3"`
  - `mixins = "e59da9094f0c2fdda6c627fe9eff22dec6a906f0"`
  - `mixins_patch_sha256 = "c4a46bf9564e024727ff7c1661bdab68336971aa00e663e2c0ad54431dbd92d7"` (identical to Starling `v0.9.3`)
- **Split-crate module & mixin retargeting**:
  - `sunrise-client/src/game*` → `crates/sunrise-client-gameplay/src/game*`,
    `crates/sunrise-gameplay-common/src/game*`, and `crates/sunrise-gameplay/src/game*`
  - `Game<'_>` → `ClientGame<'_>` / `CommonGame<'_>` / `ServerGame` as appropriate
  - Mixin helpers retain the target module's imports; Starling requires helper files to contain one private function and no top-level `use` lines.
  - `sunrise_client_input::input::modify_input` → `sunrise_game_data::move_input::modify_input`
  - `sunrise_client_lib::clock::FixedStep::advance` → `sunrise_sim::clock::FixedStep::advance`
  - `sunrise_client_lib::*` (`first_person`, `item_activation`, `net`, `player_sync`) → `sunrise_client::*`
- **Omitted hooks/modules** (target functions/files removed or refactored in Starling `v0.9.3`):
  - Module: `sort_buttons` (`extras/sorting.rs` does not exist in Starling `v0.9.3`)
  - Mixins: `crosshair_draw`, `crosshair_rect`, `debug_chat_signed`, `equip-legacy`, `hunger_bars`,
    `mount_hearts`, `mouse_key`, `multitask_click`, `press`, `screen_keys`, `sort`, `sort_draw`,
    `sort_press`, `swing-hand`, `zoom-fov`, `zoom-turn`
  - Plus the upstream Sunrise port exclusions (`client_spoofer`, `streamer_mode`, `ore_sim_source`, `seedcracker*`, etc.).

## Generate & Validate `.smod`

From the repository root (Python 3.11+, Git):

```sh
python3 client/tools/starling.py sunset-starling-0.9.3-arm64-v8a.smod
```

To verify every module file and mixin target against a `starling-client/starling` `v0.9.3` checkout:

```sh
python3 client/tools/starling.py sunset-starling-0.9.3-arm64-v8a.smod --starling /path/to/starling-v0.9.3
```

## Notes on Compiling for Android (`arm64-v8a`)

Because Starling native mods are Rust mixin bundles compiled against Starling's own game libraries for the
exact APK build (`tools/android_native_sdk.py` + Android NDK r28c + Rust `aarch64-linux-android`), the `.smod`
itself is a source package. Use `.github/workflows/build-starling-smod.yml` on GitHub Actions to assemble,
validate, and optionally run the full `arm64-v8a` native compile.

The optional native-build job applies `patches/android-native-sdk.patch` to the pinned Starling v0.9.3
checkout. It fixes missing dependency detection for `pub use sunrise_command as command` and re-exports
`raw_payloads` into the mirrored client-lib crate root, both required by the generated native patch crates.
It also derives each generated patch crate's direct dependencies from its matching split-game crate,
including local aliases and Android/non-macOS target dependencies, so rendering crates such as `wgpu`,
`ab_glyph`, and Sunrise's theme/command crates are available to copied source.
