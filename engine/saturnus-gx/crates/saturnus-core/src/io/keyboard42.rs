//! HP 42S keyboard matrix (wiki: hardware/hp42s "Keyboard").
//!
//! Same scanning model as the 48 (see [`super::keyboard`]): the CPU drives
//! OUT lines and reads IN lines. The 42S uses 6 OUT lines (#01-#20) and 7
//! IN lines (#01-#40); EXIT is the ON key on IN bit 15. 36 matrix keys and
//! EXIT make the 37 keys. The top row (Σ+ to XEQ) doubles as the six menu
//! keys; it keeps its printed labels here, so the 42S has no `Key::A` to
//! `Key::F`.

use super::keyboard::{Key, KeyPos};

/// Position of `key` on the 42S keyboard, or `None` for a key it lacks.
pub(crate) fn position(key: Key) -> Option<KeyPos> {
    let (out, mask) = match key {
        // Row 1: Σ+ 1/x √x LOG LN XEQ (IN #40).
        Key::SigmaPlus => (5, 0x40),
        Key::Inv => (4, 0x40),
        Key::Sqrt => (3, 0x40),
        Key::Log => (2, 0x40),
        Key::Ln => (1, 0x40),
        Key::Xeq => (0, 0x40),
        // Row 2: STO RCL R↓ SIN COS TAN (IN #20).
        Key::Sto => (5, 0x20),
        Key::Rcl => (4, 0x20),
        Key::RollDown => (3, 0x20),
        Key::Sin => (2, 0x20),
        Key::Cos => (1, 0x20),
        Key::Tan => (0, 0x20),
        // Row 3: ENTER x≷y +/- E ← (IN #10).
        Key::Enter => (4, 0x10),
        Key::Swap => (3, 0x10),
        Key::Neg => (2, 0x10),
        Key::Eex => (1, 0x10),
        Key::Backspace => (0, 0x10),
        // Row 4: ▲ 7 8 9 ÷ (IN #08).
        Key::Up => (5, 0x08),
        Key::Seven => (3, 0x08),
        Key::Eight => (2, 0x08),
        Key::Nine => (1, 0x08),
        Key::Divide => (0, 0x08),
        // Row 5: ▼ 4 5 6 × (IN #04).
        Key::Down => (5, 0x04),
        Key::Four => (3, 0x04),
        Key::Five => (2, 0x04),
        Key::Six => (1, 0x04),
        Key::Multiply => (0, 0x04),
        // Row 6: shift 1 2 3 - (IN #02).
        Key::Shift => (5, 0x02),
        Key::One => (3, 0x02),
        Key::Two => (2, 0x02),
        Key::Three => (1, 0x02),
        Key::Minus => (0, 0x02),
        // Row 7: EXIT (ON) 0 . R/S + (IN #01).
        Key::Zero => (3, 0x01),
        Key::Point => (2, 0x01),
        Key::Rs => (1, 0x01),
        Key::Plus => (0, 0x01),
        // EXIT is the ON key's label on the 42S.
        Key::On | Key::Exit => return Some(KeyPos::On),
        _ => return None,
    };
    Some(KeyPos::Matrix { out, mask })
}

