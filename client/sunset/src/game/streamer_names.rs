// Streamer Mode's names, read wherever text is drawn or measured: each name (lower case) and what shows in its place.
// A name is matched as a whole word of name characters (letters, digits and _, all a Minecraft name can hold), any
// case, across the styled pieces a text is made of; the replacement takes the style of the name's first character.
use horizon_client::text::{Span, Style, Text};
use std::cell::Cell;
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, RwLock};

static ON: AtomicBool = AtomicBool::new(false);
// The lengths of the names, a bit each (bit n: a name n characters long).
static LENGTHS: AtomicU32 = AtomicU32::new(0);
static NAMES: RwLock<Option<Arc<HashMap<String, String>>>> = RwLock::new(None);
const LONGEST: usize = 16;

thread_local! {
    // A replaced text being drawn or measured: it is not looked at again.
    static INSIDE: Cell<bool> = const { Cell::new(false) };
}

// The names to hide (None: Streamer Mode off).
pub fn set(names: Option<HashMap<String, String>>) {
    let lengths = names.as_ref().map_or(0, |n| n.keys().filter(|k| k.len() <= LONGEST).fold(0u32, |m, k| m | 1 << k.len()));
    LENGTHS.store(lengths, Ordering::Release);
    ON.store(names.as_ref().is_some_and(|n| !n.is_empty()), Ordering::Release);
    let mut slot = NAMES.write().unwrap_or_else(|e| e.into_inner());
    let changed = slot.as_deref() != names.as_ref();
    *slot = names.map(Arc::new);
    drop(slot);
    // Text the game keeps as it was shown (signs) is made again with the new names.
    if changed {
        horizon_client::text::display_changed();
    }
}

// One more name to hide (lower case), at once (a player the chat just named), while Streamer Mode is on.
pub fn add(name: String, shown: String) {
    if !ON.load(Ordering::Acquire) || name.len() > LONGEST {
        return;
    }
    let mut slot = NAMES.write().unwrap_or_else(|e| e.into_inner());
    let Some(current) = slot.as_ref() else {
        return;
    };
    if current.contains_key(&name) {
        return;
    }
    let mut names = HashMap::clone(current);
    LENGTHS.fetch_or(1 << name.len(), Ordering::AcqRel);
    names.insert(name, shown);
    *slot = Some(Arc::new(names));
    drop(slot);
    horizon_client::text::display_changed();
}

fn names() -> Option<Arc<HashMap<String, String>>> {
    if !ON.load(Ordering::Acquire) || INSIDE.with(Cell::get) {
        return None;
    }
    NAMES.read().unwrap_or_else(|e| e.into_inner()).clone()
}

// Draws or measures a replaced text without looking at it again.
pub fn guarded<R>(f: impl FnOnce() -> R) -> R {
    INSIDE.with(|inside| inside.set(true));
    let out = f();
    INSIDE.with(|inside| inside.set(false));
    out
}

fn name_char(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}

// The replacement for the word chars[from..to], if it is a name.
fn lookup<'a>(names: &'a HashMap<String, String>, chars: &[char], from: usize, to: usize) -> Option<&'a str> {
    if to - from > LONGEST {
        return None;
    }
    let mut buf = [0u8; LONGEST];
    for (i, c) in chars[from..to].iter().enumerate() {
        buf[i] = c.to_ascii_lowercase() as u8;
    }
    names.get(std::str::from_utf8(&buf[..to - from]).ok()?).map(String::as_str)
}

// Each name in `chars`: where it starts and ends, and its replacement. A legacy section-sign code (the sign and the
// character after it) is formatting, not part of a word.
fn find<'a>(names: &'a HashMap<String, String>, chars: &[char]) -> Vec<(usize, usize, &'a str)> {
    let mut found = Vec::new();
    let mut i = 0;
    while i < chars.len() {
        if chars[i] == '\u{a7}' {
            i += 2;
            continue;
        }
        if !name_char(chars[i]) {
            i += 1;
            continue;
        }
        let start = i;
        while i < chars.len() && name_char(chars[i]) {
            i += 1;
        }
        if let Some(to) = lookup(names, chars, start, i) {
            found.push((start, i, to));
        }
    }
    found
}

// Whether `chars` (a text's characters in order) hold a word that is a name, without allocating: most text drawn
// or measured each frame holds none and goes no further. A section-sign code does not break a word here (the text is
// resolved before it is replaced), so this may say yes where the full look finds nothing, never no where it would.
fn holds_name(names: &HashMap<String, String>, lengths: u32, chars: impl Iterator<Item = char>) -> bool {
    let mut buf = [0u8; LONGEST];
    let (mut len, mut long, mut code) = (0usize, false, false);
    let word = |buf: &[u8; LONGEST], len: usize, long: bool| {
        !long && len > 0 && lengths & (1 << len) != 0 && std::str::from_utf8(&buf[..len]).is_ok_and(|w| names.contains_key(w))
    };
    for c in chars {
        if code {
            code = false;
        } else if c == '\u{a7}' {
            code = true;
        } else if name_char(c) {
            if len < LONGEST {
                buf[len] = c.to_ascii_lowercase() as u8;
                len += 1;
            } else {
                long = true;
            }
        } else {
            if word(&buf, len, long) {
                return true;
            }
            (len, long) = (0, false);
        }
    }
    word(&buf, len, long)
}

// A text may hold a name (Streamer Mode on, not inside a replaced text already).
fn may_hold(chars: impl Iterator<Item = char>) -> bool {
    if !ON.load(Ordering::Acquire) || INSIDE.with(Cell::get) {
        return false;
    }
    let guard = NAMES.read().unwrap_or_else(|e| e.into_inner());
    guard.as_ref().is_some_and(|names| holds_name(names, LENGTHS.load(Ordering::Acquire), chars))
}

// Plain text with the names replaced, or None when it holds none.
pub fn protect_str(s: &str) -> Option<String> {
    if !may_hold(s.chars()) {
        return None;
    }
    let names = names()?;
    let chars: Vec<char> = s.chars().collect();
    let found = find(&names, &chars);
    if found.is_empty() {
        return None;
    }
    let mut out = String::with_capacity(s.len());
    let mut at = 0;
    for (from, to, with) in found {
        out.extend(&chars[at..from]);
        out.push_str(with);
        at = to;
    }
    out.extend(&chars[at..]);
    Some(out)
}

// A styled text with the names replaced (its § codes resolved first), or None when it holds none.
pub fn protect(text: &Text) -> Option<Text> {
    if !may_hold(text.spans.iter().flat_map(|span| span.text.chars())) {
        return None;
    }
    let names = names()?;
    let text = text.resolved();
    let styled: Vec<(char, &Style)> = text.chars().collect();
    let chars: Vec<char> = styled.iter().map(|&(c, _)| c).collect();
    let found = find(&names, &chars);
    if found.is_empty() {
        return None;
    }
    let mut spans: Vec<Span> = Vec::new();
    let mut push = |s: &str, style: &Style| match spans.last_mut() {
        Some(last) if last.style == *style => last.text.push_str(s),
        _ => spans.push(Span::new(s, style.clone())),
    };
    let mut at = 0;
    let mut one = [0u8; 4];
    for (from, to, with) in found {
        for &(c, style) in &styled[at..from] {
            push(c.encode_utf8(&mut one), style);
        }
        push(with, styled[from].1);
        at = to;
    }
    for &(c, style) in &styled[at..] {
        push(c.encode_utf8(&mut one), style);
    }
    Some(Text::from_spans(spans))
}

// A layout's texts with the names replaced; a centred one (titles, the action bar, boss bars) stays centred on its
// new width.
pub fn protect_draws(
    mut draws: Vec<horizon_client::hud_layout::GuiDraw>,
    font: &horizon_client::font::Font,
    centred: bool,
) -> Vec<horizon_client::hud_layout::GuiDraw> {
    for d in &mut draws {
        if let horizon_client::hud_layout::GuiDraw::Text { text, x, .. } = d
            && let Some(shown) = protect(text)
        {
            if centred {
                let (old, new) = (horizon_client::hud_layout::width(font, text), horizon_client::hud_layout::width(font, &shown));
                *x += (old - new) / 2;
            }
            *text = shown;
        }
    }
    draws
}

// A text component in its JSON form (a tab-list name) with the names replaced; true when one was.
pub fn protect_json(value: &mut serde_json::Value) -> bool {
    match value {
        serde_json::Value::String(s) => match protect_str(s) {
            Some(shown) => {
                *s = shown;
                true
            }
            None => false,
        },
        serde_json::Value::Array(parts) => parts.iter_mut().fold(false, |any, p| protect_json(p) | any),
        serde_json::Value::Object(map) => {
            let mut any = false;
            for (key, part) in map.iter_mut() {
                any |= match key.as_str() {
                    "text" => protect_json(part),
                    "extra" | "with" => protect_json(part),
                    _ => false,
                };
            }
            any
        }
        _ => false,
    }
}

// The bridge from the chat's hook (sunset_core::bridge): a line coming into the chat.
pub fn register() {
    ::sunset_core::bridge::STREAMER_TEXT.set(chat_line);
    // Everything else the game shows (its own menus, signs, tooltips): the text filter of Sunset's Horizon fork.
    let _ = horizon_client::text::filter_display((shown_text, shown_str));
}

fn shown_text(text: &Text) -> Option<Text> {
    if !ON.load(Ordering::Acquire) {
        return None;
    }
    protect(text)
}

fn shown_str(s: &str) -> Option<String> {
    if !ON.load(Ordering::Acquire) {
        return None;
    }
    protect_str(s)
}

fn chat_line(text: ::sunset_core::bridge::Ptr) {
    // SAFETY: Chat::add's hook passes its `&mut Text`, valid and not otherwise borrowed for this call.
    #[allow(unsafe_code)]
    let text = unsafe { &mut *(text as *mut Text) };
    // The players the line names in its styles (a hover, an insertion, a /msg suggestion) are hidden first.
    if ON.load(Ordering::Acquire) {
        crate::game::sunset_streamer_mode::chat_line(text);
    }
    if let Some(shown) = protect(text) {
        *text = shown;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn map(pairs: &[(&str, &str)]) -> HashMap<String, String> {
        pairs.iter().map(|(a, b)| (a.to_string(), b.to_string())).collect()
    }

    #[test]
    fn the_quick_look_finds_every_name_the_full_one_does() {
        let names = map(&[("vstxx", "You"), ("notch", "Player 1")]);
        let holds = |s: &str| holds_name(&names, 1 << 5, s.chars());
        for s in ["<vstxx> hi", "NOTCH", "kill by Notch.", "x notch y", "\u{a7}cvstxx\u{a7}r", "\u{a7}aNotch"] {
            assert!(!find(&names, &s.chars().filter(|&c| c != '\u{a7}').collect::<Vec<_>>()).is_empty() || s.contains('\u{a7}'));
            assert!(holds(s), "{s}");
        }
        assert!(holds("No\u{a7}ltch"), "a code inside a word does not split it");
        for s in ["notches", "vstx", "hello there", "", "a_very_long_word_with_notch_inside"] {
            assert!(!holds(s), "{s}");
        }
    }

    #[test]
    fn names_are_whole_words_in_any_case() {
        let names = map(&[("vstxx", "You"), ("notch", "Player 1")]);
        let chars = |s: &str| s.chars().collect::<Vec<_>>();
        let f = |s: &str| find(&names, &chars(s)).into_iter().map(|(a, b, w)| (a, b, w.to_owned())).collect::<Vec<_>>();
        assert_eq!(f("<VSTXX> hi Notch!"), vec![(1, 6, "You".into()), (11, 16, "Player 1".into())]);
        assert!(f("vstxx2 notched xvstxx").is_empty(), "a longer word is another name");
        assert_eq!(f("[VIP] vstxx's"), vec![(6, 11, "You".into())]);
        assert!(f("aaaaaaaaaaaaaaaaaaaaaaa").is_empty());
        assert_eq!(f("\u{a7}cvstxx\u{a7}r"), vec![(2, 7, "You".into())]);
    }

    #[test]
    fn styled_names_keep_the_first_characters_style_and_split_spans_are_caught() {
        set(Some(map(&[("vstxx", "You")])));
        let red = Style::color(0xFF0000);
        let mut t = Text::default();
        t.spans.push(Span { text: "<vs".into(), style: Style::default() });
        t.spans.push(Span { text: "txx".into(), style: red.clone() });
        t.spans.push(Span { text: "> hi".into(), style: Style::default() });
        let out = protect(&t).expect("a name split over two spans");
        assert_eq!(out.plain(), "<You> hi");
        assert_eq!(protect_str("\u{a7}avstxx joined").as_deref(), Some("\u{a7}aYou joined"), "a colour code is not part of the name");
        assert_eq!(protect_str("VSTXX joined").as_deref(), Some("You joined"));
        assert_eq!(protect_str("nobody here"), None);
        assert_eq!(guarded(|| protect_str("vstxx")), None, "a replaced text is not looked at again");
        set(None);
        assert_eq!(protect_str("vstxx"), None);
    }
}
