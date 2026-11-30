"""真实视频编码和配置写入回归检查，临时产物限定在非 C 盘。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import core
import video_tools as video


class VideoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent.parent
        temporary = self.root / 'desktop-tool/.test-work'
        temporary.mkdir(exist_ok=True)
        self.work = tempfile.TemporaryDirectory(prefix='video-', dir=str(temporary))
        self.addCleanup(self.work.cleanup)
        self.folder = Path(self.work.name)
        self.source = self.root / 'assets/videos/moment-001-web.mp4'

    def test_preserve_browser_ready_source_and_generate_poster(self):
        before = core.digest(self.source)
        result = video.compress(self.source, self.folder / 'web.mp4', self.folder)
        self.assertLess(result['size'], video.MAX_BYTES)
        self.assertEqual(result['width'], 1280)
        self.assertEqual(core.digest(self.source), before)
        video.poster(result['path'], self.folder / 'poster.jpg', self.folder)
        self.assertGreater((self.folder / 'poster.jpg').stat().st_size, 1000)
        self.assertEqual(list((self.folder / 'temp').iterdir()), [])

    def test_two_pass_respects_actual_file_size(self):
        stages = []
        result = video.compress(self.source, self.folder / 'bounded.mp4', self.folder,
                                max_bytes=80_000, progress=lambda stage, *args: stages.append(stage))
        self.assertLess(result['size'], 80_000)
        self.assertTrue(any('第二次编码' in stage for stage in stages))

    def test_existing_file_never_overwritten(self):
        target = self.folder / 'existing.mp4'
        target.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            video.compress(self.source, target, self.folder)
        self.assertEqual(target.read_bytes(), b'keep')

    def test_metadata_round_trip_and_concurrent_edit_guard(self):
        (self.folder / 'assets').mkdir()
        (self.folder / 'js').mkdir()
        (self.folder / 'assets/test.mp4').write_bytes(b'video')
        (self.folder / 'index.html').write_text('<script src="js/video-config.js?v=old"></script>', encoding='utf-8')
        old = video.read_catalog(self.folder)
        entry = {'title': '秋日', 'description': '一段日常', 'location': '拍摄地', 'src': 'assets/test.mp4'}
        video.save_catalog(self.folder, old, [entry])
        self.assertEqual(video.read_catalog(self.folder)['config']['videos'], [entry])
        self.assertNotIn('?v=old', (self.folder / 'index.html').read_text())
        before = (self.folder / video.CONFIG).read_bytes()
        with self.assertRaises(ValueError):
            video.save_catalog(self.folder, old, [])
        self.assertEqual((self.folder / video.CONFIG).read_bytes(), before)

    def deletion_catalog(self):
        (self.folder / 'assets/videos').mkdir(parents=True)
        (self.folder / 'js').mkdir()
        (self.folder / 'index.html').write_text('<script src="js/video-config.js?v=old"></script>', encoding='utf-8')
        self.original = self.folder / '原视频.mp4'
        self.original.write_bytes(b'original')
        entries = []
        for name in ('first', 'second'):
            entry = {'title': name, 'src': 'assets/videos/' + name + '.mp4',
                     'poster': 'assets/videos/' + name + '.jpg'}
            for field in ('src', 'poster'):
                (self.folder / entry[field]).write_bytes(name.encode())
            entries.append(entry)
        return video.save_catalog(self.folder, video.read_catalog(self.folder), entries)

    def test_delete_compressed_files_preserves_source_and_other_entries(self):
        catalog = self.deletion_catalog()
        result = video.delete_video(self.folder, catalog, 0)
        self.assertEqual(result['config']['videos'], catalog['config']['videos'][1:])
        self.assertEqual(self.original.read_bytes(), b'original')
        for field in ('src', 'poster'):
            self.assertFalse((self.folder / catalog['config']['videos'][0][field]).exists())
            self.assertEqual((self.folder / catalog['config']['videos'][1][field]).read_bytes(), b'second')
        self.assertEqual(list((self.folder / 'assets/videos').glob('.delete-video-*')), [])
        video.delete_video(self.folder, result, 0)
        self.assertEqual(video.read_catalog(self.folder)['config']['videos'], [])
        self.assertEqual(list((self.folder / 'assets/videos').iterdir()), [])

    def test_delete_preserves_shared_and_outside_files(self):
        catalog = self.deletion_catalog()
        entries = catalog['config']['videos']
        entries[1]['poster'] = entries[0]['poster']
        catalog = video.save_catalog(self.folder, catalog, entries)
        shared = self.folder / entries[0]['poster']
        video.delete_video(self.folder, catalog, 0)
        self.assertEqual(shared.read_bytes(), b'first')
        catalog = video.read_catalog(self.folder)
        catalog['config']['videos'][0]['poster'] = self.original.name
        catalog = video.save_catalog(self.folder, catalog, catalog['config']['videos'])
        video.delete_video(self.folder, catalog, 0)
        self.assertEqual(self.original.read_bytes(), b'original')

    def test_delete_stale_selection_preserves_every_file(self):
        old = self.deletion_catalog()
        entries = list(reversed(old['config']['videos']))
        video.save_catalog(self.folder, old, entries)
        before = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        with self.assertRaisesRegex(ValueError, '重新读取'):
            video.delete_video(self.folder, old, 0)
        self.assertEqual({p: p.read_bytes() for p in before}, before)

    def test_delete_write_failure_restores_files_and_catalog(self):
        catalog = self.deletion_catalog()
        before = {p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}
        atomic = core.atomic
        failed = []
        def fail_html_once(path, data):
            if Path(path).name == 'index.html' and not failed:
                failed.append(True)
                raise OSError('simulated write failure')
            return atomic(path, data)
        with patch.object(core, 'atomic', side_effect=fail_html_once):
            with self.assertRaisesRegex(OSError, 'simulated'):
                video.delete_video(self.folder, catalog, 0)
        self.assertEqual({p: p.read_bytes() for p in self.folder.rglob('*') if p.is_file()}, before)

    def test_delete_missing_files_and_invalid_selection(self):
        catalog = self.deletion_catalog()
        for field in ('src', 'poster'):
            (self.folder / catalog['config']['videos'][0][field]).unlink()
        for index in (-1, 2, None):
            with self.assertRaises(ValueError):
                video.delete_video(self.folder, catalog, index)
        result = video.delete_video(self.folder, catalog, 0)
        self.assertEqual(result['config']['videos'], catalog['config']['videos'][1:])


if __name__ == '__main__':
    unittest.main()
