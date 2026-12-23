#!/usr/bin/env bash
set +x
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077

docker compose version >/dev/null
if [[ ! -e bot_token ]]; then
    read -rsp 'BotFather Token（输入隐藏） ' token
    printf '\n'
    if [[ ! $token =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]]; then
        echo 'Token 格式有误。' >&2
        exit 1
    fi
    tmp=$(mktemp ./.bot_token.XXXXXXXX)
    trap 'rm -f -- "$tmp"' EXIT
    printf '%s\n' "$token" > "$tmp"
    unset token
    chmod 400 "$tmp"
    if (( EUID == 0 )); then
        chown 10001:10001 "$tmp"
    else
        sudo chown 10001:10001 "$tmp"
    fi
    mv -n -- "$tmp" bot_token
fi

docker compose up -d --build
