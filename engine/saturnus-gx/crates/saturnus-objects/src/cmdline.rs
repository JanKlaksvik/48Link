//! The command line being edited and the state of the ROM's editor (entry
//! mode, alpha, shifts), read from RAM without pressing a key.
//!
//! The ROM keeps the text reversed and NUL-terminated just below its
//! temporary environments, with no length field; the cursor and the
//! editor's flags sit in system RAM. Locations per model were found by
//! observation (wiki: hardware/command-line; the 28S: wiki:
//! hardware/hp28s "Command line").

use crate::error::Error;
use saturnus_core::{Machine, Model};
use serde::Serialize;

use crate::charset;
use crate::object::Memory;

type Result<T, E = Error> = std::result::Result<T, E>;

/// Most characters read (the 49G's RAM could hold more, but no line the
/// ROM edits is that long; more means the pointers are not the ROM's).
pub const MAX_CHARS: usize = 65_536;

/// Where a model's ROM keeps its editor in RAM (wiki:
/// hardware/command-line). `*_ptr` fields hold 5-nibble pointers; the
/// others are nibbles whose bits are listed with them.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EditorLayout {
    /// Pointer just past the text's first character (the temporary
    /// environments, `local_vars` in the 1991 address list).
    pub text_end_ptr: u32,
    /// Pointer past the data stack, the lowest the text may reach.
    pub stack_end_ptr: u32,
    /// The cursor, 5 nibbles, in characters from the start.
    pub cursor: u32,
    /// Bit 1 insert mode, bit 2 algebraic entry.
    pub entry: u32,
    /// Bit 1 a command line is open, bit 2 lowercase lock.
    pub line: u32,
    /// Bit 0 left shift, bit 1 right shift, bit 2 alpha.
    pub keys: u32,
    /// Bit 0 alpha lock.
    pub alpha_lock: u32,
    /// Bit 0 program entry.
    pub program: u32,
    /// The message nibble: on the 48 bit 0 is set while the header shows a
    /// message (an error); on the 49G it, or the nibble after it, reads
    /// #F while an error box has the keyboard.
    pub message: u32,
    /// Errors show in a box (49G), not in the header (48).
    pub message_box: bool,
    /// The byte the 49G's CHARS application opens on (it remembers the
    /// last one); `None` where CHARS always opens on 128 (48GX) or does
    /// not exist (48SX).
    pub chars_position: Option<u32>,
}

impl EditorLayout {
    /// 48SX (ROM J).
    pub const HP48SX: EditorLayout = EditorLayout {
        text_end_ptr: 0x70583,
        stack_end_ptr: 0x7057E,
        cursor: 0x70704,
        entry: 0x70685,
        line: 0x70687,
        keys: 0x706C4,
        alpha_lock: 0x70793,
        program: 0x70794,
        message: 0x7068B,
        message_box: false,
        chars_position: None,
    };
    /// 48GX (ROM R).
    pub const HP48GX: EditorLayout = EditorLayout {
        text_end_ptr: 0x80702,
        stack_end_ptr: 0x806FD,
        cursor: 0x80882,
        entry: 0x80803,
        line: 0x80805,
        keys: 0x80842,
        alpha_lock: 0x80911,
        program: 0x80912,
        message: 0x80809,
        message_box: false,
        chars_position: None,
    };
    /// 49G (ROM 2.10).
    pub const HP49G: EditorLayout = EditorLayout {
        text_end_ptr: 0x80702,
        stack_end_ptr: 0x806FD,
        cursor: 0x80F61,
        entry: 0x80EC2,
        line: 0x80EC4,
        keys: 0x80F01,
        alpha_lock: 0x80FF0,
        program: 0x80FF1,
        message: 0x80EC8,
        message_box: true,
        chars_position: Some(0x818CF),
    };

    /// The layout of `model`, or `None` for the aplet models, the Pioneers (42S, 27S,
    /// 17BII, 17B), the 28S (read by [`read_hp28`]) and the 19BII.
    pub fn of(model: Model) -> Option<EditorLayout> {
        match model {
            Model::Hp48sx => Some(Self::HP48SX),
            Model::Hp48gx => Some(Self::HP48GX),
            Model::Hp49g => Some(Self::HP49G),
            Model::Hp38g
            | Model::Hp39g
            | Model::Hp40g
            | Model::Hp42s
            | Model::Hp27s
            | Model::Hp17bii
            | Model::Hp17b
            | Model::Hp28s
            | Model::Hp19bii => None,
        }
    }

    /// The layout of `model` or [`Error::NoCommandLine`], which names what
    /// the model lacks.
    pub fn require(model: Model) -> Result<EditorLayout> {
        Self::of(model).ok_or(Error::NoCommandLine(model))
    }
}

/// Where the 28S's ROM (2BB, its only revision) keeps its command line
/// (wiki: hardware/hp28s "Command line"). The text is kept as on the
/// 48, reversed below a pointer, and zeroed when the line closes; the
/// line closes when it empties, so an open line always has text.
#[derive(Clone, Copy, Debug)]
pub struct Hp28;

impl Hp28 {
    /// Pointer just past the text's first character.
    pub const TEXT_END_PTR: u32 = 0xC006E;
    /// Pointer never above the byte under the text.
    pub const FLOOR_PTR: u32 = 0xC0069;
    /// The cursor, 5 nibbles, in characters from the start.
    pub const CURSOR: u32 = 0xC0126;
    /// Bit 0: a command line is open.
    pub const OPEN: u32 = 0xC015D;
    /// Bit 1 insert mode (the ROM starts in replace mode), bit 2
    /// algebraic entry.
    pub const ENTRY: u32 = 0xC00EE;
    /// Bit 0: alpha entry mode (α, `«`, EDIT).
    pub const ALPHA_ENTRY: u32 = 0xC00ED;
    /// Bit 2: lowercase.
    pub const LOWERCASE: u32 = 0xC00F0;
}

/// The editor as the ROM left it.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Editor {
    /// A command line is open (also an empty one, and in `EDIT`).
    pub active: bool,
    /// The text as HP bytes, empty when no line is open.
    pub text: Vec<u8>,
    /// The cursor in characters, 0 before the first.
    pub cursor: usize,
    /// Insert mode (off: typing replaces the character at the cursor).
    pub insert: bool,
    /// Algebraic entry mode (after `'`).
    pub algebraic: bool,
    /// Program entry mode (after `«`, or ENTRY); on the 28S its alpha
    /// entry mode (α, `«`, EDIT).
    pub program: bool,
    /// Lowercase lock.
    pub lowercase: bool,
    /// Alpha is on (for one key, or locked).
    pub alpha: bool,
    /// Alpha is locked.
    pub alpha_lock: bool,
    /// The left shift is pending.
    pub left_shift: bool,
    /// The right shift is pending.
    pub right_shift: bool,
    /// The ROM shows an error: in the header (48) or in a box (49G).
    pub message: bool,
}

/// The `commandLine` protocol answer.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct CommandLine {
    /// A command line is open.
    pub active: bool,
    /// Its text (empty when none is open).
    pub text: String,
    /// The cursor in calculator characters (0 before the first).
    pub cursor: usize,
}

fn nibble(mem: &dyn Memory, addr: u32) -> Result<u8> {
    mem.nibble(addr).ok_or(Error::Unreadable(addr))
}

fn field(mem: &dyn Memory, addr: u32, len: u32) -> Result<u32> {
    let mut v = 0;
    for i in (0..len).rev() {
        v = (v << 4) | u32::from(nibble(mem, addr + i)?);
    }
    Ok(v)
}

fn bit(mem: &dyn Memory, addr: u32, b: u8) -> Result<bool> {
    Ok(nibble(mem, addr)? & (1 << b) != 0)
}

/// The text kept reversed and NUL-terminated below the pointer at
/// `end_ptr`, reaching down to the pointer at `floor_ptr` at most.
fn reversed_text(mem: &dyn Memory, end_ptr: u32, floor_ptr: u32) -> Result<Vec<u8>> {
    let end = field(mem, end_ptr, 5)?;
    let floor = field(mem, floor_ptr, 5)?;
    if floor >= end {
        return Err(Error::Memory(format!(
            "the command line pointers (#{floor:05X}, #{end:05X}) are not the ROM's"
        )));
    }
    let mut text = Vec::new();
    let mut a = end;
    while a >= floor + 2 {
        a -= 2;
        let b = field(mem, a, 2)? as u8;
        if b == 0 {
            break;
        }
        if text.len() >= MAX_CHARS {
            return Err(Error::Memory(format!(
                "the command line is longer than {MAX_CHARS} characters"
            )));
        }
        text.push(b);
    }
    Ok(text)
}

/// Read the editor through `layout`.
pub fn read(mem: &dyn Memory, layout: &EditorLayout) -> Result<Editor> {
    let active = bit(mem, layout.line, 1)?;
    let text = if active {
        reversed_text(mem, layout.text_end_ptr, layout.stack_end_ptr)?
    } else {
        Vec::new()
    };
    let cursor = field(mem, layout.cursor, 5)? as usize;
    let keys = nibble(mem, layout.keys)?;
    let message = if layout.message_box {
        !active && (nibble(mem, layout.message)? == 0xF || nibble(mem, layout.message + 1)? == 0xF)
    } else {
        bit(mem, layout.message, 0)?
    };
    Ok(Editor {
        message,
        active,
        cursor: if active { cursor.min(text.len()) } else { 0 },
        text,
        insert: bit(mem, layout.entry, 1)?,
        algebraic: bit(mem, layout.entry, 2)?,
        program: bit(mem, layout.program, 0)?,
        lowercase: bit(mem, layout.line, 2)?,
        alpha: keys & 4 != 0,
        alpha_lock: bit(mem, layout.alpha_lock, 0)?,
        left_shift: keys & 1 != 0,
        right_shift: keys & 2 != 0,
    })
}

/// Read the 28S's editor ([`Hp28`]). Its shift and α show on the
/// annunciators, so `left_shift` and `alpha` stay false here, as do the
/// fields it has no counterpart for.
pub fn read_hp28(mem: &dyn Memory) -> Result<Editor> {
    let active = bit(mem, Hp28::OPEN, 0)?;
    let text = if active {
        reversed_text(mem, Hp28::TEXT_END_PTR, Hp28::FLOOR_PTR)?
    } else {
        Vec::new()
    };
    let cursor = field(mem, Hp28::CURSOR, 5)? as usize;
    Ok(Editor {
        active,
        cursor: if active { cursor.min(text.len()) } else { 0 },
        text,
        insert: bit(mem, Hp28::ENTRY, 1)?,
        algebraic: bit(mem, Hp28::ENTRY, 2)?,
        program: bit(mem, Hp28::ALPHA_ENTRY, 0)?,
        lowercase: bit(mem, Hp28::LOWERCASE, 2)?,
        ..Editor::default()
    })
}

/// The editor of `machine` (48SX, 48GX, 49G, 28S).
pub fn editor(machine: &Machine) -> Result<Editor> {
    if machine.model() == Model::Hp28s {
        return read_hp28(machine);
    }
    read(machine, &EditorLayout::require(machine.model())?)
}

/// The command line of `machine`: open or not, its text and cursor.
pub fn command_line(machine: &Machine) -> Result<CommandLine> {
    let e = editor(machine)?;
    let text = if machine.model() == Model::Hp28s {
        charset::decode_hp28(&e.text)
    } else {
        charset::decode(&e.text)
    };
    Ok(CommandLine {
        active: e.active,
        text,
        cursor: e.cursor,
    })
}

