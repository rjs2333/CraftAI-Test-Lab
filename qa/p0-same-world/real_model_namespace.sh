#!/usr/bin/env bash
# Same keyless chroot mechanism as the verified .267 proof, adapted to this staged .268 layout.
set -euo pipefail
[[ $# == 10 && "$EUID" == 0 ]]
root=$1 work=$2 j21=$3 j25=$4 uid=$5 gid=$6 mode=$7 outside=$8 foreign=$9
shift 9
canary=$1
[[ "$uid" =~ ^[1-9][0-9]*$ && "$gid" =~ ^[0-9]+$ && "$foreign" =~ ^[1-9][0-9]*$ ]]
[[ "$mode" == preflight || "$mode" == game ]]
for path in "$root" "$work" "$j21" "$j25"; do
  [[ -d "$path" && "$path" == "$(realpath -e -- "$path")" && "$path" != / ]]
done
mount --make-rprivate /
mount --bind "$root" "$root"
mount -o remount,bind,ro,nosuid,nodev "$root"
ro() {
  mount --bind "$1" "$root/$2"
  mount -o remount,bind,ro,nosuid,nodev "$root/$2"
}
for d in null zero urandom; do
  mount --bind "/dev/$d" "$root/dev/$d"
done
mount -t proc -o ro,nodev,nosuid,noexec proc "$root/proc"
mount -t tmpfs -o mode=1777,nosuid,nodev,noexec,size=128m tmpfs "$root/dev/shm"
mount -t tmpfs -o mode=1777,nosuid,nodev,noexec,size=512m tmpfs "$root/tmp"
ro /usr usr
ro /etc/fonts etc/fonts
ro "$j21" jdk21
ro "$j25" jdk25
mount --bind "$work" "$root/work"
mount -o remount,bind,nosuid,nodev "$root/work"
cd "$root"
exec /usr/sbin/chroot . /usr/bin/setpriv --reuid "$uid" --regid "$gid" --clear-groups \
  --bounding-set=-all --inh-caps=-all --ambient-caps=-all --no-new-privs \
  /usr/bin/env -i PATH=/jdk21/bin:/usr/bin LANG=C.UTF-8 HOME=/work \
  /usr/bin/python3 -IB /work/isolated-entry.py "$mode" "$outside" "$foreign" "$canary"
