//! Keyboard matrices of the supported models (wiki: hardware/keyboard).
//!
//! The CPU drives OUT lines and reads back IN lines: a pressed key
//! connects one OUT line to one IN line. The ON key is wired to IN bit 15
//! and reads as pressed regardless of OUT. The 48SX and 48GX share one
//! matrix ("HP48 matrix": 9 OUT x 6 IN); the 49G has its own ("HP49G
//! matrix": 8 OUT x 8 IN, see [`super::keyboard49`]). The 38G uses the 48
//! matrix and the 39G/40G the 49G matrix, each with its own key labels
//! (see [`super::keyboard_aplet`]). The 42S has its own 6 OUT x 7 IN
//! matrix with EXIT on the ON line (see [`super::keyboard42`]); the 27S
//! and the 17B/17BII put their own keys on it (see
//! [`super::keyboard_pioneer`]).
//!
//! [`Key`] is one key set across models: keys with the same label and
//! function share a variant and a script name ("enter", "sto", "sin"),
//! and a model only answers the keys it has ([`Key::position`]). A label
//! sits wherever that model has it: SIN on the 38G is at the 48's COS
//! position. The six softkeys (menu keys) are `A`-`F` on every model
//! (their alpha letters on the 48 and 49G); "f1"-"f6" are accepted as
//! names for them.

/// Which keyboard matrix a model has.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Default)]
pub enum Layout {
    /// HP48 SX/GX (and the 38G, which uses the same matrix).
    #[default]
    Hp48,
    /// HP49G.
    Hp49,
    /// HP 38G: the 48 matrix with the 38G's labels, VAR and NXT positions
    /// empty (wiki: hardware/hp38g "Keyboard").
    Hp38,
    /// HP 39G and 40G: the 49G matrix with the 39G's labels (wiki:
    /// hardware/hp39g-40g "Keyboard").
    Hp39,
    /// HP 42S: 6 OUT x 7 IN, EXIT on IN bit 15 (wiki: hardware/hp42s
    /// "Keyboard").
    Hp42,
    /// HP 27S: the 42S's matrix with the 27S's keys (wiki: hardware/hp27s
    /// "Keyboard").
    Hp27,
    /// HP 17B and 17BII: the 42S's matrix with the 17B's keys (wiki:
    /// hardware/hp17bii "Keyboard").
    Hp17,
    /// HP 28S: 7 OUT x 12 IN, ON on IN bit 15 (wiki: hardware/hp28s
    /// "Keyboard").
    Hp28,
    /// HP 19BII: the 28S's 7 OUT x 12 IN matrix with the 19BII's keys
    /// (wiki: hardware/hp19bii "Keyboard").
    Hp19,
}

impl Layout {
    /// IN lines the matrix uses: 6 on the 48 matrix, 8 on the 49G's, 7
    /// on the 42S's, 12 on the 28S's.
    pub fn in_mask(self) -> u16 {
        match self {
            Layout::Hp48 | Layout::Hp38 => 0x3F,
            Layout::Hp42 | Layout::Hp27 | Layout::Hp17 => 0x7F,
            Layout::Hp49 | Layout::Hp39 => 0xFF,
            Layout::Hp28 | Layout::Hp19 => 0xFFF,
        }
    }
}

/// Where a key sits in a matrix.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum KeyPos {
    /// Crossing of OUT bit `out` and the IN bits in `mask`.
    Matrix {
        /// OUT bit index.
        out: usize,
        /// IN mask (one bit).
        mask: u16,
    },
    /// The ON key: IN bit 15 for any OUT.
    On,
}

/// A calculator key.
#[derive(Clone, Copy, PartialEq, Eq, Hash, Debug)]
#[allow(missing_docs)]
pub enum Key {
    // Softkeys A-F (48: OUT bit 8 and #002/#10; 49G: F1-F6)
    A,
    B,
    C,
    D,
    E,
    F,
    Prg,
    Cst,
    Var,
    Up,
    Nxt,
    Sto,
    Eval,
    Left,
    Down,
    Right,
    Cos,
    Tan,
    Sqrt,
    Power,
    Inv,
    Enter,
    Neg,
    Eex,
    Del,
    Backspace,
    Alpha,
    Sin,
    Seven,
    Eight,
    Nine,
    Divide,
    LeftShift,
    Mth,
    Four,
    Five,
    Six,
    Multiply,
    RightShift,
    One,
    Two,
    Three,
    Minus,
    Quote,
    Zero,
    Point,
    Space,
    Plus,
    // 49G only
    Apps,
    Mode,
    Tool,
    Hist,
    Cat,
    Eqw,
    Symb,
    /// The 49G's variable key "X".
    X,
    // 38G and 39G/40G labels
    Plot,
    Num,
    Lib,
    Math,
    Home,
    /// The X,T,θ key.
    Xt,
    LParen,
    RParen,
    Shift,
    Comma,
    Aplet,
    Views,
    Vars,
    /// The 39G's d/dx key.
    Ddx,
    Ln,
    Log,
    /// The 39G's x² key.
    Square,
    // 42S labels
    /// Σ+ (the 42S's first top-row key).
    SigmaPlus,
    /// XEQ, execute.
    Xeq,
    /// RCL, recall.
    Rcl,
    /// R↓, roll down.
    RollDown,
    /// x≷y, swap X and Y.
    Swap,
    /// R/S, run/stop.
    Rs,
    // 27S and 17B/17BII labels
    /// %, percent (17B/17BII).
    Percent,
    /// DSP, display format (17B/17BII).
    Dsp,
    /// PRT, print (17B/17BII).
    Prt,
    /// EXIT, leave a menu: a matrix key on the 27S and 17B/17BII. On the
    /// 42S, whose ON key is labelled EXIT, the name presses ON.
    Exit,
    /// INPUT, the wide key of the third row (ENTER in RPN on the 17BII).
    Input,
    /// =, equals.
    Equals,
    // 28S labels: the letter keys of its left half (its menu keys are A-F),
    // delimiters and its own keys
    /// The 28S's letter key A.
    LetterA,
    /// The 28S's letter key B.
    LetterB,
    /// The 28S's letter key C.
    LetterC,
    /// The 28S's letter key D.
    LetterD,
    /// The 28S's letter key E.
    LetterE,
    /// The 28S's letter key F.
    LetterF,
    /// The 28S's letter key G.
    LetterG,
    /// The 28S's letter key H.
    LetterH,
    /// The 28S's letter key I.
    LetterI,
    /// The 28S's letter key J.
    LetterJ,
    /// The 28S's letter key K.
    LetterK,
    /// The 28S's letter key L.
    LetterL,
    /// The 28S's letter key M.
    LetterM,
    /// The 28S's letter key N.
    LetterN,
    /// The 28S's letter key O.
    LetterO,
    /// The 28S's letter key P.
    LetterP,
    /// The 28S's letter key Q.
    LetterQ,
    /// The 28S's letter key R.
    LetterR,
    /// The 28S's letter key S.
    LetterS,
    /// The 28S's letter key T.
    LetterT,
    /// The 28S's letter key U.
    LetterU,
    /// The 28S's letter key V.
    LetterV,
    /// The 28S's letter key W.
    LetterW,
    /// The 28S's letter key X.
    LetterX,
    /// The 28S's letter key Y.
    LetterY,
    /// The 28S's letter key Z.
    LetterZ,
    /// #, binary integers (28S).
    Hash,
    /// { }, list delimiters (28S).
    LBrace,
    /// [ ], vector and matrix delimiters (28S).
    LBracket,
    /// « », program delimiters (28S).
    Program,
    /// LC, lowercase lock (28S).
    Lc,
    /// The cursor-menu key between shift and TRIG (28S).
    Cursor,
    /// TRIG menu (28S).
    Trig,
    /// SOLV menu (28S).
    Solv,
    /// USER menu (28S).
    User,
    /// DROP (28S).
    Drop,
    // 19BII labels on its letter half
    /// INS, insert mode (19BII).
    Ins,
    /// The 19BII's ? key.
    Question,
    /// The 19BII's $ key.
    Dollar,
    /// The 19BII's : key.
    Colon,
    /// The ON key, wired to IN bit 15 independent of OUT.
    On,
}

/// IN bit of the ON key.
const ON_IN_BIT: u16 = 0x8000;

impl Key {
    /// Every key of every model, ON last.
    pub const ALL: [Key; 126] = [
        Key::A,
        Key::B,
        Key::C,
        Key::D,
        Key::E,
        Key::F,
        Key::Prg,
        Key::Cst,
        Key::Var,
        Key::Up,
        Key::Nxt,
        Key::Sto,
        Key::Eval,
        Key::Left,
        Key::Down,
        Key::Right,
        Key::Cos,
        Key::Tan,
        Key::Sqrt,
        Key::Power,
        Key::Inv,
        Key::Enter,
        Key::Neg,
        Key::Eex,
        Key::Del,
        Key::Backspace,
        Key::Alpha,
        Key::Sin,
        Key::Seven,
        Key::Eight,
        Key::Nine,
        Key::Divide,
        Key::LeftShift,
        Key::Mth,
        Key::Four,
        Key::Five,
        Key::Six,
        Key::Multiply,
        Key::RightShift,
        Key::One,
        Key::Two,
        Key::Three,
        Key::Minus,
        Key::Quote,
        Key::Zero,
        Key::Point,
        Key::Space,
        Key::Plus,
        Key::Apps,
        Key::Mode,
        Key::Tool,
        Key::Hist,
        Key::Cat,
        Key::Eqw,
        Key::Symb,
        Key::X,
        Key::Plot,
        Key::Num,
        Key::Lib,
        Key::Math,
        Key::Home,
        Key::Xt,
        Key::LParen,
        Key::RParen,
        Key::Shift,
        Key::Comma,
        Key::Aplet,
        Key::Views,
        Key::Vars,
        Key::Ddx,
        Key::Ln,
        Key::Log,
        Key::Square,
        Key::SigmaPlus,
        Key::Xeq,
        Key::Rcl,
        Key::RollDown,
        Key::Swap,
        Key::Rs,
        Key::Percent,
        Key::Dsp,
        Key::Prt,
        Key::Exit,
        Key::Input,
        Key::Equals,
        Key::LetterA,
        Key::LetterB,
        Key::LetterC,
        Key::LetterD,
        Key::LetterE,
        Key::LetterF,
        Key::LetterG,
        Key::LetterH,
        Key::LetterI,
        Key::LetterJ,
        Key::LetterK,
        Key::LetterL,
        Key::LetterM,
        Key::LetterN,
        Key::LetterO,
        Key::LetterP,
        Key::LetterQ,
        Key::LetterR,
        Key::LetterS,
        Key::LetterT,
        Key::LetterU,
        Key::LetterV,
        Key::LetterW,
        Key::LetterX,
        Key::LetterY,
        Key::LetterZ,
        Key::Hash,
        Key::LBrace,
        Key::LBracket,
        Key::Program,
        Key::Lc,
        Key::Cursor,
        Key::Trig,
        Key::Solv,
        Key::User,
        Key::Drop,
        Key::Ins,
        Key::Question,
        Key::Dollar,
        Key::Colon,
        Key::On,
    ];

    /// Position of the key on `layout`, or `None` if that keyboard does
    /// not have it.
    pub(crate) fn position(self, layout: Layout) -> Option<KeyPos> {
        if self.is_alias(layout) {
            return Key::On.position(layout);
        }
        match layout {
            Layout::Hp48 => position_48(self),
            Layout::Hp49 => super::keyboard49::position(self),
            Layout::Hp38 => super::keyboard_aplet::as_48_key(self).and_then(position_48),
            Layout::Hp39 => {
                super::keyboard_aplet::as_49_key(self).and_then(super::keyboard49::position)
            }
            Layout::Hp42 => super::keyboard42::position(self),
            Layout::Hp27 | Layout::Hp17 => super::keyboard_pioneer::position(self, layout),
            Layout::Hp28 => super::keyboard28::position(self),
            Layout::Hp19 => super::keyboard19::position(self),
        }
    }

    /// Whether the key is another name for a key `layout` has under its own
    /// name: `exit` is the ON key wherever EXIT is not a key of its own (the
    /// 42S labels its ON key EXIT; on the 48 and 49 families it is ON's
    /// CANCEL/EXIT role, kept for old scripts).
    fn is_alias(self, layout: Layout) -> bool {
        self == Key::Exit && !matches!(layout, Layout::Hp27 | Layout::Hp17 | Layout::Hp19)
    }

    /// The keys `layout` has, in [`Key::ALL`] order (aliases left out).
    pub(crate) fn on_layout(layout: Layout) -> impl Iterator<Item = Key> {
        Key::ALL
            .into_iter()
            .filter(move |k| k.position(layout).is_some() && !k.is_alias(layout))
    }

    /// Script name: "0".."9" for digit keys, the lowercase variant name
    /// otherwise (e.g. "enter", "leftshift", "on").
    pub fn name(self) -> &'static str {
        match self {
            Key::A => "a",
            Key::B => "b",
            Key::C => "c",
            Key::D => "d",
            Key::E => "e",
            Key::F => "f",
            Key::Prg => "prg",
            Key::Cst => "cst",
            Key::Var => "var",
            Key::Up => "up",
            Key::Nxt => "nxt",
            Key::Sto => "sto",
            Key::Eval => "eval",
            Key::Left => "left",
            Key::Down => "down",
            Key::Right => "right",
            Key::Cos => "cos",
            Key::Tan => "tan",
            Key::Sqrt => "sqrt",
            Key::Power => "power",
            Key::Inv => "inv",
            Key::Enter => "enter",
            Key::Neg => "neg",
            Key::Eex => "eex",
            Key::Del => "del",
            Key::Backspace => "backspace",
            Key::Alpha => "alpha",
            Key::Sin => "sin",
            Key::Seven => "7",
            Key::Eight => "8",
            Key::Nine => "9",
            Key::Divide => "divide",
            Key::LeftShift => "leftshift",
            Key::Mth => "mth",
            Key::Four => "4",
            Key::Five => "5",
            Key::Six => "6",
            Key::Multiply => "multiply",
            Key::RightShift => "rightshift",
            Key::One => "1",
            Key::Two => "2",
            Key::Three => "3",
            Key::Minus => "minus",
            Key::Quote => "quote",
            Key::Zero => "0",
            Key::Point => "point",
            Key::Space => "space",
            Key::Plus => "plus",
            Key::Apps => "apps",
            Key::Mode => "mode",
            Key::Tool => "tool",
            Key::Hist => "hist",
            Key::Cat => "cat",
            Key::Eqw => "eqw",
            Key::Symb => "symb",
            Key::X => "x",
            Key::Plot => "plot",
            Key::Num => "num",
            Key::Lib => "lib",
            Key::Math => "math",
            Key::Home => "home",
            Key::Xt => "xt",
            Key::LParen => "lparen",
            Key::RParen => "rparen",
            Key::Shift => "shift",
            Key::Comma => "comma",
            Key::Aplet => "aplet",
            Key::Views => "views",
            Key::Vars => "vars",
            Key::Ddx => "ddx",
            Key::Ln => "ln",
            Key::Log => "log",
            Key::Square => "square",
            Key::SigmaPlus => "sigmaplus",
            Key::Xeq => "xeq",
            Key::Rcl => "rcl",
            Key::RollDown => "rdn",
            Key::Swap => "swap",
            Key::Rs => "rs",
            Key::Percent => "percent",
            Key::Dsp => "dsp",
            Key::Prt => "prt",
            Key::Exit => "exit",
            Key::Input => "input",
            Key::Equals => "equals",
            Key::LetterA => "lettera",
            Key::LetterB => "letterb",
            Key::LetterC => "letterc",
            Key::LetterD => "letterd",
            Key::LetterE => "lettere",
            Key::LetterF => "letterf",
            Key::LetterG => "letterg",
            Key::LetterH => "letterh",
            Key::LetterI => "letteri",
            Key::LetterJ => "letterj",
            Key::LetterK => "letterk",
            Key::LetterL => "letterl",
            Key::LetterM => "letterm",
            Key::LetterN => "lettern",
            Key::LetterO => "lettero",
            Key::LetterP => "letterp",
            Key::LetterQ => "letterq",
            Key::LetterR => "letterr",
            Key::LetterS => "letters",
            Key::LetterT => "lettert",
            Key::LetterU => "letteru",
            Key::LetterV => "letterv",
            Key::LetterW => "letterw",
            Key::LetterX => "letterx",
            Key::LetterY => "lettery",
            Key::LetterZ => "letterz",
            Key::Hash => "hash",
            Key::LBrace => "lbrace",
            Key::LBracket => "lbracket",
            Key::Program => "program",
            Key::Lc => "lc",
            Key::Cursor => "cursor",
            Key::Trig => "trig",
            Key::Solv => "solv",
            Key::User => "user",
            Key::Drop => "drop",
            Key::Ins => "ins",
            Key::Question => "question",
            Key::Dollar => "dollar",
            Key::Colon => "colon",
            Key::On => "on",
        }
    }

    /// Look up a key by its script name (case-insensitive); "f1"-"f6"
    /// name the softkeys A-F. Model-agnostic by design: "f1" is A
    /// everywhere (the 42S, which has no A-F, then refuses it), and "exit"
    /// is [`Key::Exit`]: the EXIT key on the 27S, 17B and 17BII, the ON key
    /// on every other model.
    pub fn from_name(name: &str) -> Option<Key> {
        const SOFTKEYS: [(&str, Key); 6] = [
            ("f1", Key::A),
            ("f2", Key::B),
            ("f3", Key::C),
            ("f4", Key::D),
            ("f5", Key::E),
            ("f6", Key::F),
        ];
        Key::ALL
            .iter()
            .copied()
            .find(|k| k.name().eq_ignore_ascii_case(name))
            .or_else(|| {
                SOFTKEYS
                    .iter()
                    .find(|(n, _)| n.eq_ignore_ascii_case(name))
                    .map(|&(_, k)| k)
            })
    }
}

/// The HP48 matrix (wiki: hardware/keyboard "HP48 matrix").
pub(crate) fn position_48(key: Key) -> Option<KeyPos> {
    let (out, mask) = match key {
        Key::B => (8, 0x10),
        Key::C => (8, 0x08),
        Key::D => (8, 0x04),
        Key::E => (8, 0x02),
        Key::F => (8, 0x01),
        Key::Prg => (7, 0x10),
        Key::Cst => (7, 0x08),
        Key::Var => (7, 0x04),
        Key::Up => (7, 0x02),
        Key::Nxt => (7, 0x01),
        Key::Sto => (6, 0x10),
        Key::Eval => (6, 0x08),
        Key::Left => (6, 0x04),
        Key::Down => (6, 0x02),
        Key::Right => (6, 0x01),
        Key::Cos => (5, 0x10),
        Key::Tan => (5, 0x08),
        Key::Sqrt => (5, 0x04),
        Key::Power => (5, 0x02),
        Key::Inv => (5, 0x01),
        Key::Enter => (4, 0x10),
        Key::Neg => (4, 0x08),
        Key::Eex => (4, 0x04),
        Key::Del => (4, 0x02),
        Key::Backspace => (4, 0x01),
        Key::Alpha => (3, 0x20),
        Key::Sin => (3, 0x10),
        Key::Seven => (3, 0x08),
        Key::Eight => (3, 0x04),
        Key::Nine => (3, 0x02),
        Key::Divide => (3, 0x01),
        Key::LeftShift => (2, 0x20),
        Key::Mth => (2, 0x10),
        Key::Four => (2, 0x08),
        Key::Five => (2, 0x04),
        Key::Six => (2, 0x02),
        Key::Multiply => (2, 0x01),
        Key::RightShift => (1, 0x20),
        Key::A => (1, 0x10),
        Key::One => (1, 0x08),
        Key::Two => (1, 0x04),
        Key::Three => (1, 0x02),
        Key::Minus => (1, 0x01),
        Key::Quote => (0, 0x10),
        Key::Zero => (0, 0x08),
        Key::Point => (0, 0x04),
        Key::Space => (0, 0x02),
        Key::Plus => (0, 0x01),
        Key::On => return Some(KeyPos::On),
        Key::Apps
        | Key::Mode
        | Key::Tool
        | Key::Hist
        | Key::Cat
        | Key::Eqw
        | Key::Symb
        | Key::X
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

/// Pressed-key state of the keyboard matrix.
#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct Keyboard {
    /// The matrix keys are placed on.
    pub(crate) layout: Layout,
    /// IN bits pressed on each OUT line (index = OUT bit).
    pub(crate) rows: [u16; 9],
    /// ON key state.
    pub(crate) on: bool,
}

impl Keyboard {
    /// An HP48 keyboard with no key pressed.
    #[cfg(test)]
    pub fn new() -> Self {
        Self::default()
    }

    /// A keyboard of `layout` with no key pressed.
    pub fn with_layout(layout: Layout) -> Self {
        Self {
            layout,
            ..Self::default()
        }
    }

    /// The matrix this keyboard uses.
    pub fn layout(&self) -> Layout {
        self.layout
    }

    /// Press `k`. Returns false, changing nothing, when the layout does
    /// not have the key; [`crate::Machine::key_down`] turns that into an
    /// error before it gets here.
    pub fn press(&mut self, k: Key) -> bool {
        match k.position(self.layout) {
            Some(KeyPos::Matrix { out, mask }) => self.rows[out] |= mask,
            Some(KeyPos::On) => self.on = true,
            None => return false,
        }
        true
    }

    /// Release `k`. Returns false, changing nothing, when the layout does
    /// not have the key.
    pub fn release(&mut self, k: Key) -> bool {
        match k.position(self.layout) {
            Some(KeyPos::Matrix { out, mask }) => self.rows[out] &= !mask,
            Some(KeyPos::On) => self.on = false,
            None => return false,
        }
        true
    }

    /// Release every key.
    pub fn release_all(&mut self) {
        *self = Self::with_layout(self.layout);
    }

    /// Whether `k` is held down. A key the layout lacks is never held, so
    /// this is false for it.
    pub fn is_pressed(&self, k: Key) -> bool {
        match k.position(self.layout) {
            Some(KeyPos::Matrix { out, mask }) => self.rows[out] & mask != 0,
            Some(KeyPos::On) => self.on,
            None => false,
        }
    }

    /// Whether ON is held down.
    pub fn on_pressed(&self) -> bool {
        self.on
    }

    /// IN lines seen by the CPU for the OUT lines it drives: the OR of the
    /// rows of every set OUT bit (0..9; the 49G uses 0..8 and its row 8
    /// stays empty), plus bit 15 while ON is held.
    pub fn read_in(&self, out: u16) -> u16 {
        let mut value = self
            .rows
            .iter()
            .enumerate()
            .filter(|(i, _)| out & (1 << i) != 0)
            .fold(0u16, |acc, (_, row)| acc | *row);
        if self.on {
            value |= ON_IN_BIT;
        }
        value
    }
}

