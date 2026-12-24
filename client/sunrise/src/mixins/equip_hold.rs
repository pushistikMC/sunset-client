// tick_hand contains macros on this build. Let it run once with the original
// game state and apply the optional visual adjustment after it returns.
fn sunset_equip_hold(game: &mut crate::game::Game<'_>) -> std::ops::ControlFlow<()> {
    use crate::game::sunset_hand_view::EQUIP_TICK;
    use std::ops::ControlFlow;
    use std::sync::atomic::Ordering::Relaxed;
    use ::sunset_core::hand_view::{LEGACY, NO_EQUIP_DROP};

    if !::sunset_core::lifecycle::RUNTIME.running()
        || !(NO_EQUIP_DROP.load(Relaxed) || LEGACY.load(Relaxed))
        || EQUIP_TICK.replace(true)
    {
        return ControlFlow::Continue(());
    }
    struct Reset;
    impl Drop for Reset {
        fn drop(&mut self) {
            EQUIP_TICK.set(false);
        }
    }
    let _reset = Reset;
    game.tick_hand();
    if NO_EQUIP_DROP.load(Relaxed) {
        let h = &mut game.heights;
        (h.main, h.old_main, h.off, h.old_off) = (1.0, 1.0, 1.0, 1.0);
        game.visible_hands[0] = (game.selected, game.inventory[game.selected].clone());
        game.visible_hands[1] = (crate::game::sunset_util::OFFHAND, game.offhand.clone());
        game.hands_replaced = [false; 2];
    }
    ControlFlow::Break(())
}
