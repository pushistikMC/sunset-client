// Use the experience bar while the mount is idle. The charging bar wins during a jump.
fn sunset_mount_xp(value: bool, game: &crate::game::Game<'_>) -> bool {
    value && !(::sunset_core::lifecycle::RUNTIME.running()
        && !game.creative
        && !game.spectator()
        && crate::game::sunset_hunger::bars().mount_xp)
}
