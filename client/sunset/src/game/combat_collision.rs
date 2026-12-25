// The game's collider ray (a module of game/spear.rs, where it is private): where a line from `from` to `to` first
// meets a block, for the melee modules and Kill Aura.
pub(crate) fn clip(
    game: &crate::game::Game<'_>,
    from: horizon_core::geometry::Vec3,
    to: horizon_core::geometry::Vec3,
) -> Option<horizon_core::geometry::Vec3> {
    let mut scene = horizon_client::collisions::SceneCollisions {
        world: &game.world,
        binding: game.collision,
        subject: None,
    };
    horizon_core::geometry::traverse_blocks(from, to, 512, |p: horizon_core::position::BlockPos| {
        let state = game.world.block(p.x, p.y, p.z);
        if game.res.facts().is_air(state) {
            return None;
        }
        let shape = game
            .collision
            .collision_shape(&mut scene, state, [p.x, p.y, p.z])
            .ok()?;
        shape.clip(from, to, p).map(|hit| hit.location)
    })
    .ok()
    .flatten()
}
