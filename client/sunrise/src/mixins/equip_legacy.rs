// Legacy only changes the hand tick. Leave the other PvP preferences alone.
fn sunset_equip_legacy(value: bool) -> bool {
    value || (crate::game::sunset_hand_view::EQUIP_TICK.get()
        && ::sunset_core::hand_view::LEGACY.load(std::sync::atomic::Ordering::Relaxed))
}
