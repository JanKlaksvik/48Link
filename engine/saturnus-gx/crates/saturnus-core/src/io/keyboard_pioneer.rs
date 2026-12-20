//! HP 27S and HP 17B/17BII keyboards (wiki: hardware/hp27s and
//! hardware/hp17bii "Keyboard", from the KML 2.0 OutIn tables).
//!
//! Both put their keys on the 42S's 6 OUT x 7 IN matrix (see
//! [`super::keyboard42`]): the top row is the six menu keys (`A`-`F`, as
//! the 48's softkeys), the third row's wide INPUT key takes OUT bit 4, and
//! the bottom-left key sits on the ON line (IN bit 15). The two layouts
//! differ only in the second row: STO RCL % DSP PRT EXIT on the 17B and
//! 17BII, STO RCL SIN COS TAN EXIT on the 27S.

use super::keyboard::{Key, KeyPos, Layout};

/// Position of `key` on the 27S (`Layout::Hp27`) or 17B/17BII
/// (`Layout::Hp17`) keyboard, or `None` for a key it lacks.
pub(crate) fn position(key: Key, layout: Layout) -> Option<KeyPos> {
    let (out, mask) = match (key, layout) {
        // Row 1: the six menu keys (IN #40).
        (Key::A, _) => (5, 0x40),
        (Key::B, _) => (4, 0x40),
        (Key::C, _) => (3, 0x40),
        (Key::D, _) => (2, 0x40),
        (Key::E, _) => (1, 0x40),
        (Key::F, _) => (0, 0x40),
        // Row 2 (IN #20): STO RCL, then % DSP PRT or SIN COS TAN, EXIT.
        (Key::Sto, _) => (5, 0x20),
        (Key::Rcl, _) => (4, 0x20),
        (Key::Percent, Layout::Hp17) | (Key::Sin, Layout::Hp27) => (3, 0x20),
        (Key::Dsp, Layout::Hp17) | (Key::Cos, Layout::Hp27) => (2, 0x20),
        (Key::Prt, Layout::Hp17) | (Key::Tan, Layout::Hp27) => (1, 0x20),
        (Key::Exit, _) => (0, 0x20),
        // Row 3: INPUT +/- ( ) ← (IN #10).
        (Key::Input, _) => (4, 0x10),
        (Key::Neg, _) => (3, 0x10),
        (Key::LParen, _) => (2, 0x10),
        (Key::RParen, _) => (1, 0x10),
        (Key::Backspace, _) => (0, 0x10),
        // Row 4: ▲ 7 8 9 ÷ (IN #08).
        (Key::Up, _) => (5, 0x08),
        (Key::Seven, _) => (3, 0x08),
        (Key::Eight, _) => (2, 0x08),
        (Key::Nine, _) => (1, 0x08),
        (Key::Divide, _) => (0, 0x08),
        // Row 5: ▼ 4 5 6 × (IN #04).
        (Key::Down, _) => (5, 0x04),
        (Key::Four, _) => (3, 0x04),
        (Key::Five, _) => (2, 0x04),
        (Key::Six, _) => (1, 0x04),
        (Key::Multiply, _) => (0, 0x04),
        // Row 6: shift 1 2 3 − (IN #02).
        (Key::Shift, _) => (5, 0x02),
        (Key::One, _) => (3, 0x02),
        (Key::Two, _) => (2, 0x02),
        (Key::Three, _) => (1, 0x02),
        (Key::Minus, _) => (0, 0x02),
        // Row 7: the ON line's key, 0 . = + (IN #01).
        (Key::Zero, _) => (3, 0x01),
        (Key::Point, _) => (2, 0x01),
        (Key::Equals, _) => (1, 0x01),
        (Key::Plus, _) => (0, 0x01),
        (Key::On, _) => return Some(KeyPos::On),
        _ => return None,
    };
    Some(KeyPos::Matrix { out, mask })
}

