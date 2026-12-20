//! HP 49G keyboard matrix (wiki: hardware/keyboard "HP49G matrix").
//!
//! Same scanning model as the 48 (see [`super::keyboard`]): the CPU drives
//! OUT lines and reads IN lines, a pressed key connects one OUT line to one
//! IN line, and ON is wired to IN bit 15 whatever OUT holds. The 49G uses 8
//! OUT lines (#001-#080) and 8 IN lines (#01-#80), with a different layout.
//! The keys are the shared [`Key`] set; the softkeys F1-F6 are `Key::A` to
//! `Key::F` (their alpha letters).

use super::keyboard::{Key, KeyPos};

/// Position of `key` on the 49G keyboard, or `None` for a 48-only key.
pub(crate) fn position(key: Key) -> Option<KeyPos> {
    let (out, mask) = match key {
        Key::Alpha => (7, 0x08),
        Key::LeftShift => (7, 0x04),
        Key::RightShift => (7, 0x02),
        Key::Up => (6, 0x08),
        Key::Left => (6, 0x04),
        Key::Down => (6, 0x02),
        Key::Right => (6, 0x01),
        Key::Apps => (5, 0x80),
        Key::F => (5, 0x20),
        Key::E => (5, 0x10),
        Key::D => (5, 0x08),
        Key::C => (5, 0x04),
        Key::B => (5, 0x02),
        Key::A => (5, 0x01),
        Key::Mode => (4, 0x80),
        Key::Hist => (4, 0x40),
        Key::Power => (4, 0x20),
        Key::Eex => (4, 0x10),
        Key::Tool => (3, 0x80),
        Key::Cat => (3, 0x40),
        Key::Sqrt => (3, 0x20),
        Key::Neg => (3, 0x10),
        Key::Seven => (3, 0x08),
        Key::Four => (3, 0x04),
        Key::One => (3, 0x02),
        Key::Zero => (3, 0x01),
        Key::Var => (2, 0x80),
        Key::Eqw => (2, 0x40),
        Key::Sin => (2, 0x20),
        Key::X => (2, 0x10),
        Key::Eight => (2, 0x08),
        Key::Five => (2, 0x04),
        Key::Two => (2, 0x02),
        Key::Point => (2, 0x01),
        Key::Sto => (1, 0x80),
        Key::Symb => (1, 0x40),
        Key::Cos => (1, 0x20),
        Key::Inv => (1, 0x10),
        Key::Nine => (1, 0x08),
        Key::Six => (1, 0x04),
        Key::Three => (1, 0x02),
        Key::Space => (1, 0x01),
        Key::Nxt => (0, 0x80),
        Key::Backspace => (0, 0x40),
        Key::Tan => (0, 0x20),
        Key::Divide => (0, 0x10),
        Key::Multiply => (0, 0x08),
        Key::Minus => (0, 0x04),
        Key::Plus => (0, 0x02),
        Key::Enter => (0, 0x01),
        Key::On => return Some(KeyPos::On),
        Key::Prg
        | Key::Cst
        | Key::Eval
        | Key::Del
        | Key::Mth
        | Key::Quote
        | Key::Plot
        | Key::Num
        | Key::Lib
        | Key::Math
        | Key::Home
        | Key::Xt
        | Key::LParen
        | Key::RParen
        | Key::Shift
        | Key::Comma
        | Key::Aplet
        | Key::Views
        | Key::Vars
        | Key::Ddx
        | Key::Ln
        | Key::Log
        | Key::Square
        | Key::SigmaPlus
        | Key::Xeq
        | Key::Rcl
        | Key::RollDown
        | Key::Swap
        | Key::Rs
        | Key::Percent
        | Key::Dsp
        | Key::Prt
        | Key::Exit
        | Key::Input
        | Key::Equals
        | Key::LetterA
        | Key::LetterB
        | Key::LetterC
        | Key::LetterD
        | Key::LetterE
        | Key::LetterF
        | Key::LetterG
        | Key::LetterH
        | Key::LetterI
        | Key::LetterJ
        | Key::LetterK
        | Key::LetterL
        | Key::LetterM
        | Key::LetterN
        | Key::LetterO
        | Key::LetterP
        | Key::LetterQ
        | Key::LetterR
        | Key::LetterS
        | Key::LetterT
        | Key::LetterU
        | Key::LetterV
        | Key::LetterW
        | Key::LetterX
        | Key::LetterY
        | Key::LetterZ
        | Key::Hash
        | Key::LBrace
        | Key::LBracket
        | Key::Program
        | Key::Lc
        | Key::Cursor
        | Key::Trig
        | Key::Solv
        | Key::User
        | Key::Drop
        | Key::Ins
        | Key::Question
        | Key::Dollar
        | Key::Colon => return None,
    };
    Some(KeyPos::Matrix { out, mask })
}

