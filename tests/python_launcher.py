"""The first lines of a generated Python fixture, run on this interpreter.

Test fixtures are executable Python scripts the code under test starts by
path. `#!/usr/bin/env python3` would run them on whichever python3 comes
first on PATH, and `#!<sys.executable>` breaks when that path holds a space,
because the kernel splits a shebang line at its first space. So the fixture
starts under /bin/sh, whose second line execs this interpreter on the script
with its arguments. Python reads that same line as adjacent string literals,
a statement with no effect, and runs the rest of the script.
"""

from __future__ import annotations

import sys


def launcher_for(interpreter: str) -> str:
    """Return fixture header lines that exec INTERPRETER on the fixture.

    The path is single-quoted for sh, which Python also reads as a sequence
    of string literals. A backslash or a line break could not survive both
    readings, so such a path is refused.
    """

    if any(character in interpreter for character in "\\\n\r\0"):
        raise ValueError(f"cannot launch fixtures through {interpreter!r}")
    quoted = "'" + interpreter.replace("'", "'\"'\"'") + "'"
    return f'#!/bin/sh\n"exec" {quoted} "$0" "$@"\n'


PYTHON_SHEBANG = launcher_for(sys.executable)
