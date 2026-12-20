//! Scripted boot and Kermit server start-up, shared by the CLI's
//! `--autostart` and the Kermit test host (`saturnus-kermit`).

use anyhow::{Result, bail};
use saturnus_core::Model;
use saturnus_core::io::Key;

use crate::script::{Action, DEFAULT_HOLD_MS, Line};

/// Longest wait for the boot prompt, in emulated milliseconds.
pub const BOOT_CAP_MS: u64 = 60_000;

/// The keys that take a cold-booted `model` from its first screen to the
/// stack: NO at "Try To Recover Memory?" (softkey F) on the 48SX and 48GX;
/// NO, then OK at "Memory Clear" on the 49G; OK at the "Memory Clear" box
/// of the 38G, 39G and 40G (menu key 6; wiki: hardware/hp38g,
/// hardware/hp39g-40g); nothing on the 42S, whose cold start shows
/// "Memory Clear" above a ready stack (wiki: hardware/hp42s), and nothing
/// on the 27S, 17BII and 17B, whose cold start also leaves the calculator
/// ready for input (wiki: hardware/hp27s, hardware/hp17bii); nothing on
/// the 28S, whose cold start shows "Memory Lost" above a ready stack
/// (wiki: hardware/hp28s); nothing on the 19BII, whose cold start asks
/// for a language as the international 17BII's does (wiki:
/// hardware/hp19bii).
pub fn boot_keys(model: Model) -> &'static [Key] {
    match model {
        Model::Hp48sx | Model::Hp48gx | Model::Hp38g | Model::Hp39g | Model::Hp40g => &[Key::F],
        Model::Hp49g => &[Key::F, Key::F],
        Model::Hp42s
        | Model::Hp27s
        | Model::Hp17bii
        | Model::Hp17b
        | Model::Hp28s
        | Model::Hp19bii => &[],
    }
}

/// Wait for the boot prompt (at most [`BOOT_CAP_MS`]), then press
/// [`boot_keys`].
pub fn boot_script(model: Model) -> Vec<Line> {
    numbered(boot_actions(model))
}

fn press(key: Key) -> Action {
    Action::Press {
        key,
        hold_ms: DEFAULT_HOLD_MS,
    }
}

fn boot_actions(model: Model) -> Vec<Action> {
    let mut actions = vec![Action::WaitIdle {
        cap_ms: BOOT_CAP_MS,
    }];
    actions.extend(boot_keys(model).iter().map(|&k| press(k)));
    actions
}

fn numbered(actions: Vec<Action>) -> Vec<Line> {
    actions
        .into_iter()
        .enumerate()
        .map(|(i, action)| Line {
            number: i + 1,
            action,
        })
        .collect()
}

/// The ROM's `SERVER` command typed after boot, as the saturnng
/// container's entrypoint does: with no `--load`, first answer "Try To
/// Recover Memory?" with NO (softkey F); the 49G then shows "Memory Clear"
/// with an OK softkey, also F, while the 48SX and 48GX go straight to the
/// stack. Then ALPHA ALPHA S E R V E R ENTER.
///
/// The 42S, the other Pioneers and the 28S are refused (no serial port). The 38G, 39G and 40G are refused: a cold boot shows a "Memory Clear"
/// box rather than the recover prompt, and they have no RPL command line
/// and no `SERVER` command; their PC link is driven from the calculator
/// (wiki: hardware/hp38g, hardware/hp39g-40g). The 48 models share the key
/// matrix and the alpha letters' positions (wiki: hardware/keyboard "HP48
/// matrix"); the GX's right-shift right-arrow SERVER key is not used, to
/// match the container. The 49G's letters sit on other keys: S = SIN,
/// E = softkey E, R = square root, V = EEX (typed on Saturnus with ALPHA
/// locked: the keys from APPS to the divide key give G to Z).
pub fn autostart_script(model: Model, fresh_boot: bool) -> Result<Vec<Line>> {
    if model.is_lewis() {
        bail!(
            "the {} has no serial port and no Kermit server; --autostart is not supported",
            model.name().to_uppercase()
        );
    }
    if matches!(model, Model::Hp38g | Model::Hp39g | Model::Hp40g) {
        bail!(
            "the {} has no Kermit server command; --autostart is not supported",
            model.name().to_uppercase()
        );
    }
    let mut actions = Vec::new();
    if fresh_boot {
        actions.extend(boot_actions(model));
    }
    actions.push(press(Key::Alpha));
    actions.push(press(Key::Alpha));
    for c in "SERVER".chars() {
        let key = match (model, c) {
            (Model::Hp49g, 'S') => Key::Sin,
            (Model::Hp49g, 'E') => Key::E,
            (Model::Hp49g, 'R') => Key::Sqrt,
            (Model::Hp49g, _) => Key::Eex,
            // 48SX and 48GX: S = SIN, E = softkey E, R = right arrow,
            // V = square root.
            (_, 'S') => Key::Sin,
            (_, 'E') => Key::E,
            (_, 'R') => Key::Right,
            _ => Key::Sqrt,
        };
        actions.push(press(key));
    }
    // ENTER starts the server; it then never idles in SHUTDN for long, so
    // only hold the key and give the ROM time to draw its banner.
    actions.push(Action::Down(Key::Enter));
    actions.push(Action::Wait {
        ms: DEFAULT_HOLD_MS,
    });
    actions.push(Action::Up(Key::Enter));
    actions.push(Action::Wait { ms: 1_000 });
    Ok(numbered(actions))
}

