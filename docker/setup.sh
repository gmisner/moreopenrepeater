#!/bin/sh
# The container install: from a fresh checkout to a dashboard you can sign in to (docs/docker.md, Install).
#
#   cd docker && ./setup.sh --callsign W1AW
#
# What it does, and only what is missing (run it again any time; it never changes a value you have set):
#   - writes .env, api.env, core.env (and allstar.env with --allstar) from the .example files, readable by you only
#   - seeds the saved configuration, which the core will not start without: a callsign, and the rest in the dashboard
#   - turns sign-in on with an admin password it generates and prints ONCE, then, and only then, publishes the
#     dashboard on every network interface, so it answers on localhost, on the Pi's LAN address and on its
#     Tailscale address. Without sign-in the dashboard is open and can key the transmitter, so it stays on the loopback.
#   - starts the containers and waits until they are healthy
#
#   --callsign CALL   the station's callsign (asked for if this is a first install and you are at a terminal)
#   --localhost       publish the dashboard on the loopback only (a reverse proxy or `tailscale serve` on this host)
#   --allstar         also set up and start the AllStarLink node container (its management secret is generated)
#   --import-allstar DIR  an AllStarLink node already on this machine: DIR is its /etc/asterisk. The AllStar page offers to bring
#                     the node over (it is shown first, and nothing is written until you confirm). Implies --allstar.
#   --dmr             also start the DMR bridge container (the network, DMR Id and password are set in the dashboard)
#   --time            also start the time container (chrony), which sets the Pi's clock from the NTP server picked in the dashboard.
#                     It is given one capability, CAP_SYS_TIME, which lets it change the HOST's clock (docs/docker.md, The time
#                     container). If this machine already runs its own time sync it says so and what to turn off: it changes nothing.
#   --udev            install the udev rule that gives the PTT interface a stable name (needs sudo)
#   --gpio            give the core the Pi's GPIO header (PTT or COS on a header pin, the monitor's squelch pin, a fan pin)
#   --serial DEVICE   give the core a serial adapter for PTT/COS on its RTS/DTR/CTS lines; repeat for more than one.
#                     Use a /dev/serial/by-id/ name: /dev/ttyUSBn numbers move when adapters are plugged in another order.
#   --link-radio ID   give the core the link radio's own USB interface (a second AIOC or CM108). ID is the serial number
#                     --list-interfaces shows, or port:1-1.3 for one with none.
#   --packet-radio ID the Winlink packet radio's own USB interface, if it is a CM108 or an AIOC (same ID as --link-radio). It
#                     is named /dev/moreopenrepeater-packet and kept out of the repeater's /dev/moreopenrepeater-ptt name, which
#                     it could otherwise take after a reboot or a replug. Needed for any second CM108 or AIOC, PTT used or not.
#   --split-repeater RX_ID TX_ID  give the primary repeater a separate receive and transmit interface (two AIOCs or CM108s), by
#                     the IDs --list-interfaces shows. Stop the core first and keep RF off the antennas while you check the wiring:
#                     it names them /dev/mor-repeater-rx and /dev/mor-repeater-tx and starts nothing. docs/docker.md has the steps.
#   --no-split-repeater  go back to one shared interface: removes those names and the overlay (the radios stay as they are).
#   --list-interfaces show the AIOC and CM108 interfaces plugged in, with the ID for each, and stop
#   --protect-sd      keep the log collector's history in memory (compose.protect-sd.yaml), so it does not write to the SD card
#   --no-protect-sd   turn that off again
#   --host-network    the old layout: the core and the dashboard on the host's network (compose.host-network.yaml)
#   --no-host-network turn that off again
#   --usb-speed       Raspberry Pi 3 Model B+ only: hold USB to full speed (dwc_otg.speed=1 in cmdline.txt, backed up first),
#                     which stops the AIOC's audio glitches under load. Needs sudo and a reboot, which it does not do.
#   --registry        use the project's prebuilt images (docs/docker.md, Prebuilt images) instead of building them here. Much faster on
#                     a Pi. Needs a GitHub clone of the project whose commit has published images.
#   --no-start        write the settings, start nothing
#
# Later updates are ./update.sh (pull, rebuild, restart).
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"
# shellcheck source=docker/images.sh
. "$HERE/images.sh"

CALLSIGN=""
REGISTRY=0
LOCALHOST=0
ALLSTAR=0
IMPORT_ALLSTAR=""
DMR=0
TIME=0
UDEV=0
USB_SPEED=0
GPIO=0
SERIALS=""
LINK_ID=""
PACKET_ID=""
SPLIT_RX_ID=""
SPLIT_TX_ID=""
NO_SPLIT=0
PROTECT_SD=""
HOST_NETWORK=""
LIST_INTERFACES=0
START=1
EXIT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --callsign) CALLSIGN="${2:-}"; shift ;;
    --localhost) LOCALHOST=1 ;;
    --allstar) ALLSTAR=1 ;;
    --import-allstar) IMPORT_ALLSTAR="${2:-}"; ALLSTAR=1; [ -n "$IMPORT_ALLSTAR" ] || { echo "setup: --import-allstar needs the folder, for example --import-allstar /etc/asterisk" >&2; exit 2; }; shift ;;
    --dmr) DMR=1 ;;
    --time) TIME=1 ;;
    --udev) UDEV=1 ;;
    --usb-speed) USB_SPEED=1 ;;
    --gpio) GPIO=1 ;;
    --serial) [ -n "${2:-}" ] || { echo "setup: --serial needs the device, for example --serial /dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A1B2C3-if00-port0" >&2; exit 2; }; SERIALS="$SERIALS $2"; shift ;;
    --link-radio) [ -n "${2:-}" ] || { echo "setup: --link-radio needs the interface's serial number (./setup.sh --list-interfaces shows it), or port:1-1.3" >&2; exit 2; }; LINK_ID="$2"; shift ;;
    --packet-radio) [ -n "${2:-}" ] || { echo "setup: --packet-radio needs the interface's serial number (./setup.sh --list-interfaces shows it), or port:1-1.3" >&2; exit 2; }; PACKET_ID="$2"; shift ;;
    --split-repeater) [ -n "${2:-}" ] && [ -n "${3:-}" ] || { echo "setup: --split-repeater needs RX_ID TX_ID" >&2; exit 2; }; SPLIT_RX_ID="$2"; SPLIT_TX_ID="$3"; shift 2 ;;
    --no-split-repeater) NO_SPLIT=1 ;;
    --protect-sd) PROTECT_SD=on ;;
    --no-protect-sd) PROTECT_SD=off ;;
    --host-network) HOST_NETWORK=on ;;
    --no-host-network) HOST_NETWORK=off ;;
    --list-interfaces) LIST_INTERFACES=1 ;;
    --registry) REGISTRY=1 ;;
    --no-start) START=0 ;;
    -h|--help) sed -n '2,45p' "$HERE/setup.sh" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "setup: unknown option $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done
[ "$NO_SPLIT" = 0 ] || [ -z "$SPLIT_RX_ID" ] || { echo "setup: --no-split-repeater and --split-repeater can't be used together." >&2; exit 2; }

say() { printf '%s\n' "$*"; }
die() { printf 'setup: %s\n' "$*" >&2; exit 2; }

if [ "$LIST_INTERFACES" = 1 ]; then
  sh udev/interfaces.sh list
  exit 0
fi

# --- helpers over the env files ----------------------------------------------------------------------------------

# value FILE NAME: the value of an uncommented NAME= line, or nothing
value() { [ -f "$1" ] && sed -n "s/^$2=//p" "$1" | tail -n 1 || true; }
# set_value FILE NAME VALUE: add NAME=VALUE if no uncommented line for NAME exists
set_value() {
  [ -n "$(value "$1" "$2")" ] || printf '%s=%s\n' "$2" "$3" >> "$1"
}
# force_value FILE NAME VALUE: replace an uncommented NAME= line, or add it. The file is rewritten in place (cat >, not mv), so
# it keeps its mode and its owner: the settings files are readable by their owner only, and a renamed new file would not be.
# The temporary copy is owner-only too, for the moment it exists.
force_value() {
  if grep -q "^$2=" "$1" 2>/dev/null; then
    (umask 077; sed "s|^$2=.*|$2=$3|" "$1" > "$1.new") && cat "$1.new" > "$1" && rm -f "$1.new"
  else
    printf '%s=%s\n' "$2" "$3" >> "$1"
  fi
}
# drop_value FILE NAME: remove the uncommented NAME= lines (in place, as force_value does)
drop_value() {
  grep -q "^$2=" "$1" 2>/dev/null || return 0
  (umask 077; grep -v "^$2=" "$1" > "$1.new" || true)
  cat "$1.new" > "$1" && rm -f "$1.new"
}
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
random() { LC_ALL=C tr -dc "$1" < /dev/urandom | head -c "$2"; echo; }
from_example() { # NAME: create NAME from NAME.example, for the owner only
  if [ ! -f "$1" ]; then
    cp "$1.example" "$1"
    chmod 600 "$1"
    say "  wrote $1"
  fi
}

say "Setting up the repeater containers in $HERE"

# --- prerequisites ------------------------------------------------------------------------------------------------

command -v docker >/dev/null 2>&1 || die "docker is not installed. See https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "'docker compose' is not available (the Docker Compose plugin is needed)."
if [ "$(systemctl is-active moreopenrepeater 2>/dev/null || true)" = "active" ]; then
  die "the moreopenrepeater service is running. Stop it first (sudo systemctl disable --now moreopenrepeater): it and the core would claim the same sound card and PTT line."
fi

# --- settings files -----------------------------------------------------------------------------------------------

for f in .env api.env core.env; do from_example "$f"; done
chmod 600 .env api.env core.env
[ "$ALLSTAR" = 0 ] || { from_example allstar.env; chmod 600 allstar.env; }

# --- the saved configuration the core will not start without ---------------------------------------------------

DATA_DIR="$(value .env MOR_DATA_DIR)"
if [ -z "$DATA_DIR" ]; then
  DATA_DIR="$HERE/data"
  printf 'MOR_DATA_DIR=%s\n' "$DATA_DIR" >> .env
fi
if [ ! -f "$DATA_DIR/state.json" ]; then
  if [ -z "$CALLSIGN" ] && [ -t 0 ]; then
    printf 'Your station callsign: '
    read -r CALLSIGN
  fi
  CALLSIGN="$(printf '%s' "$CALLSIGN" | tr '[:lower:]' '[:upper:]')"
  [ -n "$CALLSIGN" ] || die "a first install needs your callsign: ./setup.sh --callsign W1AW (the core will not run without one; the rest is set in the dashboard)."
  printf '%s' "$CALLSIGN" | grep -Eq '^[A-Z0-9]([A-Z0-9/-]{1,14})[A-Z0-9]$' || die "'$CALLSIGN' does not look like a callsign."
  mkdir -p "$DATA_DIR"
  printf '{"config": {"callsign": "%s"}}\n' "$CALLSIGN" > "$DATA_DIR/state.json"
  say "  seeded $DATA_DIR/state.json for $CALLSIGN"
fi
# the containers run as uid 999 and own the data folder
if [ "${MOR_SETUP_CHOWN:-1}" = 1 ] && [ "$(stat -c %u "$DATA_DIR" 2>/dev/null || echo 999)" != 999 ]; then
  if [ "$(id -u)" = 0 ]; then chown -R 999:999 "$DATA_DIR"; else sudo chown -R 999:999 "$DATA_DIR"; fi
fi

# --- sign-in, then and only then the network ---------------------------------------------------------------------

GENERATED=""
USER_SET="$(value api.env MOREOPENREPEATER_AUTH_USER)"
PASS_SET="$(value api.env MOREOPENREPEATER_AUTH_PASSWORD)"
HALF=0
if [ -n "$USER_SET" ]; then
  [ -n "$PASS_SET" ] || HALF=1
elif [ -n "$PASS_SET" ]; then
  HALF=1
fi
[ "$HALF" = 0 ] || die "api.env sets only one of MOREOPENREPEATER_AUTH_USER and MOREOPENREPEATER_AUTH_PASSWORD; the dashboard refuses to start with half a login. Set both or neither."
if [ -z "$USER_SET" ]; then
  GENERATED="$(random 'A-Za-z0-9' 20)"
  printf 'MOREOPENREPEATER_AUTH_USER=admin\nMOREOPENREPEATER_AUTH_PASSWORD=%s\n' "$GENERATED" >> api.env
  USER_SET=admin
fi
if [ "$LOCALHOST" = 1 ]; then
  force_value .env MOR_API_HOST 127.0.0.1
else
  set_value .env MOR_API_HOST 0.0.0.0   # sign-in is on (above), so the dashboard may answer on every interface
fi

# --- Tailscale's socket, so the Remote page can see the host's Tailscale ------------------------------------------------

# The API container has no tailscale command and must not get one. tailscaled's socket folder is shown to it read-only
# instead (compose.yaml). The folder has to exist on the host before Docker starts, or Docker makes it as root; so it is only
# pointed at when the socket is there, and a machine without Tailscale keeps the empty folder in this repo. A value you set
# yourself is kept (set_value). MOR_TAILSCALE_SOCKET_DIR is only a hook for the tests.
TS_DIR="${MOR_TAILSCALE_SOCKET_DIR:-/var/run/tailscale}"
if [ -S "$TS_DIR/tailscaled.sock" ]; then
  set_value .env MOR_TAILSCALE_DIR "$TS_DIR"
fi

# --- the host's kernel log, for the support bundle ------------------------------------------------------------------

# The core gets /dev/kmsg read-only (compose.yaml), so the support bundle can show a USB drop. Compose maps /dev/null in its
# place unless MOR_KMSG_DEVICE says otherwise, so this is only turned on when the host has /dev/kmsg and the current user can
# open it (a host with kernel.dmesg_restrict=1 refuses everyone but root, and the core is not root). A value you set yourself,
# /dev/null included, is kept (set_value). MOR_KMSG_FILE is only a hook for the tests.
KMSG="${MOR_KMSG_FILE:-/dev/kmsg}"
if [ -e "$KMSG" ] && [ ! -d "$KMSG" ]; then
  KMSG_BEFORE="$(value .env MOR_KMSG_DEVICE)"
  # The subshell: a failed redirection would end this script in some shells.
  if (: < "$KMSG") 2>/dev/null; then
    set_value .env MOR_KMSG_DEVICE "$KMSG"
    [ -n "$KMSG_BEFORE" ] || say "  the core can read the host's kernel log, read-only (for the support bundle). To turn that off: MOR_KMSG_DEVICE=/dev/null in .env"
  elif [ -z "$KMSG_BEFORE" ]; then
    say "  NOTE: $KMSG is not readable by $(id -un), so the core is not given the host's kernel log (the support bundle will say so)."
  fi
fi

# --- the station's time zone ------------------------------------------------------------------------------------

# The containers run on UTC unless they are told a zone, so the repeater would say the wrong hour. The host's own zone is the
# natural default: compose passes MOR_TZ to the core and the dashboard as TZ (compose.yaml). The dashboard's Date and time page
# overrides it. Tried in order: timedatectl, /etc/timezone, the /etc/localtime link. A value you set yourself is kept
# (set_value), and if the host's zone cannot be told nothing is written (the containers stay on UTC; set it on the dashboard).
# MOR_TIMEZONE_FILE and MOR_LOCALTIME_FILE are only hooks for the tests.

# usable_zone NAME: NAME if it could be a zone name, else nothing. A name is letters, digits and / _ + - (America/Port-au-Prince,
# Etc/GMT+7); anything else would not survive an .env file, and "n/a" is what timedatectl says when it does not know.
usable_zone() {
  case "$1" in ""|n/a|*[!A-Za-z0-9/_+-]*) ;; *) printf '%s' "$1" ;; esac
}
host_timezone() {
  zone=""
  if command -v timedatectl >/dev/null 2>&1; then
    zone="$(usable_zone "$(timedatectl show -p Timezone --value 2>/dev/null || true)")"
  fi
  if [ -z "$zone" ] && [ -r "${MOR_TIMEZONE_FILE:-/etc/timezone}" ]; then
    zone="$(usable_zone "$(head -n 1 "${MOR_TIMEZONE_FILE:-/etc/timezone}" | tr -d '[:space:]')")"
  fi
  if [ -z "$zone" ] && [ -L "${MOR_LOCALTIME_FILE:-/etc/localtime}" ]; then
    link="$(readlink "${MOR_LOCALTIME_FILE:-/etc/localtime}" 2>/dev/null || true)"
    case "$link" in */zoneinfo/*) zone="$(usable_zone "${link#*/zoneinfo/}")" ;; esac
  fi
  printf '%s' "$zone"
}
if [ -z "$(value .env MOR_TZ)" ]; then
  ZONE="$(host_timezone)"
  if [ -n "$ZONE" ]; then
    set_value .env MOR_TZ "$ZONE"
    say "  time zone: $ZONE (this machine's; the dashboard's Date and time page can change it)"
  else
    say "  NOTE: couldn't tell this machine's time zone, so the containers use UTC. Set it on the dashboard's Date and time page."
  fi
fi

# --- the AllStar node ---------------------------------------------------------------------------------------------

if [ "$ALLSTAR" = 1 ]; then
  [ -n "$(value allstar.env MOR_AMI_SECRET)" ] || printf 'MOR_AMI_SECRET=%s\n' "$(random 'a-f0-9' 32)" >> allstar.env
  SECRET="$(value allstar.env MOR_AMI_SECRET)"
  for f in api.env core.env; do
    set_value "$f" MOREOPENREPEATER_AMI_HOST allstar
    set_value "$f" MOREOPENREPEATER_AMI_SECRET "$SECRET"
  done
fi

# --- an AllStar node already on this machine --------------------------------------------------------------------

# The folder is mounted read-only into the API container (compose.yaml), which only reads it, when the AllStar page's
# import is used. Without this the mount is the empty docker/empty folder, so nothing changes for an install without one.
if [ -n "$IMPORT_ALLSTAR" ]; then
  [ -d "$IMPORT_ALLSTAR" ] || die "--import-allstar: $IMPORT_ALLSTAR is not a folder."
  IMPORT_DIR="$(cd "$IMPORT_ALLSTAR" && pwd)"
  [ -e "$IMPORT_DIR/rpt.conf" ] || die "--import-allstar: there is no rpt.conf in $IMPORT_DIR (give the folder that holds the node's configuration, usually /etc/asterisk)."
  case "$IMPORT_DIR" in
    *[!A-Za-z0-9._/+@:-]*) die "--import-allstar: $IMPORT_DIR has characters (spaces, quotes, \$) that don't survive an .env file; copy the folder to a plainer path." ;;
  esac
  CURRENT_IMPORT="$(value .env MOR_ALLSTAR_IMPORT_DIR)"
  if [ -n "$CURRENT_IMPORT" ] && [ "$CURRENT_IMPORT" != "$IMPORT_DIR" ]; then
    say "  .env already sets MOR_ALLSTAR_IMPORT_DIR=$CURRENT_IMPORT; left as it is (edit .env to change it)."
  else
    set_value .env MOR_ALLSTAR_IMPORT_DIR "$IMPORT_DIR"
    say "  the AllStar page will offer to import the node in $IMPORT_DIR (read-only)"
  fi
  # A host node's files are normally readable by root and the asterisk group only, and the API container runs as user 999.
  if [ -z "$(find "$IMPORT_DIR/rpt.conf" -perm -004 2>/dev/null)" ]; then
    say ""
    say "  NOTE: $IMPORT_DIR/rpt.conf is not readable by other users, and the API container is not root. If the AllStar page"
    say "  says it can't read a file, give it a private copy it can read, then point --import-allstar at the copy:"
    say "    sudo cp -a $IMPORT_DIR /var/tmp/asterisk-import && sudo chown -R 999:999 /var/tmp/asterisk-import && sudo chmod -R go-rwx /var/tmp/asterisk-import"
    say "  Delete the copy when the import is done: it holds the node's password."
  fi
fi

# --- the time container ----------------------------------------------------------------------------------------------

# Two programs setting one clock fight each other: each steps or slews what the other just fixed. The time container is a second
# one if the host already runs its own. This only says so (it never changes the host: turning the host's off is the owner's call),
# and the container is started anyway because the owner asked for it. MOR_TIME_UNITS is only a hook for the tests.
host_time_sync() {
  for unit in ${MOR_TIME_UNITS:-systemd-timesyncd chrony chronyd ntp ntpd ntpsec openntpd}; do
    if [ "$(systemctl is-active "$unit" 2>/dev/null || true)" = "active" ]; then
      printf '%s\n' "$unit"
    fi
  done
}
if [ "$TIME" = 1 ]; then
  RUNNING_SYNC="$(host_time_sync)"
  if [ -n "$RUNNING_SYNC" ]; then
    say ""
    for unit in $RUNNING_SYNC; do
      say "  WARNING: $unit is running on this machine and sets the clock too."
    done
    say "  Two programs setting one clock fight each other, so the time container and the host's own sync should not both run."
    say "  Pick one. To let the container do it, turn the host's off:"
    for unit in $RUNNING_SYNC; do
      case "$unit" in
        systemd-timesyncd) say "    sudo timedatectl set-ntp false          (undo: sudo timedatectl set-ntp true)" ;;
        *) say "    sudo systemctl disable --now $unit          (undo: sudo systemctl enable --now $unit)" ;;
      esac
    done
    say "  Nothing was changed. The time container is being started either way."
  fi
  say "  The time container can change this machine's clock (it is given CAP_SYS_TIME). To remove it: docker compose --profile time rm -sf chrony"
fi

# --- the PTT interface's stable name ------------------------------------------------------------------------------

if [ "$UDEV" = 1 ]; then
  sudo cp udev/61-moreopenrepeater-ptt.rules /etc/udev/rules.d/
  sudo udevadm control --reload-rules
  sudo udevadm trigger --subsystem-match=hidraw --action=add
fi
PTT="$(value .env MOR_PTT_HIDRAW)"
if [ -z "$SPLIT_RX_ID" ] && [ ! -e "${PTT:-/dev/moreopenrepeater-ptt}" ]; then
  say ""
  say "  NOTE: ${PTT:-/dev/moreopenrepeater-ptt} does not exist, and the core will not start without it."
  say "  Plug in the PTT interface (AIOC or CM108) and install the rule that names it:  ./setup.sh --udev"
  START=0
fi

# --- hardware the core is only given when asked: the Pi's GPIO chip, serial adapters, the link radio's interface ----------

# Docker refuses to start a container whose `devices:` path does not exist, and a repeater must come back after a power
# cut even if an adapter is gone. So none of this is in compose.yaml. Each flag checks the device is there, records it in
# .env, and adds a small compose file (compose.gpio.yaml, compose.serial.yaml, compose.link-radio.yaml) to COMPOSE_FILE,
# which Compose reads from .env. A device that is not there is refused here, before anything starts. MOR_DEV_DIR and
# MOR_UDEV_RULES_DIR are only hooks for the tests.
DEV="${MOR_DEV_DIR:-/dev}"
RULES_DIR="${MOR_UDEV_RULES_DIR:-/etc/udev/rules.d}"

# enable_compose_file NAME: add NAME to COMPOSE_FILE in .env, keeping whatever the owner already listed there
enable_compose_file() {
  sep="$(value .env COMPOSE_PATH_SEPARATOR)"; sep="${sep:-:}"
  current="$(value .env COMPOSE_FILE)"
  if [ -z "$current" ]; then
    # With COMPOSE_FILE unset Compose reads compose.override.yaml beside compose.yaml; once it is set Compose reads only what it
    # lists. So an override file the owner already has is listed too, in the place Compose had it.
    if [ -f compose.override.yaml ]; then
      printf 'COMPOSE_FILE=compose.yaml%scompose.override.yaml%s%s\n' "$sep" "$sep" "$1" >> .env
      say "  NOTE: compose.override.yaml is kept: it is now listed in COMPOSE_FILE in .env, because Compose stops reading it on its own once COMPOSE_FILE is set."
    else
      printf 'COMPOSE_FILE=compose.yaml%s%s\n' "$sep" "$1" >> .env
    fi
  else
    case "$sep$current$sep" in
      *"$sep$1$sep"*) ;;
      *) force_value .env COMPOSE_FILE "$current$sep$1" ;;
    esac
  fi
}
compose_file_enabled() {
  sep="$(value .env COMPOSE_PATH_SEPARATOR)"; sep="${sep:-:}"
  case "$sep$(value .env COMPOSE_FILE)$sep" in *"$sep$1$sep"*) return 0 ;; *) return 1 ;; esac
}
# disable_compose_file NAME: take NAME out of COMPOSE_FILE in .env, keeping the rest in order. When only compose.yaml is left the
# line goes, which is what an install that never used one looks like.
disable_compose_file() {
  compose_file_enabled "$1" || return 0
  sep="$(value .env COMPOSE_PATH_SEPARATOR)"; sep="${sep:-:}"
  kept=""
  set -f
  old_ifs="$IFS"; IFS="$sep"
  for item in $(value .env COMPOSE_FILE); do
    [ "$item" = "$1" ] || kept="${kept:+$kept$sep}$item"
  done
  IFS="$old_ifs"
  set +f
  if [ -z "$kept" ] || [ "$kept" = compose.yaml ]; then
    drop_value .env COMPOSE_FILE
  else
    force_value .env COMPOSE_FILE "$kept"
  fi
}
plain_path() { # the characters that survive an .env file and a compose file
  case "$1" in *[!A-Za-z0-9._/+@:-]*) return 1 ;; esac
}

# Explicit split repeater provisioning. Stop the core before changing physical roles.
if [ -n "$SPLIT_RX_ID" ]; then
  [ "$SPLIT_RX_ID" != "$SPLIT_TX_ID" ] || die "--split-repeater: RX and TX IDs must differ."
  for role_id in "$LINK_ID" "$PACKET_ID" "$(value .env MOR_LINK_RADIO_ID)" "$(value .env MOR_PACKET_RADIO_ID)"; do
    [ -z "$role_id" ] || { [ "$role_id" != "$SPLIT_RX_ID" ] && [ "$role_id" != "$SPLIT_TX_ID" ]; } || die "--split-repeater: an ID is already reserved for a link or packet radio."
  done
  # Generate both rules before installing either. The caller must stop the core.
  rx_rule="$(sh udev/interfaces.sh rule "$SPLIT_RX_ID" rx)" || exit 2
  tx_rule="$(sh udev/interfaces.sh rule "$SPLIT_TX_ID" tx)" || exit 2
  printf '%s\n' "$rx_rule" > split-rx-rule.tmp
  printf '%s\n' "$tx_rule" > split-tx-rule.tmp
  as_root cp split-rx-rule.tmp "$RULES_DIR/60-moreopenrepeater-rx.rules"
  as_root cp split-tx-rule.tmp "$RULES_DIR/60-moreopenrepeater-tx.rules"
  as_root cp udev/61-moreopenrepeater-ptt.rules "$RULES_DIR/"
  rm -f split-rx-rule.tmp split-tx-rule.tmp
  as_root udevadm control --reload-rules
  as_root udevadm trigger --subsystem-match=hidraw --action=add
  as_root udevadm settle 2>/dev/null || true
  RX_NAME="$DEV/mor-repeater-rx"
  TX_NAME="$DEV/mor-repeater-tx"
  [ -c "$RX_NAME" ] && [ -c "$TX_NAME" ] || die "--split-repeater: $RX_NAME and $TX_NAME must both exist after the rules are installed. Plug both interfaces in (./setup.sh --list-interfaces shows the IDs) and run this again, or ./setup.sh --no-split-repeater to remove the rules."
  [ ! "$RX_NAME" -ef "$TX_NAME" ] || die "--split-repeater: both names resolve to the same device (the two IDs matched one interface). The rules are installed; ./setup.sh --no-split-repeater removes them."
  force_value .env MOR_RX_HIDRAW "$RX_NAME"
  # the owner's own MOR_PTT_HIDRAW (if any) is kept in MOR_SPLIT_PREV_PTT_HIDRAW so --no-split-repeater can put it back
  PREV_PTT="$(value .env MOR_PTT_HIDRAW)"
  if [ -n "$PREV_PTT" ] && [ "$PREV_PTT" != "$TX_NAME" ] && [ -z "$(value .env MOR_SPLIT_PREV_PTT_HIDRAW)" ]; then
    force_value .env MOR_SPLIT_PREV_PTT_HIDRAW "$PREV_PTT"
  fi
  force_value .env MOR_PTT_HIDRAW "$TX_NAME"
  force_value .env MOR_SPLIT_RX_ID "$SPLIT_RX_ID"
  force_value .env MOR_SPLIT_TX_ID "$SPLIT_TX_ID"
  enable_compose_file compose.split-repeater.yaml
  say "  configured separate primary RX and TX interfaces; verify RF wiring before starting the core."
  START=0
fi

# Back to one shared interface: the overlay, the settings and the two rules go; the generic /dev/moreopenrepeater-ptt name is
# the repeater's again, or the MOR_PTT_HIDRAW the owner had before. One the owner set to something else since is left alone.
if [ "$NO_SPLIT" = 1 ]; then
  disable_compose_file compose.split-repeater.yaml
  if [ "$(value .env MOR_PTT_HIDRAW)" = "$DEV/mor-repeater-tx" ]; then
    PREV_PTT="$(value .env MOR_SPLIT_PREV_PTT_HIDRAW)"
    if [ -n "$PREV_PTT" ]; then force_value .env MOR_PTT_HIDRAW "$PREV_PTT"; else drop_value .env MOR_PTT_HIDRAW; fi
  fi
  for name in MOR_RX_HIDRAW MOR_SPLIT_RX_ID MOR_SPLIT_TX_ID MOR_SPLIT_PREV_PTT_HIDRAW; do drop_value .env "$name"; done
  if [ -e "$RULES_DIR/60-moreopenrepeater-rx.rules" ] || [ -e "$RULES_DIR/60-moreopenrepeater-tx.rules" ]; then
    as_root rm -f "$RULES_DIR/60-moreopenrepeater-rx.rules" "$RULES_DIR/60-moreopenrepeater-tx.rules"
    as_root udevadm control --reload-rules
    as_root udevadm trigger --subsystem-match=hidraw --action=add
    as_root udevadm settle 2>/dev/null || true
  fi
  say "  separate RX and TX interfaces are off; the repeater uses ${DEV}/moreopenrepeater-ptt again"
  PTT_NOW="$(value .env MOR_PTT_HIDRAW)"
  if [ ! -e "${PTT_NOW:-$DEV/moreopenrepeater-ptt}" ]; then
    say "  NOTE: ${PTT_NOW:-$DEV/moreopenrepeater-ptt} does not exist yet, so nothing is started. Plug in the PTT interface and run ./setup.sh --udev"
    START=0
  fi
fi

# --- the shipped overlays: --protect-sd and --host-network -------------------------------------------------------------

# These are compose files that change how the stack runs, and they are turned on the way the hardware ones below are: by listing
# them in COMPOSE_FILE in .env. Do not start Compose with `-f compose.yaml -f compose.protect-sd.yaml`: -f ignores COMPOSE_FILE,
# so that command would leave the GPIO chip, serial adapters and link radio's interface out of the core, and ./update.sh (which
# reads .env) would drop the overlay again the next time it ran. Kept in COMPOSE_FILE, both stay until turned off here.
overlay() { # FLAG FILE STATE: turn the overlay on or off, and say so
  case "$3" in
    on)
      if compose_file_enabled "$2"; then say "  $2 is already on"; else enable_compose_file "$2"; say "  turned on $2 ($1; it is in COMPOSE_FILE in .env, so ./update.sh keeps it)"; fi ;;
    off)
      if compose_file_enabled "$2"; then disable_compose_file "$2"; say "  turned off $2 (it was in COMPOSE_FILE in .env)"; fi ;;
  esac
}

# find_header_chip: the /dev/gpiochipN wired to the 40-pin header, the way src/audio_io/pi_gpio.py finds it (the chip
# labeled pinctrl-...; gpiodetect prints the labels), or the only chip there is
find_header_chip() {
  if command -v gpiodetect >/dev/null 2>&1; then
    name="$(gpiodetect 2>/dev/null | sed -n 's/^\(gpiochip[0-9][0-9]*\) \[pinctrl-.*/\1/p' | head -n 1)"
    if [ -n "$name" ]; then printf '%s/%s\n' "$DEV" "$name"; return 0; fi
  fi
  chips=""; count=0
  for chip in "$DEV"/gpiochip*; do
    [ -c "$chip" ] || continue
    chips="$chips $chip"; count=$((count + 1))
  done
  [ "$count" -gt 0 ] || die "--gpio: there is no $DEV/gpiochip device on this machine. This is for a Raspberry Pi's header; nothing else has one the core can use."
  [ "$count" = 1 ] || die "--gpio: can't tell which of$chips is the Pi's header (the one labeled pinctrl-...). Install gpiod (sudo apt install gpiod) and run this again, or set MOR_GPIOCHIP in .env."
  printf '%s\n' "${chips# }"
}

if [ "$GPIO" = 1 ]; then
  CHIP="$(value .env MOR_GPIOCHIP)"
  [ -n "$CHIP" ] || CHIP="$(find_header_chip)" || exit 2
  plain_path "$CHIP" || die "--gpio: $CHIP has characters (spaces, quotes, \$) that don't survive an .env file."
  [ -e "$CHIP" ] || die "--gpio: $CHIP does not exist, and Docker will not start the core with a device that is missing."
  [ -c "$CHIP" ] || die "--gpio: $CHIP is not a device."
  set_value .env MOR_GPIOCHIP "$CHIP"
  GPIO_GID="$(getent group gpio 2>/dev/null | cut -d: -f3 || true)"
  if [ -n "$GPIO_GID" ]; then
    set_value .env MOR_GPIO_GID "$GPIO_GID"
  else
    say "  NOTE: this machine has no gpio group. Find the group of $CHIP (ls -ln $CHIP) and set MOR_GPIO_GID in .env to its number."
  fi
  enable_compose_file compose.gpio.yaml
  say "  the core gets $(value .env MOR_GPIOCHIP) (the Pi's header); the gpio group is $(value .env MOR_GPIO_GID)"
fi

# serial adapters: the dashboard offers /dev/serial/by-id names and ttyUSBn/ttyACMn, so only those are given over
for dev in $SERIALS; do
  plain_path "$dev" || die "--serial: $dev has characters (spaces, quotes, \$) that don't survive an .env file."
  case "$dev" in
    "$DEV"/serial/by-id/*|"$DEV"/ttyUSB[0-9]*|"$DEV"/ttyACM[0-9]*) ;;
    *) die "--serial: $dev is not a name the dashboard offers. Use a $DEV/serial/by-id/ name (ls $DEV/serial/by-id), or $DEV/ttyUSBn or $DEV/ttyACMn." ;;
  esac
  [ -e "$dev" ] || die "--serial: $dev does not exist, and Docker will not start the core with a device that is missing. Plug the adapter in; ls $DEV/serial/by-id shows its stable name."
  [ -c "$dev" ] || die "--serial: $dev is not a serial device."
  case "$dev" in
    "$DEV"/ttyUSB[0-9]*|"$DEV"/ttyACM[0-9]*)
      say "  NOTE: $dev is numbered in the order USB devices were found, so after a reboot or another adapter it can be a different one."
      for link in "$DEV"/serial/by-id/*; do
        [ -L "$link" ] || continue
        [ "$(basename "$(readlink "$link")")" != "$(basename "$dev")" ] || say "  A name that stays with this adapter: --serial $link"
      done
      ;;
  esac
  LIST="$(value .env MOR_SERIAL_DEVICES)"
  case " $LIST " in
    *" $dev "*) ;;
    *)
      LIST="${LIST:+$LIST }$dev"
      if grep -q '^MOR_SERIAL_DEVICES=' .env; then force_value .env MOR_SERIAL_DEVICES "$LIST"; else printf 'MOR_SERIAL_DEVICES=%s\n' "$LIST" >> .env; fi
      ;;
  esac
  say "  the core gets $dev"
done
# compose.serial.yaml is written from MOR_SERIAL_DEVICES, so .env stays the one place to look (a list in a compose file cannot
# come from one variable); a run with no flags rewrites it the same, or leaves it out when nothing is listed
if [ -n "$(value .env MOR_SERIAL_DEVICES)" ]; then
  {
    echo "# Written by setup.sh from MOR_SERIAL_DEVICES in .env; change that, not this file. See docs/docker.md, Serial ports."
    echo "services:"
    echo "  core:"
    echo "    devices:"
    for dev in $(value .env MOR_SERIAL_DEVICES); do echo "      - $dev:$dev"; done
  } > compose.serial.yaml.new
  mv compose.serial.yaml.new compose.serial.yaml
  enable_compose_file compose.serial.yaml
fi

# the link radio's interface: a name made by a udev rule for that interface's serial number (or USB port)
if [ -n "$LINK_ID" ]; then
  CURRENT_ID="$(value .env MOR_LINK_RADIO_ID)"
  if [ -n "$CURRENT_ID" ] && [ "$CURRENT_ID" != "$LINK_ID" ]; then
    say "  .env already sets MOR_LINK_RADIO_ID=$CURRENT_ID; left as it is (edit .env to change it, then run ./setup.sh --link-radio $CURRENT_ID again)."
    LINK_ID="$CURRENT_ID"
  fi
  sh udev/interfaces.sh rule "$LINK_ID" > link-rule.tmp || { rm -f link-rule.tmp; exit 2; }
  set_value .env MOR_LINK_RADIO_ID "$LINK_ID"
  if cmp -s link-rule.tmp "$RULES_DIR/60-moreopenrepeater-link.rules" 2>/dev/null && cmp -s udev/61-moreopenrepeater-ptt.rules "$RULES_DIR/61-moreopenrepeater-ptt.rules" 2>/dev/null; then
    say "  the udev rules for the link radio are already installed"
  else
    # the PTT rule is copied too: this version of it leaves the link radio's interface out of the repeater's name
    as_root cp link-rule.tmp "$RULES_DIR/60-moreopenrepeater-link.rules"
    as_root cp udev/61-moreopenrepeater-ptt.rules "$RULES_DIR/"
    as_root udevadm control --reload-rules
    as_root udevadm trigger --subsystem-match=hidraw --action=add
    as_root udevadm settle 2>/dev/null || true
    say "  installed the udev rules that name the link radio's interface"
  fi
  rm -f link-rule.tmp
  LINK_NAME="$(value .env MOR_LINK_HIDRAW)"
  LINK_NAME="${LINK_NAME:-$DEV/moreopenrepeater-link}"
  [ -c "$LINK_NAME" ] || die "--link-radio: $LINK_NAME does not exist after the rule was installed, and Docker will not start the core with a device that is missing. Plug the link radio's interface in (./setup.sh --list-interfaces shows what is connected and the serial number each one answers to), then run this again."
  enable_compose_file compose.link-radio.yaml
fi

# the Winlink packet radio's interface: named by a udev rule for that interface's serial number (or USB port), which also keeps
# it out of the repeater's /dev/moreopenrepeater-ptt. Any CM108 or AIOC that is not the repeater's needs this, its PTT used or not.
if [ -n "$PACKET_ID" ]; then
  CURRENT_ID="$(value .env MOR_PACKET_RADIO_ID)"
  if [ -n "$CURRENT_ID" ] && [ "$CURRENT_ID" != "$PACKET_ID" ]; then
    say "  .env already sets MOR_PACKET_RADIO_ID=$CURRENT_ID; left as it is (edit .env to change it, then run ./setup.sh --packet-radio $CURRENT_ID again)."
    PACKET_ID="$CURRENT_ID"
  fi
  [ "$PACKET_ID" != "$(value .env MOR_LINK_RADIO_ID)" ] || die "--packet-radio: $PACKET_ID is the link radio's interface (MOR_LINK_RADIO_ID); one interface cannot be both."
  sh udev/interfaces.sh rule "$PACKET_ID" packet > packet-rule.tmp || { rm -f packet-rule.tmp; exit 2; }
  set_value .env MOR_PACKET_RADIO_ID "$PACKET_ID"
  if cmp -s packet-rule.tmp "$RULES_DIR/60-moreopenrepeater-packet.rules" 2>/dev/null && cmp -s udev/61-moreopenrepeater-ptt.rules "$RULES_DIR/61-moreopenrepeater-ptt.rules" 2>/dev/null; then
    say "  the udev rules for the packet radio are already installed"
  else
    # the PTT rule is copied too: this version of it leaves the packet radio's interface out of the repeater's name
    as_root cp packet-rule.tmp "$RULES_DIR/60-moreopenrepeater-packet.rules"
    as_root cp udev/61-moreopenrepeater-ptt.rules "$RULES_DIR/"
    as_root udevadm control --reload-rules
    as_root udevadm trigger --subsystem-match=hidraw --action=add
    as_root udevadm settle 2>/dev/null || true
    say "  installed the udev rules that name the packet radio's interface and keep it out of the repeater's name"
  fi
  rm -f packet-rule.tmp
  PACKET_NAME="$DEV/moreopenrepeater-packet"
  [ -c "$PACKET_NAME" ] || die "--packet-radio: $PACKET_NAME does not exist after the rule was installed. Plug the packet radio's interface in (./setup.sh --list-interfaces shows what is connected and the serial number each one answers to), then run this again."
  say "  the packet radio's interface is $PACKET_NAME, and it is no longer a candidate for /dev/moreopenrepeater-ptt."
  say "  To key the packet radio with it: MOR_PACKET_PTT_HIDRAW=$PACKET_NAME in .env, and MOR_PACKET_PTT=cm108 in direwolf.env (docs/winlink.md)."
fi

overlay --protect-sd compose.protect-sd.yaml "$PROTECT_SD"
overlay --host-network compose.host-network.yaml "$HOST_NETWORK"
if [ "$HOST_NETWORK" = on ]; then
  say "  NOTE: in this layout the core and the dashboard reach the AllStar node and the DMR bridge on 127.0.0.1. Set the loopback addresses"
  say "  in core.env as docs/allstar.md describes (MOREOPENREPEATER_USRP_NODE and so on); the services network's addresses are not used."
fi

# whatever is mapped must be there, whether it was just asked for or an earlier run did it
mapped_device_missing() { # LABEL PATH FIX
  say ""
  say "  NOTE: $1 $2 does not exist, and Docker will not start the core with a device that is missing."
  say "  $3"
  START=0
}
if compose_file_enabled compose.gpio.yaml; then
  CHIP="$(value .env MOR_GPIOCHIP)"
  [ -c "$CHIP" ] || mapped_device_missing "the GPIO chip" "$CHIP" "Run ./setup.sh --gpio on the Pi, or take compose.gpio.yaml out of COMPOSE_FILE in .env."
fi
if compose_file_enabled compose.serial.yaml; then
  for dev in $(value .env MOR_SERIAL_DEVICES); do
    [ -c "$dev" ] || mapped_device_missing "the serial port" "$dev" "Plug the adapter in, or take it out of MOR_SERIAL_DEVICES in .env and run ./setup.sh again."
  done
fi
if compose_file_enabled compose.split-repeater.yaml; then
  RX_NAME="$(value .env MOR_RX_HIDRAW)"
  TX_NAME="$(value .env MOR_PTT_HIDRAW)"
  [ -c "$RX_NAME" ] || mapped_device_missing "the primary RX interface" "$RX_NAME" "Reconnect the RX interface, or run ./setup.sh --no-split-repeater to go back to one shared interface."
  [ -c "$TX_NAME" ] || mapped_device_missing "the primary TX interface" "$TX_NAME" "Reconnect the TX interface, or run ./setup.sh --no-split-repeater to go back to one shared interface."
  if [ -c "$RX_NAME" ] && [ -c "$TX_NAME" ]; then
    [ ! "$RX_NAME" -ef "$TX_NAME" ] || die "primary RX and TX aliases resolve to the same device."
  fi
fi
if compose_file_enabled compose.link-radio.yaml; then
  LINK="$(value .env MOR_LINK_HIDRAW)"
  LINK="${LINK:-$DEV/moreopenrepeater-link}"
  [ -c "$LINK" ] || mapped_device_missing "the link radio's interface" "$LINK" "Plug it in (./setup.sh --list-interfaces shows what is connected), or take compose.link-radio.yaml out of COMPOSE_FILE in .env."
fi

# --- a Pi 3 Model B+: USB at full speed ---------------------------------------------------------------------------

# The AIOC is a full-speed device behind the 3B+'s high-speed hub, so each transfer is a split transaction that the USB
# controller must time exactly, and other processes' memory traffic makes it miss. Holding the controller to full speed
# removes the split transactions (docs/docker.md, Audio glitches). It costs: every USB device on the Pi, wired Ethernet
# included, runs at 12 Mbit/s. So it is only ever done when asked, and it is a boot setting: it takes a reboot, which
# this script never does.
MODEL="$(tr -d '\0' < "${MOR_PI_MODEL_FILE:-/proc/device-tree/model}" 2>/dev/null || true)"
CMDLINE="${MOR_CMDLINE_FILE:-}"
if [ -z "$CMDLINE" ]; then
  for candidate in /boot/firmware/cmdline.txt /boot/cmdline.txt; do
    if [ -f "$candidate" ]; then CMDLINE="$candidate"; break; fi
  done
fi
case "$MODEL" in
  *"Raspberry Pi 3 Model B Plus"*)
    if grep -q 'dwc_otg\.speed=1' "${MOR_PROC_CMDLINE:-/proc/cmdline}" 2>/dev/null; then
      say "  USB is already held to full speed (dwc_otg.speed=1)."
    elif [ "$USB_SPEED" = 1 ]; then
      [ -n "$CMDLINE" ] && [ -f "$CMDLINE" ] || die "can't find the Pi's cmdline.txt (looked in /boot/firmware and /boot)."
      if grep -q 'dwc_otg\.speed=1' "$CMDLINE"; then
        say "  $CMDLINE already has dwc_otg.speed=1; it takes effect at the next reboot."
      else
        [ "$(grep -c '' "$CMDLINE")" = 1 ] || die "$CMDLINE is not the single line the kernel expects; not changing it."
        [ -e "$CMDLINE.before-speed1" ] || as_root cp "$CMDLINE" "$CMDLINE.before-speed1"
        NEW="$(head -n 1 "$CMDLINE" | sed 's/[[:space:]]*$//') dwc_otg.speed=1"
        printf '%s\n' "$NEW" | as_root tee "$CMDLINE" >/dev/null
        grep -q 'dwc_otg\.speed=1' "$CMDLINE" && [ "$(grep -c '' "$CMDLINE")" = 1 ] || {
          as_root cp "$CMDLINE.before-speed1" "$CMDLINE"
          die "couldn't write $CMDLINE; put the original back from $CMDLINE.before-speed1."
        }
        say "  added dwc_otg.speed=1 to $CMDLINE (the original is $CMDLINE.before-speed1)."
        say "  Reboot the Pi for it to take effect. Every USB device, wired Ethernet included, then runs at 12 Mbit/s."
      fi
    else
      say ""
      say "  NOTE: this is a Raspberry Pi 3 Model B+. With the AIOC on it, other processes can make the USB controller miss audio"
      say "  (\"audio glitch\" in the log). Holding USB to full speed fixes that: ./setup.sh --usb-speed, then reboot."
      say "  It also limits wired Ethernet to 12 Mbit/s, which is why it is not done unasked."
    fi
    ;;
  *)
    [ "$USB_SPEED" = 0 ] || die "--usb-speed is only for a Raspberry Pi 3 Model B+ (this is: ${MODEL:-not a Raspberry Pi})."
    ;;
esac

# --- the Winlink packet modem's own settings ------------------------------------------------------------------------

# The modem (Dire Wolf) is given direwolf.env, never winlink.env, which also holds the gateway's passwords. An owner who already has
# a winlink.env gets a direwolf.env made from it once (docker/split-winlink-env.sh); one that exists is never touched.
sh ./split-winlink-env.sh

# --- which version this is ---------------------------------------------------------------------------------------

# The API image has no git, so the commit goes in as a build argument from .env (docker/update.sh does the same on every
# update). The dashboard's Updates page shows it. Not a git checkout (a downloaded copy): it says "unknown" there.
if [ "$REGISTRY" = 1 ]; then
  sh ./update.sh --registry >/dev/null || { echo "setup: couldn't switch to prebuilt images (is this a git clone of the project on GitHub?)" >&2; exit 2; }
  say "  using the project's prebuilt images ($(value .env MOR_REGISTRY), tag $(value .env MOR_TAG))"
fi
sh ./update.sh --record-only 2>/dev/null || say "  (couldn't note which version this is; the Updates page will say unknown until ./update.sh runs in a git checkout)"

# --- start -------------------------------------------------------------------------------------------------------

if [ "$START" = 1 ]; then
  PROFILE=""
  [ "$ALLSTAR" = 0 ] || PROFILE="--profile allstar"
  [ "$DMR" = 0 ] || PROFILE="$PROFILE --profile dmr"
  [ "$TIME" = 0 ] || PROFILE="$PROFILE --profile time"
  if registry_mode; then
    say "  pulling the prebuilt images and starting the containers"
  else
    say "  starting the containers (the first build takes a few minutes)"
  fi
  rc=0
  start_stack "$PROFILE" || rc=$?
  if [ "$rc" = 3 ]; then
    echo "setup: couldn't pull the prebuilt images for this commit. They may not be published yet, or this machine can't reach ghcr.io. Run ./setup.sh again without --registry to build them here, or after ./update.sh --no-registry if you already ran it with the flag." >&2
    exit 2
  fi
  [ "$rc" = 0 ] || exit "$rc"
  waited=0
  while :; do
    # shellcheck disable=SC2086
    status="$(docker compose $PROFILE ps --format '{{.Name}} {{.Status}}')"
    unhealthy="$(printf '%s\n' "$status" | grep -v '(healthy)' | grep . || true)"
    [ -n "$status" ] || unhealthy="(no container is running)"
    [ -n "$unhealthy" ] || break
    [ "$waited" -lt "${MOR_SETUP_WAIT:-240}" ] || break
    sleep 5
    waited=$((waited + 5))
  done
  say "$status"
  if [ -n "$unhealthy" ]; then
    # The rest of the script still runs: the sign-in below is shown once, and it is already saved, so it must not be lost.
    EXIT=1
    say ""
    say "setup: these are not healthy after $waited seconds:"
    printf '%s\n' "$unhealthy" | sed 's/^/  /'
    say "  Look at why with: docker compose logs --tail 50 SERVICE   (the name is the part after moreopenrepeater- and before -1)"
  fi
fi

# --- what to open -------------------------------------------------------------------------------------------------

PORT="$(value .env MOR_API_PORT)"
PORT="${PORT:-8000}"
HOST="$(value .env MOR_API_HOST)"
say ""
say "Dashboard:"
say "  on this machine:   http://localhost:$PORT"
if [ "$HOST" = "0.0.0.0" ]; then
  # The machine's own addresses, by interface so Docker's bridges (docker0, br-...) and Tailscale's are left out: they are
  # not where you would open this from. Without `ip`, every address that is not IPv6 or in Tailscale's range.
  if command -v ip >/dev/null 2>&1; then
    addresses="$(ip -4 -o addr show scope global 2>/dev/null | awk '$2 !~ /^(docker|br-|veth|virbr|cni|flannel|tailscale|lo$)/ {split($4, a, "/"); print a[1]}')"
  else
    addresses="$(hostname -I 2>/dev/null || true)"
  fi
  for ip in $addresses; do
    case "$ip" in
      *:*|100.6[4-9].*|100.[7-9]?.*|100.1[01]?.*|100.12[0-7].*) ;;  # not IPv6, not Tailscale's
      *) say "  on your network:   http://$ip:$PORT" ;;
    esac
  done
  if command -v tailscale >/dev/null 2>&1; then
    TS="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"
    [ -z "$TS" ] || say "  over Tailscale:    http://$TS:$PORT"
  else
    say "  over Tailscale:    install Tailscale on this machine and it answers on its Tailscale address too"
  fi
else
  say "  (loopback only: use \`tailscale serve --bg $PORT\` or a reverse proxy on this machine to reach it from elsewhere)"
fi
if [ -n "$GENERATED" ]; then
  say ""
  say "Sign in as:  $USER_SET  /  $GENERATED"
  say "This is the only time the password is shown. It is saved in $HERE/api.env (readable by you only)."
fi
exit "$EXIT"
