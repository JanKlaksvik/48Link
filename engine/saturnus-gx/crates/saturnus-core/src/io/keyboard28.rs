//! HP 28S keyboard matrix (wiki: hardware/hp28s "Keyboard", from the KML
//! 2.0 OutIn table and the Owner's Manual's key figures).
//!
//! The 48's scanning model (see [`super::keyboard`]) on a wider matrix: the
//! CPU drives OUT bits 1-7 and reads IN bits 0-11; ON is IN bit 15 for any
//! OUT. The left (letter) half takes IN #001, #020, #040, #100, #400 and
//! #800; the right half IN #002, #004, #008, #010, #080 and #200. The six
//! menu keys are the right half's top row (`A`-`F`, the softkey names of
//! every model); with no menu shown they act as the cursor menu printed
//! above them (INS DEL ▲ ▼ ◀ ▶). The letters of the left half are
//! `LetterA`-`LetterZ`.

use super::keyboard::{Key, KeyPos};

/// Position of `key` on the 28S keyboard, or `None` for a key it lacks.
pub(crate) fn position(key: Key) -> Option<KeyPos> {
    let (out, mask) = match key {
        // Left half: rows of six from the top on OUT 6 down to 1, columns
        // left to right on IN #100 #800 #040 #020 #001 #400; SPACE is two
        // columns wide.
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
        Key::Hash => (2, 0x040),
        Key::LBrace => (2, 0x020),
        Key::LBracket => (2, 0x001),
        Key::LParen => (2, 0x400),
        Key::Space => (1, 0x800),
        Key::Program => (1, 0x040),
        Key::Equals => (1, 0x020),
        Key::Lc => (1, 0x001),
        Key::Alpha => (1, 0x400),
        // Right half: rows from the top on OUT 7 down to 1, columns on IN
        // #002 #080 #200 #004 #008 #010; ENTER is two columns wide, ON
        // bottom left.
        Key::A => (7, 0x002),
        Key::B => (7, 0x080),
        Key::C => (7, 0x200),
        Key::D => (7, 0x004),
        Key::E => (7, 0x008),
        Key::F => (7, 0x010),
        Key::Shift => (6, 0x002),
        Key::Cursor => (6, 0x080),
        Key::Trig => (6, 0x200),
        Key::Solv => (6, 0x004),
        Key::User => (6, 0x008),
        Key::Nxt => (6, 0x010),
        Key::Enter => (5, 0x080),
        Key::Neg => (5, 0x200),
        Key::Eex => (5, 0x004),
        Key::Drop => (5, 0x008),
        Key::Backspace => (5, 0x010),
        Key::Quote => (4, 0x002),
        Key::Seven => (4, 0x080),
        Key::Eight => (4, 0x200),
        Key::Nine => (4, 0x004),
        Key::Divide => (4, 0x008),
        Key::Sto => (3, 0x002),
        Key::Four => (3, 0x080),
        Key::Five => (3, 0x200),
        Key::Six => (3, 0x004),
        Key::Multiply => (3, 0x008),
        Key::Eval => (2, 0x002),
        Key::One => (2, 0x080),
        Key::Two => (2, 0x200),
        Key::Three => (2, 0x004),
        Key::Minus => (2, 0x008),
        Key::Zero => (1, 0x080),
        Key::Point => (1, 0x200),
        Key::Comma => (1, 0x004),
        Key::Plus => (1, 0x008),
        Key::On => return Some(KeyPos::On),
        _ => return None,
    };
    Some(KeyPos::Matrix { out, mask })
}

