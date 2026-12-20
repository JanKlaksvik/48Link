//! HP 19BII keyboard matrix (wiki: hardware/hp19bii "Keyboard", from the
//! KML 2.0 OutIn table and the Owner's Manual's key figures).
//!
//! The 28S's matrix (see [`super::keyboard28`]) with the 19BII's keys: OUT
//! bits 1-7, IN bits 0-11, ON on IN bit 15. The letter half (left) takes
//! IN #100 #800 #040 #020 #001 #400 column by column, as the 28S's; its
//! bottom row is SPACE (two columns wide), INS, DEL, ◀ and ▶. The right
//! half takes IN #002 #080 #200 #004 #008 #010; its top row is the six
//! menu keys `A`-`F`, INPUT is two columns wide, ON bottom left.

use super::keyboard::{Key, KeyPos};

/// Position of `key` on the 19BII keyboard, or `None` for a key it lacks.
pub(crate) fn position(key: Key) -> Option<KeyPos> {
    let (out, mask) = match key {
        Key::LetterA => (6, 0x100),
        Key::LetterB => (6, 0x800),
        Key::LetterC => (6, 0x040),
        Key::LetterD => (6, 0x020),
        Key::LetterE => (6, 0x001),
        Key::LetterF => (6, 0x400),
        Key::LetterG => (5, 0x100),
        Key::LetterH => (5, 0x800),
        Key::LetterI => (5, 0x040),
        Key::LetterJ => (5, 0x020),
        Key::LetterK => (5, 0x001),
        Key::LetterL => (5, 0x400),
        Key::LetterM => (4, 0x100),
        Key::LetterN => (4, 0x800),
        Key::LetterO => (4, 0x040),
        Key::LetterP => (4, 0x020),
        Key::LetterQ => (4, 0x001),
        Key::LetterR => (4, 0x400),
        Key::LetterS => (3, 0x100),
        Key::LetterT => (3, 0x800),
        Key::LetterU => (3, 0x040),
        Key::LetterV => (3, 0x020),
        Key::LetterW => (3, 0x001),
        Key::LetterX => (3, 0x400),
        Key::LetterY => (2, 0x100),
        Key::LetterZ => (2, 0x800),
        Key::Question => (2, 0x040),
        Key::Dollar => (2, 0x020),
        Key::Hash => (2, 0x001),
        Key::Colon => (2, 0x400),
        Key::Space => (1, 0x800),
        Key::Ins => (1, 0x040),
        Key::Del => (1, 0x020),
        Key::Left => (1, 0x001),
        Key::Right => (1, 0x400),
        Key::A => (7, 0x002),
        Key::B => (7, 0x080),
        Key::C => (7, 0x200),
        Key::D => (7, 0x004),
        Key::E => (7, 0x008),
        Key::F => (7, 0x010),
        Key::Shift => (6, 0x002),
        Key::Sto => (6, 0x080),
        Key::Rcl => (6, 0x200),
        Key::Dsp => (6, 0x004),
        Key::Prt => (6, 0x008),
        Key::Exit => (6, 0x010),
        Key::Input => (5, 0x080),
        Key::Neg => (5, 0x200),
        Key::LParen => (5, 0x004),
        Key::RParen => (5, 0x008),
        Key::Backspace => (5, 0x010),
        Key::Up => (4, 0x002),
        Key::Seven => (4, 0x080),
        Key::Eight => (4, 0x200),
        Key::Nine => (4, 0x004),
        Key::Divide => (4, 0x008),
        Key::Down => (3, 0x002),
        Key::Four => (3, 0x080),
        Key::Five => (3, 0x200),
        Key::Six => (3, 0x004),
        Key::Multiply => (3, 0x008),
        Key::Percent => (2, 0x002),
        Key::One => (2, 0x080),
        Key::Two => (2, 0x200),
        Key::Three => (2, 0x004),
        Key::Minus => (2, 0x008),
        Key::Zero => (1, 0x080),
        Key::Point => (1, 0x200),
        Key::Equals => (1, 0x004),
        Key::Plus => (1, 0x008),
        Key::On => return Some(KeyPos::On),
        _ => return None,
    };
    Some(KeyPos::Matrix { out, mask })
}

