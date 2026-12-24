// Restore the old pipelines before a pack or settings change swaps renderers.
fn sunset_atmosphere_release(game: &mut crate::game::Game<'_>) {
    if let Some(renderer) = game.renderer.as_mut() {
        crate::game::sunset_atmosphere_renderer::release(renderer);
    }
}
