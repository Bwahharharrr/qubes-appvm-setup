# An interactive Bash keeps job control, clipboard and voice handling intact.
[[ ! -r "$HOME/.bashrc" ]] || source "$HOME/.bashrc"
# Bash has not reached its first prompt yet. Put Codex in its own foreground group.
set -m
_qubes_start_codex() {
    local cli="$QVM_CODEX" chat="$QVM_CHAT"
    unset QVM_CODEX QVM_CHAT
    if [[ ! -x "$cli" ]]; then
        printf 'Codex unavailable. Run the setup check.\n'
        return
    fi
    case "$chat" in
        new) "$cli" ;;
        picker) "$cli" resume ;;
        *) "$cli" resume "$chat" ;;
    esac
}
_qubes_start_codex
unset -f _qubes_start_codex
