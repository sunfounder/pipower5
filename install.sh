#!/usr/bin/env bash
# PiPower 5 installer.
#
# Thin wrapper around the pironman5 installer: it forwards --variant pipower5,
# so everything the user sees is branded PiPower 5 (pipower5.service,
# /opt/pipower5, the pipower5 command, the PiPower 5 dashboard).
#
#   curl -sSL https://raw.githubusercontent.com/sunfounder/pipower5/v2/install.sh | sudo bash
#   ... | sudo bash -s -- --cn
#   ... | sudo bash -s -- --pipower5-branch v2

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run with sudo: curl -sSL <installer-url> | sudo bash"
    exit 1
fi

PIRONMAN5_BRANCH="${PIRONMAN5_BRANCH:-v1}"
export PIRONMAN5_BRANCH
PIPOWER5_BRANCH="${PIPOWER5_BRANCH:-v2}"

USE_CN=false
for arg in "$@"; do
    case "$arg" in
        --cn) USE_CN=true ;;
        -h|--help)
            sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
    esac
done

if [ "$USE_CN" = true ]; then
    INSTALLER_URL="https://gitee.com/sunfounder/pironman5/raw/${PIRONMAN5_BRANCH}/install.sh"
else
    INSTALLER_URL="https://raw.githubusercontent.com/sunfounder/pironman5/${PIRONMAN5_BRANCH}/install.sh"
fi

ARGS=(--variant pipower5 --pipower5-branch "$PIPOWER5_BRANCH" --pironman5-branch "$PIRONMAN5_BRANCH")
ARGS+=("$@")

echo "PiPower 5 installer"
echo "  driver/CLI branch: $PIPOWER5_BRANCH"
echo "  installer source : $INSTALLER_URL"
echo ""

curl -fsSL "$INSTALLER_URL" | bash -s -- "${ARGS[@]}"
