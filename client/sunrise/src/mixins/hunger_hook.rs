// Let the native health HUD providers answer first.
fn sunset_hunger_bars(
    _value: (),
    game: &mut crate::game::Game<'_>,
    draws: &mut Option<Vec<sunrise_client::hud_layout::GuiDraw>>,
    inputs: &sunrise_client::hud_layout::HealthInputs,
    wi: i32,
    hi: i32,
) {
    if ::sunset_core::lifecycle::RUNTIME.running()
        && draws.is_none()
        && let std::ops::ControlFlow::Break(rows) =
            crate::game::sunset_hunger::layout(&mut game.health_hud, inputs, wi, hi)
    {
        *draws = Some(rows);
    }
}
