"""Allow `python -m heinzel`, which is also how the installed `hz` starts."""

import gc

from heinzel._light_imports import load_lightly
from heinzel.heads.cli import main

if __name__ == "__main__":
    load_lightly()
    # What the start loaded stays until the process ends. Set aside, Python no longer searches it for garbage while a
    # command runs, nor once more at the end, which took a quarter of a short command's time.
    main(loaded=gc.freeze)
