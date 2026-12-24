// Game::hud_layers runs before submission, including when the HUD is hidden.
// The nightly keeps the low-level frame submission methods private.
fn sunset_atmosphere_sync(game: &mut crate::game::Game<'_>) {
    use crate::game::sunset_atmosphere_renderer as sky;
    use ::sunset_core::atmosphere;

    if !::sunset_core::lifecycle::RUNTIME.running() {
        return;
    }
    crate::game::sunset_atmosphere::sync(game);
    let config = atmosphere::snapshot();
    let visible = config.enabled && config.world_supported && game.settings.sunrise.sky
        && game.player.as_ref().is_some_and(|player| {
            let pos = player.position;
            !game.eye_in_water(pos.x, pos.y + f64::from(player.dimensions.eye_height), pos.z)
        });
    if let Some(renderer) = game.renderer.as_mut()
        && !renderer.device_lost()
    {
        sky::prepare(renderer, visible);
    }
}
