//! The window's startup log, and the message box for failures before the window is up.
//!
//! The launcher is a windows-subsystem app on Windows, so its stderr and panic messages go nowhere when it is opened
//! from Explorer. When the window opens, `begin` truncates `launcher.log` in the data folder. The log then takes the
//! window's failures, panics (message, location and backtrace) and what the UI libraries report through `log`
//! (gpui-fast-windows names the GPU it picked and the adapters that failed). If the window can't open, or the launcher
//! panics before it is up, a message box shows the error and where the log is. The subcommands don't use this: they
//! print to the terminal, and running one must not truncate the log of an open window.

use crate::core::{self, Paths};
use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};

static LOG: OnceLock<PathBuf> = OnceLock::new();
/// The file that says a start without DirectComposition worked here (see `fallback`).
static NO_DC: OnceLock<PathBuf> = OnceLock::new();
/// The window couldn't open with DirectComposition: start again without it once the app has quit.
static RELAUNCH: AtomicBool = AtomicBool::new(false);
/// What gpui-fast-windows reads, once, when its platform starts: "1" makes the renderer draw into a plain swap chain
/// for the window instead of a DirectComposition one. A failed window can only be retried from a new process.
const DC_ENV: &str = "GPUI_DISABLE_DIRECT_COMPOSITION";
/// Set on the relaunch: the log keeps the first attempt's lines, and a window that opens saves the fallback.
const RETRY_ENV: &str = "SUNSET_LAUNCHER_DC_RETRY";
/// One writer at a time: a panic on another thread can race the UI thread's lines.
static WRITE: Mutex<()> = Mutex::new(());
/// Set once the window is open: after that a failure has the window to show it in, and the log takes only warnings.
static WINDOW_UP: AtomicBool = AtomicBool::new(false);
/// The window's failure, shown once the app has quit: a modal box inside gpui's callbacks would pump its messages
/// while the app is borrowed.
static FATAL: Mutex<Option<String>> = Mutex::new(None);

/// Truncates the log, writes its first line, and installs the panic hook and the `log` logger.
pub fn begin(paths: &Paths) {
    let path = paths.root.join("launcher.log");
    let _ = std::fs::create_dir_all(&paths.root);
    let started = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let retry = std::env::var_os(RETRY_ENV).is_some();
    // The relaunch appends: the first attempt's error stays in the log.
    let file = if retry { OpenOptions::new().create(true).append(true).open(&path) } else { File::create(&path) };
    if let Ok(mut f) = file {
        let _ = writeln!(f, "sunset-launcher {} ({}), started at unix time {started}", core::VERSION, core::PLATFORM);
    }
    let no_dc = paths.root.join("no-direct-composition");
    if cfg!(windows) && std::env::var_os(DC_ENV).is_none() && no_dc.is_file() {
        // SAFETY: called from `ui::run` before the platform (and so any thread of the launcher's) starts; nothing
        // reads the environment concurrently.
        unsafe { std::env::set_var(DC_ENV, "1") };
    }
    let _ = NO_DC.set(no_dc);
    let _ = LOG.set(path);
    if let Some(v) = std::env::var_os(DC_ENV) {
        let why = if retry { "a retry" } else if NO_DC.get().is_some_and(|f| f.is_file()) { "saved by an earlier start" } else { "set outside" };
        let _ = (|| writeln!(OpenOptions::new().append(true).open(LOG.get()?).ok()?, "{DC_ENV}={} ({why})", v.to_string_lossy()).ok())();
    }
    let default = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        let msg = info
            .payload()
            .downcast_ref::<&str>()
            .map(|s| s.to_string())
            .or_else(|| info.payload().downcast_ref::<String>().cloned())
            .unwrap_or_else(|| "(no message)".into());
        let at = info.location().map(|l| format!("{}:{}:{}", l.file(), l.line(), l.column())).unwrap_or_else(|| "?".into());
        let thread = std::thread::current();
        let thread = thread.name().unwrap_or("unnamed");
        let trace = std::backtrace::Backtrace::force_capture();
        write(&format!("panic on thread {thread} at {at}: {msg}\nbacktrace:\n{trace}"));
        if !WINDOW_UP.load(Ordering::SeqCst) {
            message_box(&format!("The launcher stopped before its window opened:\n\n{msg}\n\n(at {at})"));
        }
        default(info);
    }));
    if log::set_logger(&Logger).is_ok() {
        log::set_max_level(log::LevelFilter::Info);
    }
}

/// The window opened: later failures are shown in it, and the UI libraries' info lines no longer go to the log.
pub fn window_up() {
    WINDOW_UP.store(true, Ordering::SeqCst);
    if std::env::var_os(RETRY_ENV).is_some()
        && let Some(f) = NO_DC.get()
    {
        let _ = std::fs::write(f, "The window opened without DirectComposition here; delete this file to try it again.\n");
        write(&format!("the window opened without DirectComposition: later starts skip it (until {} is deleted)", f.display()));
    }
    log::set_max_level(log::LevelFilter::Warn);
}

/// A line in the log (and on stderr, for a launcher started from a terminal with its streams redirected).
pub fn write(line: &str) {
    eprintln!("sunset-launcher: {line}");
    let Some(path) = LOG.get() else { return };
    let _guard = WRITE.lock().unwrap_or_else(|e| e.into_inner());
    if let Ok(mut f) = OpenOptions::new().append(true).open(path) {
        let _ = writeln!(f, "{line}");
    }
}

/// The window can't open: `summary` goes in the log and (see `show_fatal`) the message box, `detail` in the log only.
pub fn fatal(summary: &str, detail: &str) {
    write(summary);
    write(&format!("details: {detail}"));
    *FATAL.lock().unwrap_or_else(|e| e.into_inner()) = Some(summary.to_owned());
}

/// The window can't open. On Windows, when DirectComposition was in use, it is retried without it (see `show_fatal`);
/// otherwise this is `fatal`.
pub fn window_failed(summary: &str, detail: &str) {
    if cfg!(windows) && std::env::var_os(DC_ENV).is_none() {
        write(summary);
        write(&format!("details: {detail}"));
        write(&format!("retrying with {DC_ENV}=1"));
        RELAUNCH.store(true, Ordering::SeqCst);
        return;
    }
    // A saved fallback that fails too may be stale (a new driver): the next start tries DirectComposition again.
    if std::env::var_os(RETRY_ENV).is_none()
        && let Some(f) = NO_DC.get()
    {
        let _ = std::fs::remove_file(f);
    }
    fatal(summary, detail);
}

/// After the app has quit: the relaunch `window_failed` asked for, or the message box for the failure `fatal`
/// recorded, if there was one, then exit code 1.
pub fn show_fatal() {
    if RELAUNCH.load(Ordering::SeqCst) {
        let started = std::env::current_exe().and_then(|exe| {
            std::process::Command::new(exe).args(std::env::args_os().skip(1)).env(DC_ENV, "1").env(RETRY_ENV, "1").spawn()
        });
        match started {
            Ok(_) => std::process::exit(0),
            Err(e) => fatal("can't open a window, and can't start again without DirectComposition", &format!("{e:#}")),
        }
    }
    let summary = FATAL.lock().unwrap_or_else(|e| e.into_inner()).take();
    if let Some(summary) = summary {
        message_box(&summary);
        std::process::exit(1);
    }
}

struct Logger;

impl log::Log for Logger {
    fn enabled(&self, metadata: &log::Metadata) -> bool {
        metadata.level() <= log::max_level()
    }
    fn log(&self, record: &log::Record) {
        if self.enabled(record.metadata()) {
            write(&format!("[{} {}] {}", record.level(), record.target(), record.args()));
        }
    }
    fn flush(&self) {}
}

/// Shows `text` and the log's path in an error box (Windows; elsewhere the log and stderr are enough). It blocks
/// until the box is closed. It opens no console.
#[cfg(windows)]
fn message_box(text: &str) {
    #[link(name = "user32")]
    unsafe extern "system" {
        fn MessageBoxW(owner: *mut std::ffi::c_void, text: *const u16, caption: *const u16, kind: u32) -> i32;
    }
    const MB_ICONERROR: u32 = 0x10;
    const MB_SETFOREGROUND: u32 = 0x1_0000;
    const MB_TOPMOST: u32 = 0x4_0000;
    // A long error chain stays readable: the log has all of it.
    let mut text: String = text.chars().take(1500).collect();
    if let Some(path) = LOG.get() {
        text.push_str(&format!("\n\nThe details are in {}", path.display()));
    }
    let wide = |s: &str| s.encode_utf16().filter(|&c| c != 0).chain(Some(0)).collect::<Vec<u16>>();
    let (text, caption) = (wide(&text), wide("Sunset launcher"));
    // SAFETY: both strings are NUL-terminated UTF-16 that outlive the call; no owner window.
    unsafe {
        MessageBoxW(std::ptr::null_mut(), text.as_ptr(), caption.as_ptr(), MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST);
    }
}

#[cfg(not(windows))]
fn message_box(_text: &str) {}
