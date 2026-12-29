// Mouse movement turns the free camera instead of the player.
fn sunset_turn(game: &mut crate::game::Game<'_>, xo: f64, yo: f64) -> std::ops::ControlFlow<()> {
    if !::sunset_core::lifecycle::RUNTIME.running() { return std::ops::ControlFlow::Continue(()); }
    if crate::game::sunset::gui_open() {
        return std::ops::ControlFlow::Break(());
    }

    if crate::game::sunset_render::turn(game, xo, yo) {
        return std::ops::ControlFlow::Break(());
    }
    std::ops::ControlFlow::Continue(())
}
