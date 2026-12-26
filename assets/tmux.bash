# Only join from interactive local terminals outside tmux.
if [[ $- == *i* && -t 0 && -t 1 && -z ${TMUX:-} && ${TERM:-dumb} != dumb &&
      ! -v BASH_EXECUTION_STRING && -z ${QUBES_NO_TMUX:-} && -x "$HOME/.local/bin/qubes-workspace" ]]; then
    "$HOME/.local/bin/qubes-workspace"
fi
