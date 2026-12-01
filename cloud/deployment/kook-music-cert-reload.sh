#!/usr/bin/env bash
# The installed certificate is managed by Certbot. Never print or copy its key.
set -euo pipefail

exec 9>/run/lock/kook-music-cert-reload.lock
flock -w 90 9

domain=music.12306.gd.cn
container=kook-music-caddy
certificate=/opt/kook-web-music-caddy/certs/$domain/fullchain.pem
ports=(28443 {28470..28479})

openssl x509 -in "$certificate" -noout -checkend 0 >/dev/null
expected=$(openssl x509 -in "$certificate" -noout -serial)

served_serial() {
    local port=$1 chain
    chain=$(timeout 8 openssl s_client -connect "127.0.0.1:$port" \
        -servername "$domain" -showcerts </dev/null 2>/dev/null) || true
    printf '%s\n' "$chain" | openssl x509 -noout -serial 2>/dev/null
}

matches() {
    local port serial
    for port in "${ports[@]}"; do
        serial=$(served_serial "$port") || return 1
        [[ "$serial" == "$expected" ]] || return 1
    done
}

if ! matches; then
    # Both --config and SIGUSR1 are supported with Caddy's admin API disabled.
    docker exec "$container" caddy validate --config /etc/caddy/Caddyfile >/dev/null
    docker kill --signal=USR1 "$container" >/dev/null
    loaded=0
    for attempt in {1..10}; do
        sleep 1
        if matches; then loaded=1; break; fi
    done
    if [[ "$loaded" != 1 ]]; then
        echo 'Music TLS reload failed: served certificate differs from installed certificate' >&2
        exit 1
    fi
fi

for port in "${ports[@]}"; do
    # Accept a normal HTTP 404 on WSS-only ports; TLS must still validate.
    curl --silent --show-error --noproxy '*' --connect-timeout 3 --max-time 8 \
        --resolve "$domain:$port:127.0.0.1" "https://$domain:$port/" --output /dev/null
done
echo 'Music TLS certificate verified on HTTPS and all 10 WSS ports'
