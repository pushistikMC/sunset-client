// Streamer Mode (Client): your name and other players' names are replaced wherever the game draws text (chat, the tab
// list, the scoreboard, titles, boss bars, tooltips, name tags over heads, signs, every screen, Horizon's own menus and
// Sunset's HUD), as whole words in any case, also split over colours. Yours shows as Your name; others as Player 1,
// Player 2... (Numbered, the same number for a name while it is on) or all as Others' name. Nothing sent to the server
// changes: only what is drawn.
//
// Which names: yours (your profile, signed-in account and your entry's nickname), Also hide, and the players among the
// server's player-list entries and the players in the world. A server's list also holds NPCs and fillers that draw its
// layout ("Ping: 23ms", "Shop"), whose names are words that must not vanish from every text, so each entry is judged
// (classify): a player for sure (an offline-mode id made from its name, an account id that came with its own skin, a
// Bedrock player's id), not a player (no Minecraft name, an NPC's version 2 id, or unconfirmed and off the list), or
// likely one (listed, unconfirmed): hidden too, as a name is never shown for want of proof. A nickname is taken from a
// display name only where it stands as a name. Names the chat marks as players (a hover showing a player, a Shift-click
// insertion, a /msg suggestion) are hidden as they arrive, also of players not on the list (another server's chat).
use crate::game::sunset_compat::SunsetGame as _;

use super::Game;
use super::sunset::{Category, Module};
use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

pub(super) const NAME: &str = "Streamer Mode";

pub(super) fn defaults() -> Vec<Module> {
    vec![
        Module::new(NAME, Category::Client, "Hides your name and other players' names on screen. NPCs and tab-list fillers keep theirs.")
            .bool("Hide your name", true)
            .text("Your name", "You")
            .bool("Hide others", true)
            .pick("Others as", &["Numbered", "Fixed"])
            .text("Others' name", "Player")
            .text("Also hide", ""),
    ]
}

// Who a player-list entry (or a player in the world) is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Kind {
    Player,
    Likely,
    NotPlayer,
}

#[derive(Default)]
struct State {
    // The number each other name was given while the module is on: every name seen stays hidden (a player who left is
    // still named in chat), with the same number.
    numbers: HashMap<String, usize>,
    // The last list handed to the text hooks, when it was made, and the players it was made from.
    shown: Option<HashMap<String, String>>,
    at: Option<Instant>,
    players: u128,
    // How others show (Others' name, Numbered) while they are hidden: a name from the chat is added at once with it.
    others: Option<(String, bool)>,
    // Your names (lower case): never taken for another player's.
    own: Vec<String>,
    // The last judgement of the entries, for the Debug Report.
    verdicts: Vec<Verdict>,
}

struct Verdict {
    kind: Kind,
    why: &'static str,
    count: usize,
    // Names of entries that aren't players (they show on screen anyway), a few.
    names: Vec<String>,
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

fn state<R>(f: impl FnOnce(&mut State) -> R) -> R {
    f(STATE.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(State::default))
}

// Whose skin each player-list entry came with (its signed textures property: the profile's id and name), by the
// entry's id, from the packets as they arrive (packet_tap). Kept after an entry is removed, as an NPC's entity outlives
// its entry, until the next connection; at most 4096.
struct Skin {
    id: u128,
    name: String,
}

static SKINS: Mutex<Option<HashMap<u128, Skin>>> = Mutex::new(None);
// Names the chat marked as players, until the next connection (their numbers stay while the module is on); at most 512.
static CHAT_PLAYERS: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn skins<R>(f: impl FnOnce(&mut HashMap<u128, Skin>) -> R) -> R {
    f(SKINS.lock().unwrap_or_else(|e| e.into_inner()).get_or_insert_with(HashMap::new))
}

fn chat_players<R>(f: impl FnOnce(&mut Vec<String>) -> R) -> R {
    f(&mut CHAT_PLAYERS.lock().unwrap_or_else(|e| e.into_inner()))
}

// A new connection: another server's entries.
pub(crate) fn joined() {
    skins(HashMap::clear);
    chat_players(Vec::clear);
}

// Each packet as it arrives (packet_tap, the network's thread).
pub(crate) fn packet(p: &horizon_protocol::packets::play::Clientbound) {
    use horizon_protocol::packets::play::Clientbound as C;
    match p {
        C::Login(_) => joined(),
        // Adding an entry (action bit 1) carries its profile's properties.
        C::PlayerInfoUpdate(u) if u.actions & 1 != 0 => skins(|known| {
            for e in &u.entries {
                let skin = e.properties.iter().find(|p| p.name == "textures").and_then(|p| skin_of(&p.value));
                match skin {
                    Some(skin) if known.len() < 4096 || known.contains_key(&e.uuid) => {
                        known.insert(e.uuid, skin);
                    }
                    Some(_) => {}
                    None => {
                        known.remove(&e.uuid);
                    }
                }
            }
        }),
        _ => {}
    }
}

// The textures property's value: base64 JSON naming the skin's profile ({"profileId": "<32 hex>", "profileName": ..}).
fn skin_of(value: &str) -> Option<Skin> {
    let json: serde_json::Value = serde_json::from_slice(&base64(value)?).ok()?;
    let id = json.get("profileId")?.as_str()?.replace('-', "");
    let name = json.get("profileName")?.as_str()?;
    (id.len() == 32).then_some(())?;
    Some(Skin { id: u128::from_str_radix(&id, 16).ok()?, name: name.to_owned() })
}

// Standard or URL-safe base64, padding and line breaks ignored.
fn base64(s: &str) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(s.len() * 3 / 4);
    let (mut acc, mut bits) = (0u32, 0u32);
    for c in s.bytes() {
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' | b'-' => 62,
            b'/' | b'_' => 63,
            b'=' | b'\n' | b'\r' | b' ' => continue,
            _ => return None,
        };
        acc = (acc << 6) | u32::from(v);
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((acc >> bits) as u8);
            acc &= (1 << bits) - 1;
        }
    }
    Some(out)
}

// Who an entry is, and why. `skin`: whose skin it came with; `listed`: shown on the tab list.
fn classify(uuid: u128, name: &str, skin: Option<&Skin>, listed: bool) -> (Kind, &'static str) {
    // Geyser marks a Bedrock player's name with a '.' (or '*'); any other character makes no Minecraft name.
    if !is_name(name.strip_prefix(['.', '*']).unwrap_or(name)) {
        return (Kind::NotPlayer, "no Minecraft name");
    }
    // Floodgate gives a Bedrock player the id 0 high, their Xbox id low.
    if uuid >> 64 == 0 && uuid != 0 {
        return (Kind::Player, "Bedrock player's id");
    }
    match (uuid >> 76) & 0xf {
        // Citizens and others give NPCs version 2 ids; no account has one.
        2 => return (Kind::NotPlayer, "NPC id (version 2)"),
        3 if uuid == horizon_protocol::crypto::offline_uuid(name) => return (Kind::Player, "offline-mode id of its name"),
        4 if skin.is_some_and(|s| s.id == uuid && s.name.eq_ignore_ascii_case(name)) => {
            return (Kind::Player, "account id with its own skin");
        }
        _ => {}
    }
    // Unconfirmed: on the list it may be a player (a skin changed by a plugin, a nick, a server without skins); off
    // it, an NPC or a filler (players are listed, vanished ones are removed).
    if listed { (Kind::Likely, "listed, unconfirmed") } else { (Kind::NotPlayer, "unlisted, unconfirmed") }
}

// A name Minecraft allows: 1 to 16 letters, digits or _.
fn is_name(s: &str) -> bool {
    (1..=16).contains(&s.len()) && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
}

// The name as text shows it: a Bedrock player's prefix (Geyser's ".Steve") dropped, as it is no part of the word.
fn bare(s: &str) -> &str {
    s.trim_start_matches(|c: char| !(c.is_ascii_alphanumeric() || c == '_'))
}

fn words(s: &str) -> impl Iterator<Item = &str> {
    s.split(|c: char| !(c.is_ascii_alphanumeric() || c == '_')).filter(|w| !w.is_empty())
}

// A nickname in a display name: the name it shows instead of the profile name. Tags in brackets ([VIP], (AFK)) are no
// part of it; text with ':', '.' or '/' is a label or an address ("Ping: 23ms", "play.example.net"), one with a number
// outside brackets a stat line, and words under 3 characters are no names. `loose`: the last of up to three words ("Owner Steve"), for a confirmed
// player; otherwise only a word standing alone.
fn nickname(display: &str, name: &str, loose: bool) -> Option<String> {
    // A display name that shows the profile name is no nickname ("[VIP] Notch", "Notch [AFK]").
    if display.contains([':', '.', '/']) || words(display).any(|w| w.eq_ignore_ascii_case(name)) {
        return None;
    }
    let mut outside = String::with_capacity(display.len());
    let mut depth = 0usize;
    for c in display.chars() {
        match c {
            '[' | '(' | '{' | '<' => depth += 1,
            ']' | ')' | '}' | '>' => depth = depth.saturating_sub(1),
            _ if depth == 0 => outside.push(c),
            _ => {}
        }
    }
    let found: Vec<&str> = words(&outside).collect();
    // A number outside brackets makes it a stat line ("Top 10 kills"), not a name.
    if found.iter().any(|w| w.bytes().all(|b| b.is_ascii_digit())) {
        return None;
    }
    let last = *found.last()?;
    let fits = if loose { found.len() <= 3 } else { found.len() == 1 };
    (fits && last.len() >= 3 && is_name(last) && last.chars().any(|c| c.is_ascii_alphabetic())).then(|| last.to_owned())
}

// A replacement shown in place of a name: one line, at most 32 characters.
fn shown_as(s: &str, fallback: &str) -> String {
    let s: String = s.trim().chars().filter(|c| !c.is_control()).take(32).collect();
    if s.is_empty() { fallback.to_owned() } else { s }
}

// Every frame, also on the title screen: the names to hide, made again at once when a player joins, leaves or comes
// into the world (before the frame draws their name), and four times a second for settings, nicknames and skins.
pub(super) fn frame(game: &Game<'_>) {
    let module = super::sunset::with(|s| s.module(NAME).filter(|m| m.on).cloned()).filter(|_| game.native_on(super::sunset::ID));
    let Some(m) = module else {
        if state(|s| s.shown.take().is_some()) {
            crate::game::sunset_streamer::set(None);
        }
        state(|s| {
            s.numbers.clear();
            s.others = None;
            s.own.clear();
            s.verdicts.clear();
        });
        return;
    };
    let players = super::remote::sunset_remote::players_changed_key(game);
    let due = state(|s| {
        s.shown.is_none() || s.players != players || s.at.is_none_or(|t| t.elapsed() >= Duration::from_millis(250))
    });
    if !due {
        return;
    }
    let (profile, roster) = super::remote::sunset_remote::roster(game);
    let mut own: Vec<String> = profile.into_iter().chain(horizon_client::auth::current().map(|a| a.name.clone())).collect();
    let mut others: Vec<String> = Vec::new();
    let mut verdicts: Vec<Verdict> = Vec::new();
    skins(|known| {
        for e in &roster {
            if e.own {
                own.push(e.name.clone());
                own.extend(e.display.as_deref().and_then(|d| nickname(d, &e.name, true)));
                continue;
            }
            let (kind, why) = classify(e.uuid, &e.name, known.get(&e.uuid), e.listed);
            note(&mut verdicts, kind, why, &e.name);
            if kind != Kind::NotPlayer {
                others.push(e.name.clone());
                others.extend(e.display.as_deref().and_then(|d| nickname(d, &e.name, kind == Kind::Player)));
            }
        }
    });
    others.extend(chat_players(|names| names.clone()));
    let own_keys: Vec<String> = own.iter().map(|n| bare(n).to_ascii_lowercase()).collect();
    others.extend(m.t("Also hide").split(',').map(|s| s.trim().to_owned()));
    let names = build(&m, own.into_iter(), others.into_iter());
    state(|s| {
        s.at = Some(Instant::now());
        s.players = players;
        s.others = m.b("Hide others").then(|| (shown_as(m.t("Others' name"), "Player"), m.p("Others as") == "Numbered"));
        s.verdicts = verdicts;
        s.own = own_keys;
        if s.shown.as_ref() != Some(&names) {
            crate::game::sunset_streamer::set(Some(names.clone()));
            s.shown = Some(names);
        }
    });
}

fn note(verdicts: &mut Vec<Verdict>, kind: Kind, why: &'static str, name: &str) {
    let i = verdicts.iter().position(|v| v.why == why).unwrap_or_else(|| {
        verdicts.push(Verdict { kind, why, count: 0, names: Vec::new() });
        verdicts.len() - 1
    });
    let v = &mut verdicts[i];
    v.count += 1;
    if kind == Kind::NotPlayer && v.names.len() < 12 {
        v.names.push(name.chars().filter(|c| !c.is_control()).take(24).collect());
    }
}

// The number a hidden name shows with (Numbered), given once while the module is on.
fn number(s: &mut State, name: &str) -> usize {
    let next = s.numbers.len() + 1;
    *s.numbers.entry(name.to_ascii_lowercase()).or_insert(next)
}

// Each name to hide (lower case) and what shows in its place. Your names win over a player with the same one.
fn build(m: &Module, own: impl Iterator<Item = String>, others: impl Iterator<Item = String>) -> HashMap<String, String> {
    let mut out = HashMap::new();
    if m.b("Hide others") {
        let fixed = shown_as(m.t("Others' name"), "Player");
        let numbered = m.p("Others as") == "Numbered";
        state(|s| {
            for name in others {
                let name = bare(&name);
                if is_name(name) {
                    number(s, name);
                }
            }
            for (key, n) in &s.numbers {
                out.insert(key.clone(), if numbered { format!("{fixed} {n}") } else { fixed.clone() });
            }
        });
    }
    if m.b("Hide your name") {
        let yours = shown_as(m.t("Your name"), "You");
        for name in own {
            let name = bare(&name);
            if is_name(name) {
                out.insert(name.to_ascii_lowercase(), yours.clone());
            }
        }
    }
    out
}

// A chat line as it comes in, before its names are replaced (streamer_names::chat_line): the names it marks as players
// (a hover showing a player, a Shift-click insertion or a /msg suggestion naming a word of the line) are hidden at once,
// so this line is covered too, and stay hidden.
pub(crate) fn chat_line(text: &horizon_client::text::Text) {
    let Some((fixed, numbered)) = state(|s| s.others.clone()) else {
        return;
    };
    let found = chat_names(text);
    if found.is_empty() {
        return;
    }
    let (known, own) = state(|s| (s.shown.clone().unwrap_or_default(), s.own.clone()));
    for name in found {
        let key = name.to_ascii_lowercase();
        if known.contains_key(&key) || own.contains(&key) {
            continue;
        }
        chat_players(|names| {
            if names.len() < 512 && !names.iter().any(|n| n.eq_ignore_ascii_case(&name)) {
                names.push(name.clone());
            }
        });
        let shown = if numbered { format!("{fixed} {}", state(|s| number(s, &name))) } else { fixed.clone() };
        crate::game::sunset_streamer::add(key, shown);
    }
}

// The player names a chat line marks (see chat_line).
fn chat_names(text: &horizon_client::text::Text) -> Vec<String> {
    use horizon_client::text::ClickEvent;
    let mut out: Vec<String> = Vec::new();
    let mut plain: Option<String> = None;
    let push = |name: &str, out: &mut Vec<String>| {
        let name = bare(name.trim());
        if is_name(name) && !out.iter().any(|n| n.eq_ignore_ascii_case(name)) {
            out.push(name.to_owned());
        }
    };
    for span in &text.spans {
        let style = &span.style;
        // HoverEvent.ShowEntity: {id, uuid, name?}; a player's is the player.
        if let Some(entity) = style.hover_entity.as_deref()
            && entity.get("id").or_else(|| entity.get("type")).and_then(serde_json::Value::as_str).is_some_and(|t| t.trim_start_matches("minecraft:") == "player")
        {
            let mut name = String::new();
            match entity.get("name") {
                Some(n) => json_plain(n, &mut name),
                None => name.push_str(&span.text),
            }
            push(&name, &mut out);
        }
        // An insertion or a whisper suggestion is a player's only when the line shows that word.
        let shows = |word: &str, plain: &mut Option<String>| {
            let plain = plain.get_or_insert_with(|| text.plain().to_ascii_lowercase());
            let word = word.to_ascii_lowercase();
            !word.is_empty() && words(plain).any(|w| w == word || w.ends_with(&word) && w.len() == word.len() + 1)
        };
        if let Some(insertion) = style.insertion.as_deref()
            && is_name(insertion.trim())
            && shows(insertion.trim(), &mut plain)
        {
            push(insertion, &mut out);
        }
        if let Some(ClickEvent::SuggestCommand(command)) = &style.click {
            let mut parts = command.trim_start_matches('/').split_whitespace();
            if parts.next().is_some_and(|c| matches!(c.to_ascii_lowercase().as_str(), "msg" | "tell" | "w" | "whisper" | "m" | "pm" | "message" | "dm"))
                && let Some(target) = parts.next()
                && shows(target, &mut plain)
            {
                push(target, &mut out);
            }
        }
    }
    out
}

// A text component's plain text (a string, {"text", "extra"}, or a list of them).
fn json_plain(v: &serde_json::Value, out: &mut String) {
    match v {
        serde_json::Value::String(s) => out.push_str(s),
        serde_json::Value::Array(parts) => parts.iter().for_each(|p| json_plain(p, out)),
        serde_json::Value::Object(map) => {
            if let Some(t) = map.get("text") {
                json_plain(t, out);
            }
            if let Some(extra) = map.get("extra") {
                json_plain(extra, out);
            }
        }
        _ => {}
    }
}

// The Debug Report's section: how the entries were judged. Names show only for those that aren't players (they show
// on screen anyway); the players' are hidden here too.
pub(super) fn report(out: &mut String) {
    use std::fmt::Write as _;
    let learned = chat_players(|names| names.len());
    state(|s| {
        let _ = writeln!(out, "\n## Streamer Mode");
        let Some(shown) = s.shown.as_ref() else {
            let _ = writeln!(out, "- Off");
            return;
        };
        let _ = writeln!(out, "- Hiding {} names ({} numbered others, {learned} marked by the chat)", shown.len(), s.numbers.len());
        for v in &s.verdicts {
            let kind = match v.kind {
                Kind::Player => "player",
                Kind::Likely => "likely a player (hidden)",
                Kind::NotPlayer => "not a player (shown)",
            };
            let names = if v.names.is_empty() { String::new() } else { format!(": {}", v.names.join(", ")) };
            let _ = writeln!(out, "- {kind}, {}: {}{names}", v.why, v.count);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn module() -> Module {
        defaults().remove(0)
    }

    #[test]
    fn yours_and_others_are_replaced_and_numbers_stay() {
        let m = module();
        let names = build(&m, ["vstxx".to_owned()].into_iter(), ["Notch".into(), "jeb_".into(), "bad name".into()].into_iter());
        assert_eq!(names.get("vstxx").map(String::as_str), Some("You"));
        let notch = names.get("notch").cloned().expect("listed");
        assert!(notch.starts_with("Player "));
        assert!(!names.contains_key("bad name"), "not a Minecraft name");
        let again = build(&m, std::iter::empty(), ["Notch".into(), ".Steve".into()].into_iter());
        assert_eq!(again.get("notch"), Some(&notch), "the same number while on");
        assert!(again.contains_key("jeb_"), "a player who left stays hidden");
        assert!(again.contains_key("steve"), "a Bedrock player's prefix is dropped");
    }

    #[test]
    fn replacements_are_one_short_line() {
        assert_eq!(shown_as("  ", "You"), "You");
        assert_eq!(shown_as("a\nb", "You"), "ab");
        assert_eq!(shown_as(&"x".repeat(40), "You").len(), 32);
        assert!(is_name("jeb_") && !is_name("a b") && !is_name(&"a".repeat(17)));
    }

    #[test]
    fn entries_are_judged_by_their_ids_skins_and_listing() {
        let offline = horizon_protocol::crypto::offline_uuid("Steve");
        assert_eq!(classify(offline, "Steve", None, false).0, Kind::Player, "an offline-mode player, even unlisted");
        let v4 = 0x069a79f4_44e9_4726_a5be_fca90e38aaf5u128;
        let own = Skin { id: v4, name: "Notch".into() };
        let other = Skin { id: 0x1234, name: "Someone".into() };
        assert_eq!(classify(v4, "Notch", Some(&own), true).0, Kind::Player);
        assert_eq!(classify(v4, "Notch", Some(&other), true).0, Kind::Likely, "another's skin on the list: still hidden");
        assert_eq!(classify(v4, "Shop", Some(&other), false).0, Kind::NotPlayer, "an NPC off the list");
        let v2 = (v4 & !(0xfu128 << 76)) | (2u128 << 76);
        assert_eq!(classify(v2, "Bedwars", None, true).0, Kind::NotPlayer, "Citizens' version 2 id");
        assert_eq!(classify(0x0009_0000_1234_5678, "Steve", None, false).0, Kind::Player, "Floodgate");
        assert_eq!(classify(v4, "|slot_01", None, true).0, Kind::NotPlayer, "a filler's name");
        assert_eq!(classify(offline ^ 1, "Steve", None, true).0, Kind::Likely);
    }

    #[test]
    fn nicknames_stand_as_names() {
        assert_eq!(nickname("[VIP] CoolNick", "Steve", false).as_deref(), Some("CoolNick"));
        assert_eq!(nickname("CoolNick [AFK]", "Steve", false).as_deref(), Some("CoolNick"));
        assert_eq!(nickname("Owner CoolNick", "Steve", true).as_deref(), Some("CoolNick"));
        assert_eq!(nickname("Owner CoolNick", "Steve", false), None, "unconfirmed: a word alone only");
        for filler in ["Ping: 23ms", "Online: 54", "Server: lobby", "play.example.net", "54", "ab", "Top 10 kills"] {
            assert_eq!(nickname(filler, "Steve", true), None, "{filler}");
        }
        assert_eq!(nickname("[Owner] Steve", "Steve", true), None, "shows the profile name");
    }

    #[test]
    fn skins_are_read_from_the_textures_property() {
        // {"profileId":"069a79f444e94726a5befca90e38aaf5","profileName":"Notch"}
        let value = "eyJwcm9maWxlSWQiOiIwNjlhNzlmNDQ0ZTk0NzI2YTViZWZjYTkwZTM4YWFmNSIsInByb2ZpbGVOYW1lIjoiTm90Y2gifQ==";
        let skin = skin_of(value).expect("a skin");
        assert_eq!((skin.id, skin.name.as_str()), (0x069a79f4_44e9_4726_a5be_fca90e38aaf5, "Notch"));
        assert!(skin_of("not base64!").is_none());
    }
}
