//! Key labels of the "aplet" calculators: the 38G on the 48 matrix and the
//! 39G/40G on the 49G matrix.
//!
//! Each table puts a key at the matrix position of the 48 (or 49G) key in
//! the same place on the case. That is an inference: the KML OutIn tables
//! give codes only by 48/49G key position and say they apply to these
//! models; the reset chords (ON plus the third menu key, ON plus the first
//! and last menu keys) fit it (wiki: hardware/hp38g "Keyboard",
//! hardware/hp39g-40g "Keyboard"). The 38G arithmetic `6 * 7 ENTER` and
//! the 39G entries in the e2e tests confirm the digit, operator and ENTER
//! rows by booting the ROMs.
//!
//! A label shared with another model keeps its [`Key`] variant (SIN is
//! `Key::Sin` everywhere) even where it sits at another matrix position.

use super::keyboard::Key;

/// The 48 key at the place of the 38G key `key`, or `None` when the 38G
/// has no such key (wiki: hardware/hp38g "Keyboard"; its VAR and NXT
/// positions are empty).
pub(crate) fn as_48_key(key: Key) -> Option<Key> {
    Some(match key {
        // Row 1: menu keys.
        Key::A | Key::B | Key::C | Key::D | Key::E | Key::F => key,
        // Row 2.
        Key::Plot => Key::Mth,
        Key::Symb => Key::Prg,
        Key::Num => Key::Cst,
        Key::Up => Key::Up,
        // Row 3.
        Key::Lib => Key::Quote,
        Key::Var => Key::Sto,
        Key::Math => Key::Eval,
        Key::Left | Key::Down | Key::Right => key,
        // Row 4.
        Key::Home => Key::Sin,
        Key::Sin => Key::Cos,
        Key::Cos => Key::Tan,
        Key::Tan => Key::Sqrt,
        Key::Xt => Key::Power,
        Key::Sqrt => Key::Inv,
        // Row 5.
        Key::Enter => Key::Enter,
        Key::LParen => Key::Neg,
        Key::RParen => Key::Eex,
        Key::Neg => Key::Del,
        Key::Power => Key::Backspace,
        // Rows 6-9.
        Key::Alpha => Key::Alpha,
        Key::Shift => Key::LeftShift,
        Key::Del => Key::RightShift,
        Key::Comma => Key::Space,
        Key::Seven
        | Key::Eight
        | Key::Nine
        | Key::Divide
        | Key::Four
        | Key::Five
        | Key::Six
        | Key::Multiply
        | Key::One
        | Key::Two
        | Key::Three
        | Key::Minus
        | Key::Zero
        | Key::Point
        | Key::Plus
        | Key::On => key,
        _ => return None,
    })
}

/// The 49G key at the place of the 39G/40G key `key`, or `None` when the
/// 39G has no such key (wiki: hardware/hp39g-40g "Keyboard"; every 49G
/// position is used).
pub(crate) fn as_49_key(key: Key) -> Option<Key> {
    Some(match key {
        // Row 1: menu keys.
        Key::A | Key::B | Key::C | Key::D | Key::E | Key::F => key,
        // Row 2.
        Key::Symb => Key::Apps,
        Key::Plot => Key::Mode,
        Key::Num => Key::Tool,
        Key::Up => Key::Up,
        // Row 3.
        Key::Home => Key::Var,
        Key::Aplet => Key::Sto,
        Key::Views => Key::Nxt,
        Key::Left | Key::Down | Key::Right => key,
        // Row 4.
        Key::Vars => Key::Hist,
        Key::Math => Key::Cat,
        Key::Ddx => Key::Eqw,
        Key::Xt => Key::Symb,
        Key::Del => Key::Backspace,
        // Row 5.
        Key::Sin => Key::Power,
        Key::Cos => Key::Sqrt,
        Key::Tan => Key::Sin,
        Key::Ln => Key::Cos,
        Key::Log => Key::Tan,
        // Row 6.
        Key::Square => Key::Eex,
        Key::Power => Key::Neg,
        Key::LParen => Key::X,
        Key::RParen => Key::Inv,
        Key::Divide => Key::Divide,
        // Rows 7-10.
        Key::Comma => Key::Alpha,
        Key::Alpha => Key::LeftShift,
        Key::Shift => Key::RightShift,
        Key::Neg => Key::Space,
        Key::Seven
        | Key::Eight
        | Key::Nine
        | Key::Multiply
        | Key::Four
        | Key::Five
        | Key::Six
        | Key::Minus
        | Key::One
        | Key::Two
        | Key::Three
        | Key::Plus
        | Key::Zero
        | Key::Point
        | Key::Enter
        | Key::On => key,
        _ => return None,
    })
}

