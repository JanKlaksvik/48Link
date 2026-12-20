# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Editor styles for the documented HP 48G/GX User RPL vocabulary."""
from dataclasses import dataclass
from types import MappingProxyType

from command_reference import entries
from rpl_charset import decode_spelling, escape_character


@dataclass(frozen=True)
class Command:
    spelling: str
    category: str


# Preserve the firmware spelling, including punctuation and case. This is a
# working vocabulary for the editor; programs may also use names from libraries.
_GROUPS = {
    "program": "« »",
    "local": "→",
    "control": "IF THEN ELSE END IFERR CASE IFT IFTE EVAL HALT CONT DOERR",
    "loop": "START FOR NEXT STEP WHILE REPEAT DO UNTIL",
    "math": ("ABS SIGN NEG SQ √ INV SIN COS TAN ASIN ACOS ATAN "
             "SINH COSH TANH ASINH ACOSH ATANH EXP LN LOG ALOG FLOOR CEIL IP FP MOD "
             "MIN MAX RAND RND FACT TRNC π →NUM D→R R→D B→R R→B"),
    "stack": "DUP DUP2 DUPN DROP DROP2 DROPN SWAP OVER ROT PICK ROLL ROLLD DEPTH CLEAR →LIST LIST→ OBJ→",
    "flag": "SF CF FS? FC? FS?C FC?C RCLF STOF",
    "directory": "HOME UPDIR PATH CRDIR PGDIR VARS TVARS ORDER STO RCL PURGE",
    "io": ("INPUT PROMPT KEY DISP BEEP FREEZE CHOOSE MSGBOX CLLCD "
           "OPENIO CLOSEIO XMIT SRECV BUFLEN STIME SBRK TRANSIO SEND KGET RECV SERVER FINISH"),
    "object": "SIZE TYPE →STR STR→ GET PUT CHR NUM →TAG DTAG",
    "operator": "+ - * / ^ = == < > ≤ ≥ ≠ AND OR XOR NOT SAME",
}

# Original style assignments are kept for editor compatibility. The offline
# reference determines membership and supplies the categories of new entries.
_styles = {word: kind for kind, group in _GROUPS.items() for word in group.split()}
_by_category = {
    "Arithmetic": "math", "Mathematics": "math", "Trigonometry": "math",
    "Stack manipulation": "stack", "Programming": "control", "Conditional structures": "control",
    "Loops": "loop", "Flags": "flag", "Variables": "directory", "Directories": "directory",
    "Lists": "object", "Arrays and matrices": "object", "Strings": "object",
    "Statistics": "math", "Units": "object", "Input/output": "io", "Graphics": "io",
    "System commands": "control",
}
COMMANDS = tuple(Command(entry.name, _styles.get(entry.name, _by_category[entry.category]))
                 for entry in entries())
NATIVE_CATEGORIES = MappingProxyType({command.spelling: command.category for command in COMMANDS})
_MAX_TRANSFER_LENGTH = 4 * max(map(len, NATIVE_CATEGORIES))


def command_category(spelling):
    if len(spelling) > _MAX_TRANSFER_LENGTH:
        return None
    return NATIVE_CATEGORIES.get(decode_spelling(spelling))
