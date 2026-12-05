#!/usr/bin/env python3
"""
Measure which Fast DDS participant IDs are in use on this computer.

With localhost-only discovery (ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST),
rmw_fastrtps announces each DDS participant (about one per ROS process) only
to the first 32 participant IDs. Two participants that both have an ID of 32
or more never discover each other, and nothing logs an error. This script
measures the IDs so a run can report how close it came to that limit.

Each participant binds a UDP metatraffic unicast port at (RTPS spec 9.6.1.1,
Fast DDS PortParameters):

    7400 + 250 * domain + 10 + 2 * participant_id

When that port is taken, Fast DDS adds 2 and tries again, so the bound port,
not the ID a process asked for, is the ID other participants must reach.

Usage (the scripts in tools/ci run it; you can too):

    tools/ci/dds_participants.py ids --domain 42           # IDs in use now
    ss -uln | tools/ci/dds_participants.py ids --domain 42 --stdin
    tools/ci/dds_participants.py watch --domain 42 --out FILE   # until stopped
    tools/ci/dds_participants.py peak FILE                 # prints "PEAK COUNT"

The sockets are read from /proc/net/udp (what `ss` reads), because the dev
image does not include `ss`. Needs only the Python standard library.
"""
import argparse
from pathlib import Path
import signal
import sys
import time

PORT_BASE = 7400
DOMAIN_GAIN = 250
METATRAFFIC_UNICAST_OFFSET = 10
PARTICIPANT_GAIN = 2
# rmw_fastrtps sets the UDP transport's maxInitialPeersRange to 32 for
# LOCALHOST discovery (rmw_fastrtps_shared_cpp/src/participant.cpp), so a
# participant announces itself to IDs 0 to 31 only.
MAX_INITIAL_PEERS = 32
# /proc/net/udp state 07 is TCP_CLOSE: a bound, unconnected socket, which is
# what `ss -uln` lists.
UNCONNECTED = '07'
PROC_FILES = ('/proc/net/udp', '/proc/net/udp6')

LIMIT_WARNING = (
    'DDS participant ID {peak} is past the localhost discovery limit (IDs 0 to {last}). '
    'Participants with IDs of {limit} or more never discover each other, so nodes can '
    'silently miss each other: for example, a lifecycle manager that cannot reach '
    'bt_navigator. Too many ROS processes are running; see "DDS discovery limit" in '
    'docs/ci.md.')


def ports_from_proc(text):
    """Return the local ports of unconnected sockets in /proc/net/udp text."""
    ports = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 4 or ':' not in fields[1] or fields[3] != UNCONNECTED:
            continue  # the header, or a connected socket
        try:
            ports.append(int(fields[1].rsplit(':', 1)[1], 16))
        except ValueError:
            continue
    return ports


def ports_from_ss(text):
    """Return the local ports in `ss -uln` output, with or without its header."""
    ports = []
    for line in text.splitlines():
        fields = line.split()
        # State Recv-Q Send-Q Local:Port Peer:Port [Process]
        if len(fields) < 5 or ':' not in fields[3]:
            continue
        try:
            ports.append(int(fields[3].rsplit(':', 1)[1]))
        except ValueError:
            continue  # the header line
    return ports


def parse_ports(text):
    """Return the local UDP ports in either /proc/net/udp or `ss -uln` text."""
    first = text.lstrip().split(None, 1)[0] if text.strip() else ''
    return ports_from_proc(text) if first == 'sl' else ports_from_ss(text)


def participant_ids(ports, domain):
    """Return the sorted participant IDs whose metatraffic port is in ports."""
    first = PORT_BASE + DOMAIN_GAIN * domain + METATRAFFIC_UNICAST_OFFSET
    ids = set()
    for port in ports:
        offset = port - first
        # Odd offsets are the user-data unicast ports (offset 11), one per participant.
        if 0 <= offset < DOMAIN_GAIN - METATRAFFIC_UNICAST_OFFSET and offset % 2 == 0:
            ids.add(offset // PARTICIPANT_GAIN)
    return sorted(ids)


def read_sockets():
    """Return the text of /proc/net/udp and /proc/net/udp6, as available."""
    text = []
    for name in PROC_FILES:
        try:
            text.append(Path(name).read_text(encoding='ascii', errors='replace'))
        except OSError:
            continue
    return '\n'.join(text)


def warning_text(peak):
    return LIMIT_WARNING.format(peak=peak, last=MAX_INITIAL_PEERS - 1, limit=MAX_INITIAL_PEERS)


def peak_of(lines):
    """Return (peak ID, most participants at once) from watch output lines; -1 if none."""
    peak, count = -1, 0
    for line in lines:
        fields = line.split('\t')
        if len(fields) < 3 or not fields[1].lstrip('-').isdigit():
            continue
        peak = max(peak, int(fields[1]))
        count = max(count, int(fields[2]))
    return peak, count


def watch(domain, out, interval_s):
    """Append one sample per interval to out until SIGINT or SIGTERM."""
    stop = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.append(True))
    warned = False
    with open(out, 'a', encoding='utf-8') as f:
        f.write('# time_s\tpeak_id\tparticipants\tids\n')
        while not stop:
            ids = participant_ids(parse_ports(read_sockets()), domain)
            peak = ids[-1] if ids else -1
            f.write(f"{time.time():.1f}\t{peak}\t{len(ids)}\t{','.join(map(str, ids))}\n")
            f.flush()
            if peak >= MAX_INITIAL_PEERS and not warned:
                warned = True
                print(f'\n*** WARNING: {warning_text(peak)} ***\n', file=sys.stderr, flush=True)
            time.sleep(interval_s)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    ids_cmd = sub.add_parser('ids', help='print the participant IDs in use now')
    ids_cmd.add_argument('--domain', type=int, required=True)
    ids_cmd.add_argument('--stdin', action='store_true',
                         help='read `ss -uln` or /proc/net/udp text from stdin')
    watch_cmd = sub.add_parser('watch', help='sample the IDs until stopped')
    watch_cmd.add_argument('--domain', type=int, required=True)
    watch_cmd.add_argument('--out', required=True, help='file to append samples to')
    watch_cmd.add_argument('--interval', type=float, default=2.0, help='seconds between samples')
    peak_cmd = sub.add_parser('peak', help='print "PEAK COUNT" from a watch file')
    peak_cmd.add_argument('file')
    warn_cmd = sub.add_parser('warning', help='print the limit warning for an ID')
    warn_cmd.add_argument('peak', type=int)
    args = parser.parse_args(argv)

    if args.command == 'ids':
        text = sys.stdin.read() if args.stdin else read_sockets()
        print(' '.join(map(str, participant_ids(parse_ports(text), args.domain))))
    elif args.command == 'watch':
        watch(args.domain, args.out, args.interval)
    elif args.command == 'peak':
        try:
            lines = Path(args.file).read_text(encoding='utf-8').splitlines()
        except OSError:
            lines = []
        print(*peak_of(lines))
    elif args.command == 'warning':
        print(warning_text(args.peak))
    return 0


if __name__ == '__main__':
    sys.exit(main())
