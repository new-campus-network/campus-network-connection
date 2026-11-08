"""Bounded sidecar idle baseline; not a full-app or long-term NFR verdict."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from check_network_state_lifecycle import Client, ROOT


def cpu_seconds(value):
    days, _, clock = value.rpartition('-')
    parts = clock.split(':')
    return int(days or 0) * 86400 + sum(float(part) * 60 ** index for index, part in enumerate(reversed(parts)))


def snapshot(root_pid):
    rows = {}
    for line in subprocess.check_output(['ps', '-axo', 'pid=,ppid=,time=,rss='], text=True).splitlines():
        pid, parent, cpu, rss = line.split()
        rows[int(pid)] = (int(parent), cpu_seconds(cpu), int(rss) * 1024)
    included = {root_pid}
    while True:
        extra = {pid for pid, (parent, _, _) in rows.items() if parent in included} - included
        if not extra:
            break
        included.update(extra)
    return {pid: rows[pid][1:] for pid in included if pid in rows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sidecar', type=Path)
    parser.add_argument('--seconds', type=int, default=120)
    parser.add_argument('--output', type=Path, default=Path('build/service-idle-baseline.json'))
    args = parser.parse_args()
    if sys.platform != 'darwin' or not 30 <= args.seconds <= 3600:
        parser.error('macOS only; duration must be 30..3600 seconds')
    command = [str(args.sidecar.resolve())] if args.sidecar else [sys.executable, '-m', 'backend.service']
    with tempfile.TemporaryDirectory(prefix='network-idle-') as folder:
        client = Client(Path(folder), command)
        try:
            status = client.request('GET', '/v1/status')
            client.request('PUT', '/v1/scene', {'scene': 'home', 'expectedRevision': status['sceneRevision']})
            initial = snapshot(client.process.pid)
            maxima = {pid: cpu for pid, (cpu, _) in initial.items()}
            started = time.monotonic()
            peak_rss = 0
            samples = 0
            while time.monotonic() - started < args.seconds:
                if client.process.poll() is not None:
                    raise RuntimeError('Service exited during measurement')
                current = snapshot(client.process.pid)
                peak_rss = max(peak_rss, sum(rss for _, rss in current.values()))
                for pid, (cpu, _) in current.items():
                    maxima[pid] = max(maxima.get(pid, 0), cpu)
                samples += 1
                time.sleep(min(2, max(0, args.seconds - (time.monotonic() - started))))
            duration = time.monotonic() - started
            cpu = sum(max(0, value - initial.get(pid, (0, 0))[0]) for pid, value in maxima.items())
            result = {'scope': 'isolated_service_home_idle', 'platform': sys.platform,
                      'mode': 'frozen' if args.sidecar else 'source', 'durationSeconds': round(duration, 2),
                      'sampleCount': samples, 'observedCpuSeconds': round(cpu, 3),
                      'observedSingleCoreCpuPercent': round(100 * cpu / duration, 3),
                      'peakSummedRssBytes': peak_rss, 'cloudEnabled': False,
                      'fullAppNfrVerdict': 'not_evaluated', 'networkBytesMeasured': False,
                      'limitations': ['Excludes desktop/WebView.', 'Summed RSS double-counts shared pages; not physical footprint.',
                                      'Sampling can miss short-lived worker CPU.', 'Short idle baseline does not prove long-term limits.']}
        finally:
            client.close()
    result['sourceCommit'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    result['worktreeDirty'] = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
