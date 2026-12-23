#!/bin/sh
# 仅用于下方 systemd 示例布局。短暂停服，备份失败也尝试恢复原有服务。
set -eu
exec 9>/run/devflow-backup.lock
flock -n 9 || exit 1
systemctl is-active --quiet devflow.service || exit 1
systemctl stop devflow.service
trap 'systemctl start devflow.service' EXIT
runuser -u devflow -- /usr/bin/python3 /home/devflow/kit/devflow.py backup
