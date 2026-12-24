// Things Sunset needs from the connection's private state.
use crate::game::Game;

// The game's own sequence counter (the server wants block-action sequence
// numbers that never go down), for Sunset's placing and breaking.
pub(crate) fn next(game: &mut Game<'_>) -> i32 {
    game.next_sequence()
}

pub(crate) fn release_charged_trident(game: &mut Game<'_>, charge: u32) {
    let Some((slot, ticks)) = game.using else { return };
    let Some(stack) = game.stack_in(slot) else { return };
    if game.right && stack.item.as_ref() == "minecraft:trident"
        && stack.enchantments().iter().any(|(id, level)| id.as_ref() == "minecraft:riptide" && *level > 0)
        && game.ticks_held(stack, ticks) >= charge
    {
        game.release_remote_use();
    }
}

// A plugin menu owns the result of this ordinary left click. Predicting a pickup
// would put a listing/control on the local cursor while its next menu is in flight.
pub(crate) fn server_menu_click(game: &mut Game<'_>, window: i32, slot: usize) -> bool {
    use horizon_protocol::packets::play::{self, Serverbound as S};
    let (open, menu) = game.remote_menu();
    if window == 0 || open != window || game.carried.is_some() { return false; }
    let Some(index) = crate::game::Game::menu_slot_index(&menu, slot) else { return false };
    let Some(remote) = game.remote.as_ref() else { return false };
    let state = remote.state_id;
    game.send(S::ContainerClick(play::ContainerClick {
        container: window, state, slot: index as i16, button: 0, input: 0,
        changed: Vec::new(), carried: None,
    }));
    true
}

// A right click for the tick's keybind pass (Minecraft's keyUse.consumeClick): it waits for no use delay, and the
// game places with its own sequence number and prediction, before the tick's movement. Scaffold's Godbridge.
pub(crate) fn press_use(game: &mut Game<'_>) {
    super::sunset_combat_remote::click(game, false);
}

// Where the game's own right click on `hit` with the stack in hotbar `slot` would put a block, as the game predicts it
// (the block item's placement context: the clicked block itself when it can be replaced, else the one past the face,
// and nothing when the block would not go in), or None. Dry: the world is not changed. Scaffold's Normal checks each
// click with it before pressing.
pub(crate) fn places_into(game: &mut Game<'_>, hit: &crate::game::Hit, slot: usize) -> Option<[i32; 3]> {
    let stack = game.stack_in(slot)?.clone();
    game.remote_can_place(hit, &stack).map(|(pos, _)| [pos.x, pos.y, pos.z])
}

// Telly clicks immediately before the movement pass. The native use owns sequencing, inventory consumption,
// interaction callbacks, prediction and the swing packet. Only the optional local arm animation is restored.
pub(crate) fn use_block(game: &mut Game<'_>, hit: crate::game::Hit, look: (f32, f32), swing: bool) {
    let previous_hit = game.forced_hit.replace(hit);
    let animation = game.swing;
    let view = (game.yaw, game.pitch);
    (game.yaw, game.pitch) = look;
    game.remote_use(mod_api::InteractionAttempt::Press);
    (game.yaw, game.pitch) = view;
    game.forced_hit = previous_hit;
    if !swing {
        game.swing = animation;
    }
}

// A missing predicted block is only a rejection once the native prediction handler has settled it.
pub(crate) fn prediction_pending(game: &Game<'_>, cell: [i32; 3]) -> bool {
    game.remote
        .as_ref()
        .is_some_and(|r| r.predictions.contains_key(&cell))
}

// The held slot as the server knows it: true when `slot` is news to it (the caller sends the SetCarriedItem). The
// game sends one before anything the selected slot acts with whenever the selection differs from what it last told
// (`remote_send_carried`, MultiPlayerGameMode.ensureHasSentCarriedItem), so this keeps it from sending the same slot a
// second time (Grim BadPacketsA, Intave "sent slot twice"). False without a connection.
pub(crate) fn tell_carried(game: &mut Game<'_>, slot: usize) -> bool {
    game.remote.as_mut().is_some_and(|r| r.carried.replace(Some(slot)) != Some(slot))
}

// The wait the game puts between one block's breaking and the next (5 ticks).
pub(crate) fn clear_destroy_delay(game: &mut Game<'_>, wait: u32) {
    if let Some(r) = game.remote.as_mut() {
        r.destroy_delay = r.destroy_delay.min(wait);
    }
}

// The block being broken by hand and how far it is (0 to 1), for Fast Break and for whatever waits for a dig to be
// over. Only while the dig is going on (`is_destroying`): the game keeps the block of its last dig in `destroying`
// after the dig has ended or was let go (vanilla's destroyBlockPos, so a held attack on a block put back there goes
// on without a second START), and read alone that looked like a dig for the rest of the session.
pub(crate) fn breaking(game: &Game<'_>) -> Option<([i32; 3], f32)> {
    let r = game.remote.as_ref().filter(|r| r.is_destroying)?;
    r.destroying.map(|(pos, _, done)| (pos, done))
}

pub(crate) fn set_breaking(game: &mut Game<'_>, done: f32) {
    if let Some((_, _, d)) = game.remote.as_mut().filter(|r| r.is_destroying).and_then(|r| r.destroying.as_mut()) {
        *d = done;
    }
}

// No Break Reset: the item in hand is no longer the one the break began with (the game would start it again).
pub(crate) fn breaking_item_changed(game: &Game<'_>) -> bool {
    game.remote.as_ref().is_some_and(|r| r.is_destroying && r.destroying.is_some() && r.destroying_item != game.main_hand_key())
}

// ...so the break goes on with the new one.
pub(crate) fn keep_breaking(game: &mut Game<'_>) {
    let held = game.main_hand_key();
    if let Some(r) = game.remote.as_mut() {
        r.destroying_item = held;
    }
}

// Anti Vanish: the names in the tab list (the listed players, not you).
// Anti Vanish: everyone else the server's player info names, with their game mode and whether the tab list shows them.
pub(crate) fn tab_presence(game: &Game<'_>) -> Vec<(String, i32, bool)> {
    game.remote.as_ref().map_or_else(Vec::new, |r| {
        r.tab_players.values().filter(|p| p.uuid != r.profile).map(|p| (p.name.clone(), p.game_mode, r.listed.contains(&p.uuid))).collect()
    })
}

// Sunset Presence: your own UUID, and the other players the tab list shows (at most `max`).
pub(crate) fn tab_uuids(game: &Game<'_>, max: usize) -> Option<(u128, Vec<u128>)> {
    let r = game.remote.as_ref()?;
    Some((r.profile, r.tab_players.values().map(|p| p.uuid).filter(|u| *u != r.profile && r.listed.contains(u)).take(max).collect()))
}

pub(crate) fn tab_names(game: &Game<'_>) -> Vec<String> {
    game.remote.as_ref().map_or_else(Vec::new, |r| {
        r.tab_players.values().filter(|p| p.uuid != r.profile && r.listed.contains(&p.uuid)).map(|p| p.name.clone()).collect()
    })
}

// A server's displayed rank or an explicit local name list can mark staff.
pub(crate) fn staff_names(game: &Game<'_>, names: &str, ranks: &str) -> Vec<String> {
    game.remote.as_ref().map_or_else(Vec::new, |r| {
        r.tab_players.values().filter(|p| p.uuid != r.profile && r.listed.contains(&p.uuid))
            .filter(|p| {
                if crate::game::sunset_util::listed(names, &p.name) { return true; }
                let shown = p.display_name.as_ref().map(horizon_client::scoreboard::comp_text)
                    .map(|text| text.plain().to_lowercase()).unwrap_or_default();
                shown.split(|c: char| !c.is_ascii_alphanumeric()).filter(|w| !w.is_empty())
                    .any(|w| ranks.split(',').any(|rank| !rank.trim().is_empty() && w.eq_ignore_ascii_case(rank.trim())))
            }).map(|p| p.name.clone()).collect()
    })
}

// Streamer Mode: one entry of the server's player list, or a player in the world (entity) with no entry.
pub(crate) struct RosterEntry {
    pub uuid: u128,
    pub name: String,
    // The tab list's display name as plain text, when it has one (a nickname may be in it).
    pub display: Option<String>,
    // Shown on the tab list (a player-list entry the server lists).
    pub listed: bool,
    // Yours (your profile's entry).
    pub own: bool,
}

// Streamer Mode: your profile name and the player list's entries, then the players in the world that have no entry.
pub(crate) fn roster(game: &Game<'_>) -> (Option<String>, Vec<RosterEntry>) {
    let Some(r) = game.remote.as_ref() else {
        return (None, Vec::new());
    };
    let mut out: Vec<RosterEntry> = r.tab_players.values().map(|t| RosterEntry {
        uuid: t.uuid,
        name: t.name.clone(),
        display: t.display_name.as_ref().map(horizon_client::scoreboard::comp_text).map(|text| text.plain()),
        listed: r.listed.contains(&t.uuid),
        own: t.uuid == r.profile,
    }).collect();
    for (id, name) in &r.level_player_names {
        let uuid = r.level_players.get(id).copied().unwrap_or(0);
        if uuid != 0 && r.tab_players.contains_key(&uuid) {
            continue;
        }
        out.push(RosterEntry { uuid, name: name.clone(), display: None, listed: false, own: uuid != 0 && uuid == r.profile });
    }
    (Some(r.profile_name.clone()), out)
}

// Streamer Mode: what changes when a player joins, leaves or appears in the world (cheap enough for every frame).
pub(crate) fn players_changed_key(game: &Game<'_>) -> u128 {
    game.remote.as_ref().map_or(0, |r| {
        let listed = r.tab_players.keys().fold(0u128, |a, k| a ^ k.rotate_left(17));
        let level = r.level_player_names.keys().fold(0u128, |a, &k| a.wrapping_add(k as u128 * 0x9e37_79b9));
        listed ^ level ^ ((r.tab_players.len() as u128) << 96) ^ ((r.level_player_names.len() as u128) << 64)
    })
}

// @@sunset-meshcache
// These fields belong to game::remote, so access stays in that module.
type MeshLease = std::sync::Arc<std::sync::Mutex<Option<std::sync::Arc<horizon_protocol::connection::Counters>>>>;
pub(crate) fn mesh_ctx(game: &crate::game::Game<'_>) -> Option<(MeshLease, u128, String, u64)> {
    let r = game.remote.as_ref()?;
    if r.reconfiguring.is_some() || crate::game::sunset_packets::scan_configuring(&r.session) { return None; }
    let epoch = crate::game::sunset_packets::Link::of(&r.session).epoch;
    Some((r.session.counters.clone(), r.profile, r.level.clone(), epoch))
}
pub(crate) fn mesh_labels(game: &crate::game::Game<'_>) -> Vec<(u128, String, bool)> {
    game.remote.as_ref().map_or_else(Vec::new, |r| r.players.iter()
        .map(|(&u, n)| (u, n.clone(), r.tab_players.contains_key(&u))).collect())
}

pub(crate) fn mesh_kind(game:&crate::game::Game<'_>)->Option<i32>{
    game.remote.as_ref()?.builtin.get("minecraft:entity_type")?.id("minecraft:player")
}
pub(crate) fn mesh_batch(game:&crate::game::Game<'_>)->Vec<(i32,Option<u128>,[f64;3],[f64;3])>{
    game.remote.as_ref().map_or_else(Vec::new,|r|r.entities.iter().take(4097).map(|(&id,e)|
        (id,if e.kind=="minecraft:player"{r.level_players.get(&id).copied()}else{None},e.position,e.codec_base)).collect())
}
pub(crate) fn mesh_self(game:&crate::game::Game<'_>)->Option<i32>{Some(game.remote.as_ref()?.entity_id)}

