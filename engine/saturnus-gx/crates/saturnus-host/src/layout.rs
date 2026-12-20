//! Physical key layouts for drawing a generic keyboard.
//!
//! The core knows each key's matrix position, not where it sits on the
//! case. These tables place every key of a model on a grid of
//! [`GRID_COLUMNS`] units per row, top row first, so a front end can draw
//! plain labelled buttons in the real arrangement. The labels are generic
//! text (key names, digits, arrows), not artwork from any calculator.
//!
//! Sources: the 48 arrangement is the one of the key codes counted from the
//! top-left, six keys in the first four rows, ENTER two keys wide, five keys
//! in the rows below (wiki: hardware/keyboard "ROM data structures"). The
//! 38G is the 48 case with VAR and NXT removed, each 38G key at the place of
//! a 48 key (wiki: hardware/hp38g "Keyboard", an inference there); the
//! 39G/40G keys sit at the places of the 49G's the same way (wiki:
//! hardware/hp39g-40g "Keyboard"). The 49G
//! has six softkeys, APPS MODE TOOL / VAR STO NXT beside the arrow keys, then
//! seven rows of five; the wiki has its matrix (wiki: hardware/keyboard
//! "HP49G matrix") but not its case, so this arrangement is unverified, and
//! the round arrow pad is drawn as a plain up / left down right block.
//! The 42S has six keys in its first two rows, ENTER two keys wide, then
//! five keys per row with ▲ ▼ shift EXIT on the left (wiki: hardware/hp42s
//! "Keyboard", and the owner's calculator). The 27S, 17B and 17BII share
//! that case with six menu keys on top, INPUT two keys wide, and the ON
//! line's key bottom left (wiki: hardware/hp27s, hardware/hp17bii
//! "Keyboard", from the KML 2.0 matrix tables). The 28S's two halves are
//! drawn one above the other: six letter rows (SPACE two keys wide), then
//! the menu keys, the shift row, ENTER two keys wide and four rows of
//! five (wiki: hardware/hp28s "Keyboard", from the Owner's Manual).

use saturnus_core::Model;
use saturnus_core::io::Key;

/// Grid units per keyboard row: six keys of 5 units or five keys of 6.
pub const GRID_COLUMNS: u8 = 30;

/// One key on the drawn keyboard.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct KeySpec {
    /// Script name accepted by `key_down` / `key_up` (see `Key::name`).
    pub name: &'static str,
    /// Text to print on the button.
    pub label: &'static str,
    /// Row, 0 at the top.
    pub row: u8,
    /// Left edge in grid units (0..[`GRID_COLUMNS`]).
    pub x: u8,
    /// Width in grid units.
    pub w: u8,
}

const fn k(name: &'static str, label: &'static str, row: u8, x: u8, w: u8) -> KeySpec {
    KeySpec {
        name,
        label,
        row,
        x,
        w,
    }
}

/// The 48SX and 48GX keyboard.
const HP48: [KeySpec; 49] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("mth", "MTH", 1, 0, 5),
    k("prg", "PRG", 1, 5, 5),
    k("cst", "CST", 1, 10, 5),
    k("var", "VAR", 1, 15, 5),
    k("up", "▲", 1, 20, 5),
    k("nxt", "NXT", 1, 25, 5),
    k("quote", "'", 2, 0, 5),
    k("sto", "STO", 2, 5, 5),
    k("eval", "EVAL", 2, 10, 5),
    k("left", "◀", 2, 15, 5),
    k("down", "▼", 2, 20, 5),
    k("right", "▶", 2, 25, 5),
    k("sin", "SIN", 3, 0, 5),
    k("cos", "COS", 3, 5, 5),
    k("tan", "TAN", 3, 10, 5),
    k("sqrt", "√x", 3, 15, 5),
    k("power", "yˣ", 3, 20, 5),
    k("inv", "1/x", 3, 25, 5),
    k("enter", "ENTER", 4, 0, 10),
    k("neg", "+/-", 4, 10, 5),
    k("eex", "EEX", 4, 15, 5),
    k("del", "DEL", 4, 20, 5),
    k("backspace", "⌫", 4, 25, 5),
    k("alpha", "α", 5, 0, 6),
    k("7", "7", 5, 6, 6),
    k("8", "8", 5, 12, 6),
    k("9", "9", 5, 18, 6),
    k("divide", "÷", 5, 24, 6),
    k("leftshift", "↰", 6, 0, 6),
    k("4", "4", 6, 6, 6),
    k("5", "5", 6, 12, 6),
    k("6", "6", 6, 18, 6),
    k("multiply", "×", 6, 24, 6),
    k("rightshift", "↱", 7, 0, 6),
    k("1", "1", 7, 6, 6),
    k("2", "2", 7, 12, 6),
    k("3", "3", 7, 18, 6),
    k("minus", "−", 7, 24, 6),
    k("on", "ON", 8, 0, 6),
    k("0", "0", 8, 6, 6),
    k("point", ".", 8, 12, 6),
    k("space", "SPC", 8, 18, 6),
    k("plus", "+", 8, 24, 6),
];

/// The 38G keyboard: the 48 case without VAR and NXT, each 38G key at the
/// place of a 48 key, under its own name (wiki: hardware/hp38g "Keyboard").
const HP38: [KeySpec; 47] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("plot", "PLOT", 1, 0, 5),
    k("symb", "SYMB", 1, 5, 5),
    k("num", "NUM", 1, 10, 5),
    k("up", "▲", 1, 20, 5),
    k("lib", "LIB", 2, 0, 5),
    k("var", "VAR", 2, 5, 5),
    k("math", "MATH", 2, 10, 5),
    k("left", "◀", 2, 15, 5),
    k("down", "▼", 2, 20, 5),
    k("right", "▶", 2, 25, 5),
    k("home", "HOME", 3, 0, 5),
    k("sin", "SIN", 3, 5, 5),
    k("cos", "COS", 3, 10, 5),
    k("tan", "TAN", 3, 15, 5),
    k("xt", "X,T,θ", 3, 20, 5),
    k("sqrt", "√x", 3, 25, 5),
    k("enter", "ENTER", 4, 0, 10),
    k("lparen", "(", 4, 10, 5),
    k("rparen", ")", 4, 15, 5),
    k("neg", "(-)", 4, 20, 5),
    k("power", "xʸ", 4, 25, 5),
    k("alpha", "A…Z", 5, 0, 6),
    k("7", "7", 5, 6, 6),
    k("8", "8", 5, 12, 6),
    k("9", "9", 5, 18, 6),
    k("divide", "÷", 5, 24, 6),
    k("shift", "SHIFT", 6, 0, 6),
    k("4", "4", 6, 6, 6),
    k("5", "5", 6, 12, 6),
    k("6", "6", 6, 18, 6),
    k("multiply", "×", 6, 24, 6),
    k("del", "DEL", 7, 0, 6),
    k("1", "1", 7, 6, 6),
    k("2", "2", 7, 12, 6),
    k("3", "3", 7, 18, 6),
    k("minus", "−", 7, 24, 6),
    k("on", "ON", 8, 0, 6),
    k("0", "0", 8, 6, 6),
    k("point", ".", 8, 12, 6),
    k("comma", ",", 8, 18, 6),
    k("plus", "+", 8, 24, 6),
];

/// The 39G and 40G keyboard: the 49G arrangement below, each 39G key at
/// the place of a 49G key (wiki: hardware/hp39g-40g "Keyboard", an
/// inference there; the 40G is assumed to match).
const HP39: [KeySpec; 51] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("symb", "SYMB", 1, 0, 5),
    k("plot", "PLOT", 1, 5, 5),
    k("num", "NUM", 1, 10, 5),
    k("up", "▲", 1, 20, 5),
    k("home", "HOME", 2, 0, 5),
    k("aplet", "APLET", 2, 5, 5),
    k("views", "VIEWS", 2, 10, 5),
    k("left", "◀", 2, 15, 5),
    k("down", "▼", 2, 20, 5),
    k("right", "▶", 2, 25, 5),
    k("vars", "VARS", 3, 0, 6),
    k("math", "MATH", 3, 6, 6),
    k("ddx", "d/dx", 3, 12, 6),
    k("xt", "X,T,θ", 3, 18, 6),
    k("del", "DEL", 3, 24, 6),
    k("sin", "SIN", 4, 0, 6),
    k("cos", "COS", 4, 6, 6),
    k("tan", "TAN", 4, 12, 6),
    k("ln", "LN", 4, 18, 6),
    k("log", "LOG", 4, 24, 6),
    k("square", "x²", 5, 0, 6),
    k("power", "xʸ", 5, 6, 6),
    k("lparen", "(", 5, 12, 6),
    k("rparen", ")", 5, 18, 6),
    k("divide", "÷", 5, 24, 6),
    k("comma", ",", 6, 0, 6),
    k("7", "7", 6, 6, 6),
    k("8", "8", 6, 12, 6),
    k("9", "9", 6, 18, 6),
    k("multiply", "×", 6, 24, 6),
    k("alpha", "A…Z", 7, 0, 6),
    k("4", "4", 7, 6, 6),
    k("5", "5", 7, 12, 6),
    k("6", "6", 7, 18, 6),
    k("minus", "−", 7, 24, 6),
    k("shift", "SHIFT", 8, 0, 6),
    k("1", "1", 8, 6, 6),
    k("2", "2", 8, 12, 6),
    k("3", "3", 8, 18, 6),
    k("plus", "+", 8, 24, 6),
    k("on", "ON", 9, 0, 6),
    k("0", "0", 9, 6, 6),
    k("point", ".", 9, 12, 6),
    k("neg", "(-)", 9, 18, 6),
    k("enter", "ENTER", 9, 24, 6),
];

/// The 49G keyboard.
const HP49: [KeySpec; 51] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("apps", "APPS", 1, 0, 5),
    k("mode", "MODE", 1, 5, 5),
    k("tool", "TOOL", 1, 10, 5),
    k("up", "▲", 1, 20, 5),
    k("var", "VAR", 2, 0, 5),
    k("sto", "STO", 2, 5, 5),
    k("nxt", "NXT", 2, 10, 5),
    k("left", "◀", 2, 15, 5),
    k("down", "▼", 2, 20, 5),
    k("right", "▶", 2, 25, 5),
    k("hist", "HIST", 3, 0, 6),
    k("cat", "CAT", 3, 6, 6),
    k("eqw", "EQW", 3, 12, 6),
    k("symb", "SYMB", 3, 18, 6),
    k("backspace", "⌫", 3, 24, 6),
    k("power", "yˣ", 4, 0, 6),
    k("sqrt", "√x", 4, 6, 6),
    k("sin", "SIN", 4, 12, 6),
    k("cos", "COS", 4, 18, 6),
    k("tan", "TAN", 4, 24, 6),
    k("eex", "EEX", 5, 0, 6),
    k("neg", "+/-", 5, 6, 6),
    k("x", "X", 5, 12, 6),
    k("inv", "1/x", 5, 18, 6),
    k("divide", "÷", 5, 24, 6),
    k("alpha", "α", 6, 0, 6),
    k("7", "7", 6, 6, 6),
    k("8", "8", 6, 12, 6),
    k("9", "9", 6, 18, 6),
    k("multiply", "×", 6, 24, 6),
    k("leftshift", "↰", 7, 0, 6),
    k("4", "4", 7, 6, 6),
    k("5", "5", 7, 12, 6),
    k("6", "6", 7, 18, 6),
    k("minus", "−", 7, 24, 6),
    k("rightshift", "↱", 8, 0, 6),
    k("1", "1", 8, 6, 6),
    k("2", "2", 8, 12, 6),
    k("3", "3", 8, 18, 6),
    k("plus", "+", 8, 24, 6),
    k("on", "ON", 9, 0, 6),
    k("0", "0", 9, 6, 6),
    k("point", ".", 9, 12, 6),
    k("space", "SPC", 9, 18, 6),
    k("enter", "ENTER", 9, 24, 6),
];

/// The 42S keyboard.
const HP42: [KeySpec; 37] = [
    k("sigmaplus", "Σ+", 0, 0, 5),
    k("inv", "1/x", 0, 5, 5),
    k("sqrt", "√x", 0, 10, 5),
    k("log", "LOG", 0, 15, 5),
    k("ln", "LN", 0, 20, 5),
    k("xeq", "XEQ", 0, 25, 5),
    k("sto", "STO", 1, 0, 5),
    k("rcl", "RCL", 1, 5, 5),
    k("rdn", "R↓", 1, 10, 5),
    k("sin", "SIN", 1, 15, 5),
    k("cos", "COS", 1, 20, 5),
    k("tan", "TAN", 1, 25, 5),
    k("enter", "ENTER", 2, 0, 10),
    k("swap", "x≷y", 2, 10, 5),
    k("neg", "+/-", 2, 15, 5),
    k("eex", "E", 2, 20, 5),
    k("backspace", "←", 2, 25, 5),
    k("up", "▲", 3, 0, 6),
    k("7", "7", 3, 6, 6),
    k("8", "8", 3, 12, 6),
    k("9", "9", 3, 18, 6),
    k("divide", "÷", 3, 24, 6),
    k("down", "▼", 4, 0, 6),
    k("4", "4", 4, 6, 6),
    k("5", "5", 4, 12, 6),
    k("6", "6", 4, 18, 6),
    k("multiply", "×", 4, 24, 6),
    k("shift", "⇧", 5, 0, 6),
    k("1", "1", 5, 6, 6),
    k("2", "2", 5, 12, 6),
    k("3", "3", 5, 18, 6),
    k("minus", "−", 5, 24, 6),
    k("on", "EXIT", 6, 0, 6),
    k("0", "0", 6, 6, 6),
    k("point", ".", 6, 12, 6),
    k("rs", "R/S", 6, 18, 6),
    k("plus", "+", 6, 24, 6),
];

/// The 17B and 17BII keyboard: the 42S case, six menu keys on top.
const HP17: [KeySpec; 37] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("sto", "STO", 1, 0, 5),
    k("rcl", "RCL", 1, 5, 5),
    k("percent", "%", 1, 10, 5),
    k("dsp", "DSP", 1, 15, 5),
    k("prt", "PRT", 1, 20, 5),
    k("exit", "EXIT", 1, 25, 5),
    k("input", "INPUT", 2, 0, 10),
    k("neg", "+/-", 2, 10, 5),
    k("lparen", "(", 2, 15, 5),
    k("rparen", ")", 2, 20, 5),
    k("backspace", "←", 2, 25, 5),
    k("up", "▲", 3, 0, 6),
    k("7", "7", 3, 6, 6),
    k("8", "8", 3, 12, 6),
    k("9", "9", 3, 18, 6),
    k("divide", "÷", 3, 24, 6),
    k("down", "▼", 4, 0, 6),
    k("4", "4", 4, 6, 6),
    k("5", "5", 4, 12, 6),
    k("6", "6", 4, 18, 6),
    k("multiply", "×", 4, 24, 6),
    k("shift", "⇧", 5, 0, 6),
    k("1", "1", 5, 6, 6),
    k("2", "2", 5, 12, 6),
    k("3", "3", 5, 18, 6),
    k("minus", "−", 5, 24, 6),
    k("on", "CLR", 6, 0, 6),
    k("0", "0", 6, 6, 6),
    k("point", ".", 6, 12, 6),
    k("equals", "=", 6, 18, 6),
    k("plus", "+", 6, 24, 6),
];

/// The 27S keyboard: the 17B's with SIN COS TAN in row 2.
const HP27: [KeySpec; 37] = [
    k("a", "F1", 0, 0, 5),
    k("b", "F2", 0, 5, 5),
    k("c", "F3", 0, 10, 5),
    k("d", "F4", 0, 15, 5),
    k("e", "F5", 0, 20, 5),
    k("f", "F6", 0, 25, 5),
    k("sto", "STO", 1, 0, 5),
    k("rcl", "RCL", 1, 5, 5),
    k("sin", "SIN", 1, 10, 5),
    k("cos", "COS", 1, 15, 5),
    k("tan", "TAN", 1, 20, 5),
    k("exit", "EXIT", 1, 25, 5),
    k("input", "INPUT", 2, 0, 10),
    k("neg", "+/-", 2, 10, 5),
    k("lparen", "(", 2, 15, 5),
    k("rparen", ")", 2, 20, 5),
    k("backspace", "←", 2, 25, 5),
    k("up", "▲", 3, 0, 6),
    k("7", "7", 3, 6, 6),
    k("8", "8", 3, 12, 6),
    k("9", "9", 3, 18, 6),
    k("divide", "÷", 3, 24, 6),
    k("down", "▼", 4, 0, 6),
    k("4", "4", 4, 6, 6),
    k("5", "5", 4, 12, 6),
    k("6", "6", 4, 18, 6),
    k("multiply", "×", 4, 24, 6),
    k("shift", "⇧", 5, 0, 6),
    k("1", "1", 5, 6, 6),
    k("2", "2", 5, 12, 6),
    k("3", "3", 5, 18, 6),
    k("minus", "−", 5, 24, 6),
    k("on", "CLR", 6, 0, 6),
    k("0", "0", 6, 6, 6),
    k("point", ".", 6, 12, 6),
    k("equals", "=", 6, 18, 6),
    k("plus", "+", 6, 24, 6),
];

/// The 28S keyboard: the left (letter) half in rows 0-5, the right half
/// below it in rows 6-12, its menu keys first, named by the cursor menu
/// printed above them.
const HP28: [KeySpec; 72] = [
    k("lettera", "A", 0, 0, 5),
    k("letterb", "B", 0, 5, 5),
    k("letterc", "C", 0, 10, 5),
    k("letterd", "D", 0, 15, 5),
    k("lettere", "E", 0, 20, 5),
    k("letterf", "F", 0, 25, 5),
    k("letterg", "G", 1, 0, 5),
    k("letterh", "H", 1, 5, 5),
    k("letteri", "I", 1, 10, 5),
    k("letterj", "J", 1, 15, 5),
    k("letterk", "K", 1, 20, 5),
    k("letterl", "L", 1, 25, 5),
    k("letterm", "M", 2, 0, 5),
    k("lettern", "N", 2, 5, 5),
    k("lettero", "O", 2, 10, 5),
    k("letterp", "P", 2, 15, 5),
    k("letterq", "Q", 2, 20, 5),
    k("letterr", "R", 2, 25, 5),
    k("letters", "S", 3, 0, 5),
    k("lettert", "T", 3, 5, 5),
    k("letteru", "U", 3, 10, 5),
    k("letterv", "V", 3, 15, 5),
    k("letterw", "W", 3, 20, 5),
    k("letterx", "X", 3, 25, 5),
    k("lettery", "Y", 4, 0, 5),
    k("letterz", "Z", 4, 5, 5),
    k("hash", "#", 4, 10, 5),
    k("lbrace", "{ }", 4, 15, 5),
    k("lbracket", "[ ]", 4, 20, 5),
    k("lparen", "( )", 4, 25, 5),
    k("space", "SPACE", 5, 0, 10),
    k("program", "« »", 5, 10, 5),
    k("equals", "=", 5, 15, 5),
    k("lc", "LC", 5, 20, 5),
    k("alpha", "α", 5, 25, 5),
    k("a", "INS", 6, 0, 5),
    k("b", "DEL", 6, 5, 5),
    k("c", "▲", 6, 10, 5),
    k("d", "▼", 6, 15, 5),
    k("e", "◀", 6, 20, 5),
    k("f", "▶", 6, 25, 5),
    k("shift", "⇧", 7, 0, 5),
    k("cursor", "⇕", 7, 5, 5),
    k("trig", "TRIG", 7, 10, 5),
    k("solv", "SOLV", 7, 15, 5),
    k("user", "USER", 7, 20, 5),
    k("nxt", "NEXT", 7, 25, 5),
    k("enter", "ENTER", 8, 0, 10),
    k("neg", "CHS", 8, 10, 5),
    k("eex", "EEX", 8, 15, 5),
    k("drop", "DROP", 8, 20, 5),
    k("backspace", "←", 8, 25, 5),
    k("quote", "'", 9, 0, 6),
    k("7", "7", 9, 6, 6),
    k("8", "8", 9, 12, 6),
    k("9", "9", 9, 18, 6),
    k("divide", "÷", 9, 24, 6),
    k("sto", "STO", 10, 0, 6),
    k("4", "4", 10, 6, 6),
    k("5", "5", 10, 12, 6),
    k("6", "6", 10, 18, 6),
    k("multiply", "×", 10, 24, 6),
    k("eval", "EVAL", 11, 0, 6),
    k("1", "1", 11, 6, 6),
    k("2", "2", 11, 12, 6),
    k("3", "3", 11, 18, 6),
    k("minus", "−", 11, 24, 6),
    k("on", "ON", 12, 0, 6),
    k("0", "0", 12, 6, 6),
    k("point", ".", 12, 12, 6),
    k("comma", ",", 12, 18, 6),
    k("plus", "+", 12, 24, 6),
];

/// The 19BII (wiki: hardware/hp19bii "Keyboard"): the letter half's six
/// rows above the display half's seven, as the page stacks them.
const HP19: [KeySpec; 72] = [
    k("lettera", "A", 0, 0, 5),
    k("letterb", "B", 0, 5, 5),
    k("letterc", "C", 0, 10, 5),
    k("letterd", "D", 0, 15, 5),
    k("lettere", "E", 0, 20, 5),
    k("letterf", "F", 0, 25, 5),
    k("letterg", "G", 1, 0, 5),
    k("letterh", "H", 1, 5, 5),
    k("letteri", "I", 1, 10, 5),
    k("letterj", "J", 1, 15, 5),
    k("letterk", "K", 1, 20, 5),
    k("letterl", "L", 1, 25, 5),
    k("letterm", "M", 2, 0, 5),
    k("lettern", "N", 2, 5, 5),
    k("lettero", "O", 2, 10, 5),
    k("letterp", "P", 2, 15, 5),
    k("letterq", "Q", 2, 20, 5),
    k("letterr", "R", 2, 25, 5),
    k("letters", "S", 3, 0, 5),
    k("lettert", "T", 3, 5, 5),
    k("letteru", "U", 3, 10, 5),
    k("letterv", "V", 3, 15, 5),
    k("letterw", "W", 3, 20, 5),
    k("letterx", "X", 3, 25, 5),
    k("lettery", "Y", 4, 0, 5),
    k("letterz", "Z", 4, 5, 5),
    k("question", "?", 4, 10, 5),
    k("dollar", "$", 4, 15, 5),
    k("hash", "#", 4, 20, 5),
    k("colon", ":", 4, 25, 5),
    k("space", "SPACE", 5, 0, 10),
    k("ins", "INS", 5, 10, 5),
    k("del", "DEL", 5, 15, 5),
    k("left", "◀", 5, 20, 5),
    k("right", "▶", 5, 25, 5),
    k("a", "", 6, 0, 5),
    k("b", "", 6, 5, 5),
    k("c", "", 6, 10, 5),
    k("d", "", 6, 15, 5),
    k("e", "", 6, 20, 5),
    k("f", "", 6, 25, 5),
    k("shift", "⇧", 7, 0, 5),
    k("sto", "STO", 7, 5, 5),
    k("rcl", "RCL", 7, 10, 5),
    k("dsp", "DISP", 7, 15, 5),
    k("prt", "PRNT", 7, 20, 5),
    k("exit", "EXIT", 7, 25, 5),
    k("input", "INPUT", 8, 0, 10),
    k("neg", "+/−", 8, 10, 5),
    k("lparen", "(", 8, 15, 5),
    k("rparen", ")", 8, 20, 5),
    k("backspace", "←", 8, 25, 5),
    k("up", "↑", 9, 0, 6),
    k("7", "7", 9, 6, 6),
    k("8", "8", 9, 12, 6),
    k("9", "9", 9, 18, 6),
    k("divide", "÷", 9, 24, 6),
    k("down", "↓", 10, 0, 6),
    k("4", "4", 10, 6, 6),
    k("5", "5", 10, 12, 6),
    k("6", "6", 10, 18, 6),
    k("multiply", "×", 10, 24, 6),
    k("percent", "%", 11, 0, 6),
    k("1", "1", 11, 6, 6),
    k("2", "2", 11, 12, 6),
    k("3", "3", 11, 18, 6),
    k("minus", "−", 11, 24, 6),
    k("on", "ON", 12, 0, 6),
    k("0", "0", 12, 6, 6),
    k("point", ".", 12, 12, 6),
    k("equals", "=", 12, 18, 6),
    k("plus", "+", 12, 24, 6),
];

/// The drawn keyboard of `model`.
pub fn layout(model: Model) -> &'static [KeySpec] {
    match model {
        Model::Hp48sx | Model::Hp48gx => &HP48,
        Model::Hp38g => &HP38,
        Model::Hp49g => &HP49,
        Model::Hp39g | Model::Hp40g => &HP39,
        Model::Hp42s => &HP42,
        Model::Hp27s => &HP27,
        Model::Hp17bii | Model::Hp17b => &HP17,
        Model::Hp28s => &HP28,
        Model::Hp19bii => &HP19,
    }
}

/// The key a [`KeySpec`] presses, if its name is known.
pub fn key_of(spec: &KeySpec) -> Option<Key> {
    Key::from_name(spec.name)
}

/// The letter ALPHA types with key `name` on `model`, where the drawn
/// keyboard shows it: the 39G and 40G, whose keys carry no letters in their
/// labels. Observed by booting the 39G ROM (A-D on VARS MATH d/dx X,T,θ,
/// then rows of five down to X-Z on 1 2 3, space on plus; wiki:
/// hardware/hp39g-40g "Alpha letters"). `None` for other keys and models.
pub fn alpha_letter(model: Model, name: &str) -> Option<&'static str> {
    if !matches!(model, Model::Hp39g | Model::Hp40g) {
        return None;
    }
    const LETTERS: [(&str, &str); 27] = [
        ("vars", "A"),
        ("math", "B"),
        ("ddx", "C"),
        ("xt", "D"),
        ("sin", "E"),
        ("cos", "F"),
        ("tan", "G"),
        ("ln", "H"),
        ("log", "I"),
        ("square", "J"),
        ("power", "K"),
        ("lparen", "L"),
        ("rparen", "M"),
        ("divide", "N"),
        ("comma", "O"),
        ("7", "P"),
        ("8", "Q"),
        ("9", "R"),
        ("multiply", "S"),
        ("4", "T"),
        ("5", "U"),
        ("6", "V"),
        ("minus", "W"),
        ("1", "X"),
        ("2", "Y"),
        ("3", "Z"),
        ("plus", "␣"),
    ];
    LETTERS.iter().find(|(n, _)| *n == name).map(|&(_, l)| l)
}

/// One key of [`Grid`]: a [`KeySpec`] and the alpha letter drawn on it.
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
pub struct GridKey {
    /// Script name.
    pub name: &'static str,
    /// Text on the button.
    pub label: &'static str,
    /// Row, 0 at the top.
    pub row: u8,
    /// Left edge in grid units.
    pub x: u8,
    /// Width in grid units.
    pub w: u8,
    /// The letter ALPHA types with it, where the drawn keyboard shows it
    /// ([`alpha_letter`]); absent from the JSON otherwise.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub alpha: Option<&'static str>,
}

/// The drawn keyboard of a model for the plain button grid. Serializes as
/// `{"columns":30,"rows":N,"keys":[{"name","label","row","x","w",
/// "alpha"?},...]}`.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
pub struct Grid {
    /// Columns per row: [`GRID_COLUMNS`].
    pub columns: u8,
    /// Rows.
    pub rows: u8,
    /// The keys.
    pub keys: Vec<GridKey>,
}

/// The layout of `model` as a [`Grid`].
pub fn grid(model: Model) -> Grid {
    let keys = layout(model);
    Grid {
        columns: GRID_COLUMNS,
        rows: keys.iter().map(|k| k.row).max().map_or(0, |r| r + 1),
        keys: keys
            .iter()
            .map(|k| GridKey {
                name: k.name,
                label: k.label,
                row: k.row,
                x: k.x,
                w: k.w,
                alpha: alpha_letter(model, k.name),
            })
            .collect(),
    }
}

