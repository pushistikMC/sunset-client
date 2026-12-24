// Sunrise has an explicit custom crosshair path that keeps the attack indicator.
fn sunset_choose_crosshair(value: bool) -> bool {
    value || (::sunset_core::lifecycle::RUNTIME.running()
        && crate::game::sunset_crosshair_flags::active())
}
