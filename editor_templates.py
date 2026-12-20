# SPDX-License-Identifier: GPL-3.0-only
# Project contributions are licensed as described in COPYRIGHT.md.
"""Starter programs and toolbar symbols for the HP 48GX T(3) editor."""
from dataclasses import dataclass

from core import HEADER
from i18n import translate


@dataclass(frozen=True)
class Template:
    key: str
    title: str
    source: str
    hint: str


def source(body):
    return HEADER + "\n«\n" + body + "»\n"


def templates():
    """Translate labels on demand, leaving program text independent of locale."""
    return (
        Template("empty", translate("EditorTemplates", "Empty program"), source("  \n"),
                 translate("EditorTemplates", "Start with an empty program. It leaves the stack unchanged.")),
        Template("arithmetic", translate("EditorTemplates", "Arithmetic calculation"), source("  + 2 /\n"),
                 translate("EditorTemplates", "Enter two numbers to find their average. Try 2 and 4 to get 3.")),
        Template("locals", translate("EditorTemplates", "Local variables"),
                 source("  → width height\n  «\n    width height *\n  »\n"),
                 translate("EditorTemplates", "Enter a width and a height to find the area. Try 3 and 4 to get 12.")),
        Template("if", translate("EditorTemplates", "IF THEN ELSE END"),
                 source("  IF 0 ≥ THEN\n    1\n  ELSE\n    0\n  END\n"),
                 translate("EditorTemplates", "Enter a number. The program returns 1 if it is nonnegative and 0 otherwise.")),
        Template("for", translate("EditorTemplates", "FOR NEXT"),
                 source("  0\n  1 5 FOR i\n    i +\n  NEXT\n"),
                 translate("EditorTemplates", "Add the integers from 1 through 5. No input is needed. The result is 15.")),
        Template("while", translate("EditorTemplates", "WHILE REPEAT END"),
                 source("  0\n  WHILE DUP 3 < REPEAT\n    1 +\n  END\n"),
                 translate("EditorTemplates", "Count from 0 to 3, testing before each increment. No input is needed.")),
        Template("do", translate("EditorTemplates", "DO UNTIL END"),
                 source("  0\n  DO\n    2 +\n  UNTIL DUP 6 ≥\n  END\n"),
                 translate("EditorTemplates", "Count by twos to 6, testing after each increment. No input is needed.")),
    )


@dataclass(frozen=True)
class Symbol:
    label: str
    text: str
    hint: str


def symbols():
    return (
        Symbol("«", "«", translate("EditorSymbols", "Begin program")),
        Symbol("»", "»", translate("EditorSymbols", "End program")),
        Symbol("→", "→", translate("EditorSymbols", "Bind local variables")),
        Symbol("√", "√", translate("EditorSymbols", "Square root")),
        Symbol("≤", "≤", translate("EditorSymbols", "Less than or equal")),
        Symbol("≥", "≥", translate("EditorSymbols", "Greater than or equal")),
        Symbol("≠", "≠", translate("EditorSymbols", "Not equal")),
        Symbol("π", "π", translate("EditorSymbols", "Pi")),
    )
