#!/usr/bin/env python3
"""Publish the next planned Linux CS2 download to node_exporter, without Steam IDs."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import time

MANIFEST = '/home/render/.steam/debian-installation/steamapps/appmanifest_730.acf'
OUT = Path('/var/lib/prometheus/node-exporter/cs2_steam_schedule.prom')
LIMIT = 65536
FIELD = re.compile(rb'^\s*"(buildid|TargetBuildID|StateFlags|ScheduledAutoUpdate)"\s+"([0-9]{1,12})"\s*$', re.M)


def scheduled(body, now):
    """Match linux_scheduled in the render updater. A partial read must not defer an alarm."""
    if len(body) > LIMIT or not body.rstrip().endswith(b'}'):
        return 0
    fields = {}
    for key, value in FIELD.findall(body):
        if key in fields:
            return 0
        fields[key] = int(value)
    build = fields.get(b'buildid', 0)
    target = fields.get(b'TargetBuildID', 0)
    flags = fields.get(b'StateFlags')
    when = fields.get(b'ScheduledAutoUpdate', 0)
    if not build or flags is None or flags & 1024:
        return 0
    pending = (target and target != build) or flags & 2
    return when if pending and now < when <= now + 12 * 3600 else 0


def read_schedule(now):
    # The Steam directory is writable by the worker. Never open its files as root.
    try:
        proc = subprocess.run(['/usr/bin/head', '-c', str(LIMIT + 1), MANIFEST],
                              user='render', group='render', extra_groups=[],
                              capture_output=True, timeout=3, check=True)
    except (OSError, KeyError, subprocess.SubprocessError):
        return 0
    return scheduled(proc.stdout, now)


def write_metrics(path, now, when):
    lines = []
    for metric, value in (('cs2_steam_scheduled_timestamp_seconds', when),
                          ('cs2_steam_checked_timestamp_seconds', now)):
        lines.extend([f'# TYPE {metric} gauge', f'{metric}{{engine="linux"}} {value}'])
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as tmp:
        tmp.write('\n'.join(lines) + '\n')
    try:
        os.chmod(tmp.name, 0o644)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


if __name__ == '__main__':
    now = int(time.time())
    write_metrics(OUT, now, read_schedule(now))
