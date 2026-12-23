// SPDX-License-Identifier: Apache-2.0

//! OpenWorld for Linux and Windows.
//!
//! `openworld-desktop [FILE]` opens the window, with FILE on the Review page.
//! `--self-check` builds the window, waits for startup, and quits (CI).
//! `--screenshot DIR` drives every screen and saves PNGs (built with `--features shots`).

#[cfg(feature = "shots")]
mod shots;
mod ui;

use std::path::PathBuf;

/// Declare the display scaling GTK 4.24 picks by itself, so the Store's checker sees it in the
/// program. Not per monitor: GTK 4.24 leaves its text unscaled there. With GTK 4.25 or later, change
/// this to `PER_MONITOR_AWARE_V2` (-4), its default; this call overrides it.
#[cfg(windows)]
fn declare_dpi_awareness() {
    #[link(name = "user32")]
    extern "system" {
        fn SetProcessDpiAwarenessContext(context: isize) -> i32;
    }
    const DPI_AWARENESS_CONTEXT_SYSTEM_AWARE: isize = -2;
    // It fails only when Windows has the setting already, which GTK then follows.
    // SAFETY: takes a constant, and runs before any window exists.
    unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE) };
}

fn main() -> gtk::glib::ExitCode {
    #[cfg(windows)]
    declare_dpi_awareness();
    let mut mode = ui::Mode::Normal;
    let mut files = Vec::new();
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--self-check" => mode = ui::Mode::SelfCheck,
            "--screenshot" => match args.next() {
                Some(dir) => mode = ui::Mode::Shots(PathBuf::from(dir)),
                None => {
                    eprintln!("--screenshot needs a folder");
                    return gtk::glib::ExitCode::from(2);
                }
            },
            _ => files.push(arg),
        }
    }
    if let ui::Mode::Shots(_) = &mode {
        // Screenshots use a fresh data folder, never the person's own.
        let data = std::env::temp_dir().join(format!("openworld-shots-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&data);
        std::env::set_var("XDG_DATA_HOME", &data);
    }
    ui::run(mode, files)
}
