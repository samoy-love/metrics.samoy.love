import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('collector', Path(__file__).resolve().parents[1] / 'server/monitoring-containers-collect.py')
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


class CollectorTests(unittest.TestCase):
    def test_maintenance_is_bounded_and_scoped(self):
        import json
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            marker = path / '.maintenance-cs2-api.json'
            marker.write_text(json.dumps(dict(app='cs2-api', written=100, until=700)))
            text = '\n'.join(collector.maintenance_lines(200, path))
            self.assertIn('site="https://cs.samoy.love/",target="cs2-api"', text)
            self.assertIn('engine=""} 700', text)
            self.assertNotIn('engine="linux"} 700', text)
            self.assertNotIn('} 700', '\n'.join(collector.maintenance_lines(700, path)))
            for data in (dict(app='snakes', written=100, until=700),
                         dict(app='cs2-api', written=100, until=701),
                         dict(app='cs2-api', written=1000, until=1100),
                         dict(app='cs2-api', written='100', until=700)):
                marker.write_text(json.dumps(data))
                text = '\n'.join(collector.maintenance_lines(200, path))
                self.assertIn('deploy_maintenance_collect_ok 0', text)
                self.assertNotIn('} 700', text)
            marker.write_text('{')
            self.assertIn('deploy_maintenance_collect_ok 0', collector.maintenance_lines(200, path))

    def test_cache_is_not_confused_with_working_set(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            for name, value in {'memory.current': '900', 'memory.max': '1000',
                                'memory.stat': 'inactive_file 500\nanon 300\n',
                                'memory.events': 'oom 4\noom_kill 2\n'}.items():
                (path/name).write_text(value)
            result = collector.memory_values(path)
            self.assertEqual(result['memory_working_set_bytes'], 400)
            self.assertEqual(result['oom_kills_total'], 2)
            (path/'memory.max').write_text('max')
            self.assertNotIn('memory_limit_bytes', collector.memory_values(path))

    def test_broken_docker_does_not_claim_containers_are_stopped(self):
        with patch.object(collector.subprocess, 'run', side_effect=subprocess.TimeoutExpired('docker', 5)):
            text = '\n'.join(collector.collect(1234))
        self.assertIn('monitoring_containers_collect_ok 0', text)
        self.assertNotIn('monitoring_container_running{', text)
        self.assertNotIn('memory_usage_bytes{', text)

    def test_missing_expected_containers_remain_visible(self):
        with patch.object(collector.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')):
            text = '\n'.join(collector.collect(1234))
        self.assertEqual(text.count('monitoring_container_running{'), 6)
        self.assertIn('monitoring_container_running{container="samoylove-grafana"} 0', text)
        self.assertIn('monitoring_containers_collect_ok 1', text)

    def test_failed_cgroup_read_is_unknown_not_zero_usage(self):
        responses = [subprocess.CompletedProcess([], 0, 'samoylove-grafana\n', ''),
                     subprocess.CompletedProcess([], 0, '{"name":"/samoylove-grafana","running":true,"pid":123,"restarts":0,"started":"2026-10-11T00:00:00Z"}\n', '')]
        with patch.object(collector.subprocess, 'run', side_effect=responses), patch.object(collector, 'cgroup_path', side_effect=FileNotFoundError):
            text = '\n'.join(collector.collect(1234))
        self.assertIn('monitoring_container_collect_ok{container="samoylove-grafana"} 0', text)
        self.assertNotIn('memory_usage_bytes{', text)

    def test_expected_containers_match_compose(self):
        import yaml
        config = yaml.safe_load((Path(__file__).resolve().parents[1] / 'docker-compose.yml').read_text(encoding='utf-8'))
        self.assertEqual(set(collector.NAMES), {s['container_name'] for s in config['services'].values()})


steam_spec = importlib.util.spec_from_file_location('steam_schedule', Path(__file__).resolve().parents[1] / 'server/cs2-steam-schedule.py')
steam = importlib.util.module_from_spec(steam_spec)
steam_spec.loader.exec_module(steam)


class SteamScheduleTests(unittest.TestCase):
    def manifest(self, flags=6, target=20, when=1100):
        return (f'"AppState"\n{{\n\t"buildid"\t"10"\n\t"StateFlags"\t"{flags}"\n'
                f'\t"TargetBuildID"\t"{target}"\n\t"ScheduledAutoUpdate"\t"{when}"\n}}\n').encode()

    def test_planned_update_requires_a_valid_future_time_and_a_pending_build(self):
        for flags, target, expected in ((6, 20, 1100), (6, 0, 1100), (4, 20, 1100),
                                        (4, 10, 0), (4, 0, 0), (1030, 20, 0)):
            self.assertEqual(steam.scheduled(self.manifest(flags, target), 1000), expected)
        for when in (0, 999, 1000, 44201):
            self.assertEqual(steam.scheduled(self.manifest(when=when), 1000), 0)

    def test_missing_ambiguous_or_damaged_input_never_defers_an_alarm(self):
        for data in (b'', self.manifest()[:-2], self.manifest() * 2,
                     self.manifest().replace(b'StateFlags', b'other'),
                     self.manifest().replace(b'1100', b'bad'),
                     b' ' * steam.LIMIT + self.manifest()):
            self.assertEqual(steam.scheduled(data, 1000), 0)
        for exc in (FileNotFoundError(), subprocess.TimeoutExpired('head', 3)):
            with patch.object(steam.subprocess, 'run', side_effect=exc):
                self.assertEqual(steam.read_schedule(1000), 0)

    def test_read_as_worker_and_publish_only_timestamps(self):
        result = subprocess.CompletedProcess([], 0, self.manifest())
        with patch.object(steam.subprocess, 'run', return_value=result) as reader:
            self.assertEqual(steam.read_schedule(1000), 1100)
            self.assertEqual(reader.call_args.kwargs['user'], 'render')
            self.assertEqual(reader.call_args.kwargs['extra_groups'], [])
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / 'schedule.prom'
            steam.write_metrics(out, 1000, 1100)
            self.assertIn('cs2_steam_scheduled_timestamp_seconds{engine="linux"} 1100\n', out.read_text())
            steam.write_metrics(out, 1001, 0)
            self.assertIn('cs2_steam_checked_timestamp_seconds{engine="linux"} 1001\n', out.read_text())
            self.assertNotIn('1100', out.read_text())
            self.assertEqual(list(Path(root).iterdir()), [out])
