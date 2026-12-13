# Bash-it configuration
# Loaded early to set up prompt, aliases, and completions

BASH_IT="${XDG_DATA_HOME:-$HOME/.local/share}/bash-it"

if [ -d "$BASH_IT" ]; then
    export BASH_IT
    export BASH_IT_THEME='robbyrussell'

    # Enable git plugin and completion.
    # shellcheck disable=SC2034  # read by bash_it.sh, sourced just below
    SCM_CHECK=true

    # Ubuntu's /etc/profile.d/vte-2.91.sh (any VTE terminal, e.g. Ptyxis)
    # ends PS0 with a raw ESC-backslash string terminator. On bash 5.3+ the
    # bash-preexec that bash-it vendors appends a '${ ...; }' funsub to PS0;
    # the stray backslash turns its '$' into the '\$' prompt escape, so the
    # preexec hook never runs and its source is printed before every
    # command. Spelling it '\e\\' does not help: prompt decoding yields the
    # same backslash before expansion. Terminate the OSC with BEL instead,
    # the xterm alternative that VTE also accepts, which has no backslash.
    if [[ "${PS0:-}" == *$'\e\\'* ]]; then
        PS0=${PS0//$'\e\\'/$'\a'}
    fi

    # shellcheck disable=SC1091  # bash-it is installed at runtime, outside this repo
    source "${BASH_IT}/bash_it.sh"
fi
