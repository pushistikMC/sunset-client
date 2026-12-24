// The built-in retry handler consumes retry_due. Hold it only while the
// player is looking at the countdown that Sunset scheduled.
fn sunset_relog(game: &mut crate::game::Game<'_>) -> std::ops::ControlFlow<Result<()>> {
    if crate::game::sunset_runtime_commands::wait_for_relog(game) {
        return std::ops::ControlFlow::Break(Ok(()));
    }
    std::ops::ControlFlow::Continue(())
}
