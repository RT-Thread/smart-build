"""Case catalogue mirrors the approved scope; missing implementations fail closed."""

from dataclasses import dataclass
from typing import Callable


@dataclass
class Case:
    id: str
    priority: str
    title: str
    execute: Callable | None = None


TITLES = {
    "TM": ["default lifecycle", "eight windows", "keyboard window switching", "mouse window switching",
           "eight panes", "keyboard pane routing", "mouse pane routing", "mouse border resize",
           "layouts zoom and move", "wheel history", "mouse modes", "keyboard copy buffer",
           "output responsiveness", "detach eight panes", "object termination", "terminal resize chain",
           "foreground signal isolation", "resource exhaustion recovery"],
    "MC": ["default dual panels", "independent panel navigation", "large directory navigation",
           "mouse files menus and function bar", "listing formats", "sorting", "filter search and history",
           "panel layouts", "quick view info and tree", "copy overwrite and cancel", "move mkdir and delete",
           "links and special filenames", "viewer and internal editor", "find compare and refresh",
           "dialogs help redraw and TTY", "resize with dialogs", "file operation errors", "subshell modes",
           "archive VFS", "Unicode panel display"],
    "ED": ["new save and reopen", "insert delete positions", "navigation and goto", "join split and overwrite",
           "undo and redo", "selection copy cut and paste", "rectangular blocks", "text search modes",
           "regex and replace", "save as overwrite and modes", "save discard and cancel exit",
           "line endings and whitespace", "display and indentation options", "C source editing",
           "language syntax", "long line editing", "large file editing", "mouse editor routing",
           "Unicode and invalid bytes", "paste protocols", "bookmarks completion and macros",
           "multiple editor buffers", "resize and redraw", "save failures and recovery", "link save semantics",
           "external optional integrations"],
    "IN": ["nested application lifecycle", "mixed eight pane routing", "nested panel focus", "wheel layers",
           "selection versus border drag", "nested function keys", "unsaved zoom and layout",
           "unsaved detach attach", "dialogs focus and resize", "parallel file isolation",
           "twenty nested lifecycle rounds", "foreground termination isolation"],
    "ST": ["hundred focus switches", "fifty lifecycle rounds", "ten minute interactive output",
           "resize and border stress", "thirty minute seeded actions", "rates and bounded failures"],
}
P0 = {
    "TM": {1, 2, 3, 4, 5, 6, 7, 8, 10, 14},
    "MC": {1, 2, 3, 4, 10, 11, 13},
    "ED": {1, 2, 3, 4, 5, 6, 8, 10, 11, 14},
    "IN": {1, 2, 3, 4, 6, 7, 8}, "ST": set(),
}
P2 = {"TM": {18}, "MC": {18, 19}, "ED": {26}, "IN": set(), "ST": {5, 6}}
CASES = {
    f"{group}-{number:02d}": Case(f"{group}-{number:02d}",
        "P0" if number in P0[group] else "P2" if number in P2[group] else "P1", title)
    for group, titles in TITLES.items() for number, title in enumerate(titles, 1)
}


def case(identifier):
    def register(function):
        entry = CASES[identifier]
        if entry.execute is not None:
            raise ValueError(f"duplicate case {identifier}")
        entry.execute = function
        return function
    return register
