#!/bin/bash
set -euo pipefail
umask 077

release_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$release_dir"
test -f runtime.env
test -f rds-ca-bundle.pem
test -f images.tar.gz
sha256sum -c images.sha256
gzip -dc images.tar.gz | docker image load
chmod 0644 rds-ca-bundle.pem
chmod 0600 runtime.env
docker compose --env-file runtime.env -f compose.aws.yml config --quiet

install -d -m 0700 /opt/vidsearch
ln -sfn "$release_dir" /opt/vidsearch/current
cat > /etc/systemd/system/vidsearch.service <<'UNIT'
[Unit]
Description=VidSearch API, web and SQS Worker
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/vidsearch/current
ExecStart=/usr/bin/docker compose --env-file runtime.env -f compose.aws.yml up -d --wait --wait-timeout 240
ExecStop=/usr/bin/docker compose --env-file runtime.env -f compose.aws.yml stop
TimeoutStartSec=300
TimeoutStopSec=90

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable vidsearch.service
systemctl restart vidsearch.service
rm -f images.tar.gz
docker compose --env-file runtime.env -f compose.aws.yml ps --format json
