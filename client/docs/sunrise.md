# Sunset on Sunrise

Horizon is still the default target. The optional Sunrise build uses a separate profile and the same
`sunset` mod ID. Use a fresh profile so the clients keep their own settings, worlds and native builds.

This port targets [Sunrise 26.3 nightly 9425651](https://github.com/sunrise-org/sunrise/tree/94256510f74e6843754e0a93fd9e4da7e45b1056).
The exact game, mixins revision, patch hash and hook overrides live in [pin.toml](../sunrise/pin.toml).
The launcher needs that build. A different nightly can have an incompatible function index.

## Make a package

From the Sunset Git checkout, with Git and Python 3.11 or newer, choose a new output path.

```sh
python client/tools/sunrise.py dist/sunset-sunrise.smod
```

The archive has a flat `sunrise-mod.toml`, Cargo project, selected Rust sources, assets and Sunset licence.
It contains no game, SDK, compiled library or Minecraft resources. To generate an unpacked source project
for development, give a directory instead of an archive name.

```sh
python client/tools/sunrise.py dist/sunrise/sunset
```

The generator reads [Sunset's Horizon manifest](../sunset/horizon-mod.toml) and carries over the metadata,
modules, hook order and bindings. It applies the Sunrise overrides and [compatibility patches](../sunrise/patches/)
only in a temporary folder beside the output. Stale rules, patch conflicts and existing output paths stop the build.

## Install on desktop

Use the [official Sunrise launcher](https://github.com/sunrise-org/sunrise-launcher/releases/tag/v1.4.1)
and your own Minecraft Java Edition resources. These examples use its CLI. On Windows, use
`sunrise-launcher.exe` or the full path to it. Sign in through Sunrise for normal play.
Native code runs with your account's permissions. Review the source before granting trust.

1. Sign in and prepare a separate profile on the exact game build. If you have the files locally,
   add `--minecraft PATH_TO_MINECRAFT` to `prepare`. Skip profile creation if it already exists.

   ```sh
   sunrise-launcher install nightly-2026-11-20-9425651
   sunrise-launcher prepare --version nightly-2026-11-20-9425651
   sunrise-launcher instance create Sunset-Sunrise
   sunrise-launcher switch nightly-2026-11-20-9425651 --profile Sunset-Sunrise
   ```

2. If you made the archive, extract it to a **new** folder. Skip extraction if you generated the
   source directory directly.

   ```sh
   python -m zipfile -e dist/sunset-sunrise.smod dist/sunrise/sunset
   ```

3. Build the folder containing `sunrise-mod.toml` and select the profile. The launcher downloads the
   matching SDK. Skip `rust install` if the portable toolchain is already installed.

   ```sh
   sunrise-launcher rust install
   sunrise-launcher native-build dist/sunrise/sunset --instance Sunset-Sunrise --version nightly-2026-11-20-9425651 --trust-native-code
   sunrise-launcher instance show Sunset-Sunrise
   sunrise-launcher instance select Sunset-Sunrise
   ```

4. Confirm that `instance show --json` has a `pinned` build starting with `native-9425651-`.
   Launch that profile. Check **Options → Mods → Sunset** and type `.settings crosshair` in a local
   world. Use `.menu` to open ClickGUI. `.panic` stops Sunset until restart and leaves its Mods entry visible.

## Compatibility

The 2.1.2 port uses the stock SDK's function replacement system. It redirects inventory, chunk, HUD,
movement input, hand and connection hooks to this nightly's methods. `.relog` uses Sunrise's one-shot
retry. The disconnected screen's **Cancel Reconnecting** and **Back** buttons cancel the countdown.
The Horizon launcher and release pipeline stay unchanged.

- Ore Sim and the associated seed search require Horizon's world generation extension. The port omits
  them. Baritone's optional companion is separate and isn't bundled or tested here.
- The stock SDK lacks the fork's player movement, direct particle insertion and placed-block mesh hooks.
  Expect differences for movement overrides, some particle filters and Xray's placed-block option.
- Custom skies use HUD preparation and the game's celestial geometry. Sunset restores the original
  sky pipelines before pack reloads and graphics settings rebuilds. Shader packs need separate testing.
- Changing Clear Water opacity rebuilds the resource packs. Let the loading screen finish after a
  change. The duration depends on the installed packs and hardware.
- The port excludes client identity overrides, resource-pack spoofing and Streamer Mode.
  It does not register a launcher hiding marker or remove its Mods row.
- Horizon-specific plugins and auto-reconnect preferences need a separate compatibility review.

### Android

[Starling Preview](https://github.com/starling-client/starling/blob/511d57422638d7464c77709079d055b39535a23a/README.md#mods)
uses a [native build service](https://github.com/starling-client/starling/blob/511d57422638d7464c77709079d055b39535a23a/crates/sunrise-client/src/game/starling/native_builds.rs).
Its hosted native route targets ARM64 and compiles the active mod set for the exact app build.
The desktop source package alone cannot supply the Android game library. No Android runtime was tested.

## Check a pin

1. Get the [matching SDK](https://github.com/sunrise-org/sunrise/releases/tag/sdk-94256510f74e6843754e0a93fd9e4da7e45b1056)
   and a clean Sunrise checkout at the commit in `pin.toml`. The unpacked SDK folder must contain
   `sdk.json` and `build-data/functions.json`.

   ```sh
   python client/tools/sunrise.py dist/checked.smod --sdk PATH_TO_SDK --checkout PATH_TO_SUNRISE
   cargo-sunrise-mod check dist/checked.smod --kind native-mod --json
   python -m unittest discover -s client/tools -p test_sunrise.py
   ```

2. Verify that the SDK and checkout use the same
   [narrow-reference patch](https://github.com/sunrise-org/sunrise/blob/94256510f74e6843754e0a93fd9e4da7e45b1056/tools/mixins/narrow-reference-rule.patch).
   The launcher builds its pinned mixins tool with that patch. For an independent plan, run its
   `horizon-mixins plan` on the SDK's generated `patch-workspace` and `patch-mods`, passing the same
   `--cfg` flags as the `apply` command in `native/build.log` and a fresh JSON output path.
   The SDK creates this workspace from the selected functions in the pinned source. Planning against
   the entire monorepo misses that transformation. Check the plan's revision, injection IDs, helper
   code and bindings by regenerating into a new location.

   ```sh
   python client/tools/sunrise.py dist/planned.smod --sdk PATH_TO_SDK --checkout PATH_TO_SUNRISE --plan PATH_TO_PLAN_JSON
   ```

3. Run the launcher build and test in a disposable single-player world and on a private server.
   With a control socket, set `SUNSET_VERIFY_SOCKET` to the socket path and `SUNSET_VERIFY_SESSION`
   to the folder containing `home/logs/latest.log`. Start with menus closed and the default command prefix.

   ```sh
   python client/tools/verify.py PATH_TO_SUNRISE_CTL "Sunrise compatibility"
   ```

   This standalone check reads the module list, changes Crosshair, restores its settings and verifies
   the session is still playing. It uses no operator commands. Repeat the ordinary Horizon build from
   `client/sunset` as a regression check.

### Scope of the pin

On Sunset `f0eba5e`, a crate rename alone resolved 113 of 132 injection entries on this nightly and
15 of 132 on [Sunrise main 074eb1d](https://github.com/sunrise-org/sunrise/tree/074eb1d37aa7eb844faea57a2f95d7675dae6e24).
The newer tree split gameplay into another crate. Only 3 of 13 Horizon engine patches applied cleanly
after renaming on the nightly and none on that main revision. The port applies **no** Horizon engine patches.
The generated package resolves 124 hooks across 112 functions, with 208 support modules.
Hooking the renderer's star draw and surface release directly passed planning but failed compilation
on this SDK because its generated `gfx` module omitted five imports. Both paths stay on the game side.

Keep [Sunset's licence](../../LICENSE) with the source. Check
[Sunrise's pinned PolyForm Shield terms](https://github.com/sunrise-org/sunrise/blob/94256510f74e6843754e0a93fd9e4da7e45b1056/LICENSE)
with the maintainers before considering a distribution that includes the game or its binaries.
