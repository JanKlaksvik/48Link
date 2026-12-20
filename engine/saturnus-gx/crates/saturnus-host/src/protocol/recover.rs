//! The cold boot's question, answered for the user. A 48SX, 48GX or 49G
//! booted with an empty memory asks "Try To Recover Memory?" with YES
//! and NO on the first and sixth menu keys; with nothing to recover,
//! NO is the only sensible answer, and until it is given the calculator
//! takes no typing and has no memory to read. A host that keeps the
//! user's calculator ([`super::Engine::set_answer_recover`]) answers NO
//! itself once the question is on the screen and the ROM waits for a
//! key; the 49G then shows "Memory Clear" in a box with OK, which is
//! dismissed the same way. Any key the user presses first, or a
//! question that does not come in time, ends it.
//!
//! The screen is recognised by its layout, not its text (measured on
//! the three ROMs, J, R and 2.10): the question's menu row has a label
//! under the first and the sixth menu keys and none under the four
//! between, the rows between the top lines and the menu are blank, and
//! the top lines hold the question. The 49G's box after NO has an OK
//! label under the sixth menu key and the five others solid.

use saturnus_core::Model;

/// Rows of the menu labels at the bottom of a 64-row display: a blank
/// row, then 7 rows of label.
const MENU_ROWS: usize = 8;
/// A solid (empty) label: all of its 7 by 21 pixels lit.
const SOLID: usize = 7 * 21;
/// Pitch and width of a menu label, in pixels (wiki: hardware/display
/// "Menu labels").
const LABEL_PITCH: usize = 22;
const LABEL_WIDTH: usize = 21;
/// Emulated ms after the boot in which the question may come.
pub const PROMPT_WAIT_MS: f64 = 30_000.0;
/// Emulated ms after NO in which the 49G's "Memory Clear" box may come.
pub const DISMISS_WAIT_MS: f64 = 5_000.0;

/// What is answered next.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Step {
    /// "Try To Recover Memory?": NO.
    Prompt,
    /// The 49G's "Memory Clear": OK.
    Dismiss,
}

/// An answer pending, until emulated time `until_ms`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Recover {
    pub step: Step,
    pub until_ms: f64,
}

/// Whether `model` asks the question on a cold boot.
pub fn asks(model: Model) -> bool {
    matches!(model, Model::Hp48sx | Model::Hp48gx | Model::Hp49g)
}

/// Lit pixels of menu label `i` (0 to 5) in the menu row of `rows`.
fn label(rows: &[Vec<bool>], i: usize) -> usize {
    let top = rows.len() - MENU_ROWS;
    rows[top..]
        .iter()
        .map(|r| {
            r[i * LABEL_PITCH..(i * LABEL_PITCH + LABEL_WIDTH).min(r.len())]
                .iter()
                .filter(|&&p| p)
                .count()
        })
        .sum()
}

fn lit(rows: &[Vec<bool>], from: usize, to: usize) -> usize {
    rows[from..to]
        .iter()
        .map(|r| r.iter().filter(|&&p| p).count())
        .sum()
}

/// Whether the screen `rows` (64 of them) is the question.
pub fn is_prompt(rows: &[Vec<bool>]) -> bool {
    if rows.len() != 64 {
        return false;
    }
    let labels: Vec<usize> = (0..6).map(|i| label(rows, i)).collect();
    labels[0] > SOLID / 4
        && labels[5] > SOLID / 4
        && labels[1..5].iter().all(|&n| n == 0)
        && lit(rows, 16, 64 - MENU_ROWS) == 0
        && lit(rows, 0, 16) > 0
}

/// Whether the screen `rows` is the 49G's "Memory Clear" box: five
/// solid menu labels and OK under the sixth.
pub fn is_memory_clear(rows: &[Vec<bool>]) -> bool {
    if rows.len() != 64 {
        return false;
    }
    let labels: Vec<usize> = (0..6).map(|i| label(rows, i)).collect();
    labels[..5].iter().all(|&n| n >= SOLID) && labels[5] > SOLID / 4 && labels[5] < SOLID
}

