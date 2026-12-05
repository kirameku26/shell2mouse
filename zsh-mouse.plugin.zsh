# Resolve the entry point before entering a function, where %N is its name.
if [[ -o interactive && ${_zsh_mouse_loaded:-0} != 1 ]]; then
    () {
        builtin emulate -L zsh
        builtin unsetopt aliases
        if [[ $ZSH_VERSION != (5.<9->|5.<9->.*|<6->.*) ]]; then
            builtin print -ru2 -- 'zsh-mouse: Zsh 5.9 or newer is required'
            return 1
        fi
        builtin zmodload zsh/datetime zsh/zle || return 1
        local directory=${1:A:h} part
        for part in config unicode cursor mouse native hooks; do
            builtin source "$directory/src/$part.zsh" || return
        done
        _zsh_mouse_setup || return
        typeset -gi _zsh_mouse_loaded=1
    } "${(%):-%N}"
fi
