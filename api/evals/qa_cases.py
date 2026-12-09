"""Fifty questions about one pinned repository, with known answers, for measuring Q&A.

The repository is pallets/click at 8.5.1: real, well-known Python code of moderate size, pinned
to a commit so the answers never drift.

Each case lists:
- `paths`: the files that hold the answer. Retrieval finds the answer when a chunk from one of
  these files is among the results.
- `facts`: regular expressions (case-insensitive) that a correct answer matches. Every pattern
  must match; alternatives go inside one pattern with `|`.

The answers were checked against the source at that commit.
"""

from dataclasses import dataclass

REPO = "pallets/click"
REF = "8.5.1"
COMMIT = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"


@dataclass(frozen=True)
class QACase:
    question: str
    paths: tuple[str, ...]
    facts: tuple[str, ...]


CORE = "src/click/core.py"
TYPES = "src/click/types.py"
TERMUI = "src/click/termui.py"
TERMUI_IMPL = "src/click/_termui_impl.py"
UTILS = "src/click/utils.py"
DECORATORS = "src/click/decorators.py"
EXCEPTIONS = "src/click/exceptions.py"
COMPLETION = "src/click/shell_completion.py"
TESTING = "src/click/testing.py"
FORMATTING = "src/click/formatting.py"
COMPAT = "src/click/_compat.py"
GLOBALS = "src/click/globals.py"

CASES = [
    # Errors and exit codes
    QACase("What exit code does a ClickException use?", (EXCEPTIONS,), (r"\b1\b",)),
    QACase("What exit code does a UsageError produce?", (EXCEPTIONS,), (r"\b2\b",)),
    QACase(
        "What message is printed when the user aborts a command, for example with Ctrl+C?",
        (CORE,),
        (r"aborted!",),
    ),
    QACase(
        "Which exception is raised when a required parameter is missing?",
        (EXCEPTIONS, CORE),
        (r"missingparameter",),
    ),
    QACase(
        "How does Click suggest a similar option name when the user mistypes an option?",
        (EXCEPTIONS,),
        (r"get_close_matches|difflib",),
    ),
    QACase(
        "How does NoSuchCommand suggest commands with a similar name?",
        (EXCEPTIONS,),
        (r"get_close_matches|difflib|did you mean",),
    ),
    QACase("What does Context.fail raise?", (CORE,), (r"usageerror",)),
    QACase(
        "What happens if get_current_context is called when no context is active?",
        (GLOBALS,),
        (r"runtimeerror", r"no active click context"),
    ),
    # Commands, groups and context
    QACase("Which option names show the help page by default?", (CORE,), (r"--help",)),
    QACase(
        "How long can the automatically generated short help text for a command be?",
        (UTILS, CORE),
        (r"\b45\b",),
    ),
    QACase(
        "What does no_args_is_help do on a command?",
        (CORE,),
        (r"help",),
    ),
    QACase(
        "How does a Group find a subcommand from the name typed on the command line?",
        (CORE,),
        (r"resolve_command|get_command",),
    ),
    QACase(
        "What does chain=True change about how a group runs its subcommands?",
        (CORE,),
        (r"chain", r"multiple|several|more than one|one after another|sequence"),
    ),
    QACase(
        "How does Command.main behave in standalone mode?",
        (CORE,),
        (r"standalone_mode|standalone mode", r"exit"),
    ),
    QACase(
        "What are the possible sources of a parameter's value in ParameterSource?",
        (CORE,),
        (r"commandline|command line", r"environment", r"default_map|default map"),
    ),
    QACase(
        "How does Context.lookup_default use the default_map?",
        (CORE,),
        (r"default_map",),
    ),
    QACase(
        "How does Context.ensure_object work?",
        (CORE,),
        (r"find_object|creat|instantiat",),
    ),
    QACase(
        "How can I run cleanup code when a Click context is closed?",
        (CORE,),
        (r"call_on_close|with_resource|close",),
    ),
    QACase(
        "What does auto_envvar_prefix do?",
        (CORE,),
        (r"environment variable|envvar|env var",),
    ),
    QACase(
        "How do I find out where a parameter's value came from, e.g. its default?",
        (CORE,),
        (r"get_parameter_source|parametersource",),
    ),
    QACase(
        "How does Context.invoke differ from Context.forward?",
        (CORE,),
        (r"forward", r"invoke"),
    ),
    # Decorators
    QACase(
        "What does make_pass_decorator create, and how does it find the object?",
        (DECORATORS,),
        (r"decorator", r"find_object|ensure_object"),
    ),
    QACase(
        "Which defaults does password_option set?",
        (DECORATORS,),
        (r"hide_input|hidden", r"confirmation_prompt|confirm"),
    ),
    QACase(
        "What is the default message printed by version_option?",
        (DECORATORS,),
        (r"version %\(version\)s|%\(prog\)s",),
    ),
    QACase(
        "How does confirmation_option ask the user before running a command?",
        (DECORATORS,),
        (r"confirm|prompt",),
    ),
    # Parameter types
    QACase(
        "Which strings does the boolean parameter type accept as true?",
        (TYPES,),
        (r"\byes\b|\btrue\b", r"\bon\b|\b1\b|\by\b"),
    ),
    QACase(
        "Which date formats does the DateTime type accept by default?",
        (TYPES,),
        (r"%y-%m-%d",),
    ),
    QACase(
        "What does clamp=True do on IntRange?",
        (TYPES,),
        (r"clamp", r"min|max|bound|range|limit"),
    ),
    QACase(
        "How do I make a Choice parameter ignore case?",
        (TYPES,),
        (r"case_sensitive",),
    ),
    QACase(
        "When does the File parameter type open a file lazily?",
        (TYPES,),
        (r"lazy|lazily",),
    ),
    QACase(
        "How does writing a file atomically work with click.File?",
        (TYPES, COMPAT),
        (r"temp|atomic",),
    ),
    QACase(
        "What does allow_dash do on the Path parameter type?",
        (TYPES,),
        (r"stdin|stdout|standard (input|output)|dash",),
    ),
    QACase(
        "Which parameter type converts a value to a UUID?",
        (TYPES,),
        (r"uuid",),
    ),
    # Terminal UI
    QACase(
        "How does confirm show the default answer in the prompt?",
        (TERMUI,),
        (r"y/n",),
    ),
    QACase(
        "What character does progressbar use for the filled part of the bar by default?",
        (TERMUI, TERMUI_IMPL),
        (r"#",),
    ),
    QACase(
        "How does click.edit choose which editor to open?",
        (TERMUI_IMPL, TERMUI),
        (r"visual|editor",),
    ),
    QACase(
        "Which pager program does echo_via_pager use if PAGER is not set?",
        (TERMUI_IMPL, TERMUI),
        (r"\bless\b|\bmore\b",),
    ),
    QACase(
        "How does click.style build colored text?",
        (TERMUI,),
        (r"ansi|\\x1b|\\033|escape",),
    ),
    QACase(
        "How does click.unstyle remove styling from text?",
        (TERMUI, COMPAT),
        (r"strip_ansi|ansi",),
    ),
    QACase(
        "What does click.launch do when locate=True?",
        (TERMUI, TERMUI_IMPL),
        (r"file manager|explorer|finder|folder|locate",),
    ),
    QACase(
        "How does click.getchar read a single key press?",
        (TERMUI, TERMUI_IMPL),
        (r"getch|raw|tty|terminal",),
    ),
    # Output, files and helpers
    QACase(
        "How does click.echo decide whether to strip colors from the output?",
        (UTILS, COMPAT),
        (r"should_strip_ansi|isatty|tty|terminal",),
    ),
    QACase(
        "Where does get_app_dir put the config folder on Windows?",
        (UTILS,),
        (r"appdata",),
    ),
    QACase(
        "Where does get_app_dir put the config folder on Linux?",
        (UTILS,),
        (r"xdg_config_home|\.config",),
    ),
    QACase(
        "How does Click detect the program name when it is run with python -m?",
        (UTILS,),
        (r"-m|__main__|python",),
    ),
    QACase(
        "What is the default maximum width of the help output?",
        (FORMATTING, CORE),
        (r"\b80\b",),
    ),
    # Shell completion and testing
    QACase(
        "Which environment variable triggers shell completion for a program?",
        (CORE, COMPLETION),
        (r"_complete",),
    ),
    QACase(
        "Which shells does Click's shell completion support?",
        (COMPLETION,),
        (r"bash", r"zsh", r"fish"),
    ),
    QACase(
        "How do I add shell completion support for a new shell?",
        (COMPLETION,),
        (r"add_completion_class|shellcomplete",),
    ),
    QACase(
        "Does CliRunner.invoke catch exceptions by default, and what does the Result contain?",
        (TESTING,),
        (r"catch_exceptions", r"exit_code|output"),
    ),
]

assert len(CASES) == 50, len(CASES)
