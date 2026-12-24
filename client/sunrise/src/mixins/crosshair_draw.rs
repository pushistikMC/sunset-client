fn sunset_draw_crosshair() -> std::ops::ControlFlow<()> {
    if ::sunset_core::lifecycle::RUNTIME.running() && crate::game::sunset_crosshair_flags::queue() {
        return std::ops::ControlFlow::Break(());
    }
    std::ops::ControlFlow::Continue(())
}
