"""What `hz setup` and `hz join` say about themselves: the help of the commands and the word on privacy."""

HELP = (
    "Set up what is still missing, wizard style: every step not finished yet, in order; optional steps can be "
    "skipped, and a run continues where the last one stopped. A step's missing tools are installed first, after "
    "you agree. With MODULE, set up only that module."
)
MODULE_HELP = "Set up only this module, by qualified name (`hz setup clock`); every module when left out."
PRIVACY = (
    "hz keeps your profile and answers on this machine, readable by you alone; your Heinzels' jobs tell your name to "
    "your AI. Joining a team puts your handle, GitHub login and role in its roster; your name and email stay off "
    "every repository, and hz records nothing about how much you do."
)
RESTART_HELP = "Forget which steps finished and go through every one again."
ANSWERS_HELP = (
    'Answer in advance from a TOML file with a table per module, e.g. `role = "engineer"` in the org table; runs '
    "without a terminal, for coding agents and teams. Never put secrets in it."
)
PRINT_ANSWERS_HELP = "Print the answers of the steps that finished as an answers file, and run nothing."
JSON_HELP = "Print the outcome of every step as JSON on stdout; questions, if any, go to stderr."
