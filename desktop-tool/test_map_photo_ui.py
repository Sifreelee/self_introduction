"""地图照片按当前相册浏览，跨相册勾选、上限和保存保持一致。"""
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import app


class MapPhotoUITests(unittest.TestCase):
    def setUp(self):
        work = Path(__file__).parent / '.test-work'
        work.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=str(work))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for folder in ('js', 'css', 'assets'):
            (self.root / folder).mkdir()
        (self.root / 'index.html').write_text('<script src="js/journey-config.js"></script>', encoding='utf-8')
        (self.root / 'css/style.css').write_text(':root{}', encoding='utf-8')
        albums = []
        for season in ('夏', '秋'):
            albums.append({'city': '中国 北京之' + season, 'photos': [
                {'src': 'assets/%s%d.jpg' % (season, i), 'title': '北京%s景%d' % (season, i)}
                for i in range(6)]})
        albums.append({'city': '空相册', 'photos': []})
        data = {'cities': ['北京'], 'photos': albums}
        (self.root / 'js/data.js').write_text('const SITE_DATA = ' + json.dumps(data, ensure_ascii=False) + ';', encoding='utf-8')
        for album in albums:
            for photo in album['photos']:
                app.Image.new('RGB', (20, 20)).save(str(self.root / photo['src']))
        config = {'cityAlbums': {'北京': [a['city'] for a in albums]},
                  'cityPhotos': {'北京': ['assets/夏0.jpg', 'assets/秋0.jpg']},
                  'cityPhotoSlots': {'北京': ['assets/夏0.jpg', 'assets/秋0.jpg'] + [''] * 7}}
        (self.root / 'js/journey-config.js').write_text('window.JOURNEY_CONFIG = ' + json.dumps(config, ensure_ascii=False) + ';', encoding='utf-8')
        state = patch.object(app, 'STATE', self.root / 'state')
        state.start()
        self.addCleanup(state.stop)
        self.ui = app.App(maintenance=False)
        self.addCleanup(self.destroy_ui, self.ui)
        self.errors = []
        self.ui.error = lambda error: self.errors.append(str(error))
        self.ui.report_callback_exception = lambda kind, error, tb: self.errors.append(str(error))
        self.ui.site.set(str(self.root))
        self.ui.refresh_site()
        self.ui.tabs.select(8)
        self.ui.update()

    def destroy_ui(self, ui):
        ui.update_idletasks()
        for timer in ui.tk.splitlist(ui.tk.call('after', 'info')):
            ui.after_cancel(timer)
        ui.destroy()

    def browse(self, index):
        tree = self.ui.map_albums
        tree.see(str(index))
        self.ui.update()
        x, y, width, height = tree.bbox(str(index))
        tree.toggle_row(SimpleNamespace(keysym='??', x=x + 85, y=y + height // 2))
        self.ui.update()
        self.assertFalse(self.errors, self.errors)

    def check(self, index):
        self.ui.map_photos.focus(str(index))
        self.ui.map_photos.toggle_row(SimpleNamespace(keysym='space'))
        self.ui.update()

    def test_browse_preserves_hidden_selections_and_saved_status(self):
        self.browse(1)
        self.assertEqual({p['album'] for p in self.ui.map_photo_options}, {'中国 北京之秋'})
        self.assertEqual(self.ui.map_photos.curselection(), (0,))
        self.assertEqual(self.ui.map_selected_count.get(), '已选 2 张 / 9 张')
        names = '\n'.join(self.ui.map_selected_names.get(0, 'end'))
        self.assertIn('北京夏景0', names)
        self.assertIn('北京秋景0', names)
        self.assertIn('已保存', self.ui.map_selection_status.get())
        self.assertEqual(self.ui.map_slots[:2], ['assets/夏0.jpg', 'assets/秋0.jpg'])
        self.browse(2)
        self.assertEqual(self.ui.map_photo_options, [])
        self.assertEqual(len(self.ui.map_selected_photos), 2)
        self.assertIn('已保存', self.ui.map_selection_status.get())
        self.browse(0)
        self.assertEqual(self.ui.map_photos.curselection(), (0,))

    def test_limit_is_shared_across_albums_and_saving_keeps_hidden_photos(self):
        for index in range(1, 6):
            self.check(index)
        self.browse(1)
        self.check(1)
        self.check(2)
        self.assertEqual(len(self.ui.map_selected_photos), 9)
        self.check(3)
        self.assertEqual(self.ui.map_photos.curselection(), (0, 1, 2))
        self.assertEqual(len(self.ui.map_selected_photos), 9)
        self.assertEqual(sum(bool(src) for src in self.ui.map_slots), 9)
        self.ui.save_map_city()
        end = time.monotonic() + 10
        while self.ui.busy and time.monotonic() < end:
            self.ui.update()
            time.sleep(.02)
        self.assertFalse(self.ui.busy)
        self.assertFalse(self.errors, self.errors)
        saved = app.featured.read_map_city(self.root, '北京')
        self.assertEqual(len(saved['photos']), 9)
        self.assertIn('assets/夏5.jpg', saved['photos'])
        self.assertIn('assets/秋2.jpg', saved['photos'])
        self.assertIn('已保存', self.ui.map_selection_status.get())
        reopened = app.App(maintenance=False)
        try:
            self.assertEqual(len(reopened.map_selected_photos), 9)
            self.assertIn('北京秋景2', '\n'.join(reopened.map_selected_names.get(0, 'end')))
        finally:
            self.destroy_ui(reopened)

    def test_uncheck_album_removes_only_its_photos_and_slots(self):
        self.ui.map_albums.focus('0')
        self.ui.map_albums.toggle_row(SimpleNamespace(keysym='space'))
        self.browse(1)
        self.assertEqual(self.ui.map_selected_photos, ['assets/秋0.jpg'])
        self.assertEqual(self.ui.map_slots[:2], ['', 'assets/秋0.jpg'])
        self.check(0)
        self.assertEqual(self.ui.map_selected_photos, [])
        self.browse(0)
        self.check(2)
        self.assertIn(0, self.ui.map_albums.curselection())
        self.assertEqual(self.ui.map_selected_photos, ['assets/夏2.jpg'])
        self.assertIn('北京夏景2', '\n'.join(self.ui.map_selected_names.get(0, 'end')))

    def test_click_selected_name_previews_photo_from_another_album(self):
        self.browse(1)
        before = self.ui.map_selection_signature()
        with patch.object(self.ui, 'show_map_photo', wraps=self.ui.show_map_photo) as preview:
            self.ui.map_selected_names.selection_set(0)
            self.ui.map_selected_names.event_generate('<<ListboxSelect>>')
            self.ui.update()
            preview.assert_called_once_with('assets/夏0.jpg')
        self.assertTrue(self.ui.map_photo_preview.cget('image'))
        self.assertEqual(self.ui.map_albums.focus(), '1')
        self.assertEqual({p['album'] for p in self.ui.map_photo_options}, {'中国 北京之秋'})
        self.assertEqual(self.ui.map_selection_signature(), before)

    def test_names_and_save_controls_fit_minimum_window_size(self):
        self.ui.geometry('1040x780')
        self.ui.update()
        self.assertTrue(self.ui.map_selected_names.winfo_ismapped())
        self.assertGreater(self.ui.map_selected_names.winfo_height(), 20)
        self.assertTrue(self.ui.map_confirm_selection.winfo_ismapped())
        self.assertTrue(self.ui.map_slots_button.winfo_ismapped())
        page = self.ui.tabs.nametowidget(self.ui.tabs.tabs()[8])
        buttons = [child for frame in page.winfo_children() for child in frame.winfo_children()
                   if isinstance(child, app.ttk.Button) and child.cget('text') == '保存选取结果']
        self.assertEqual(len(buttons), 1)
        self.assertTrue(buttons[0].winfo_ismapped())

    def test_slots_can_choose_photos_outside_current_album(self):
        self.browse(1)
        self.ui.edit_map_slots()
        window = next(w for w in self.ui.winfo_children() if isinstance(w, app.tk.Toplevel))
        def descendants(parent):
            for child in parent.winfo_children():
                yield child
                yield from descendants(child)
        combos = [w for w in descendants(window) if isinstance(w, app.ttk.Combobox)]
        self.assertEqual(combos[0].current(), 1)
        self.assertEqual(combos[1].current(), 7)
        combos[0].current(2)
        button = next(w for w in descendants(window) if isinstance(w, app.ttk.Button) and w.cget('text') == '应用位置选择')
        button.invoke()
        self.assertEqual(self.ui.map_slots[:2], ['assets/夏1.jpg', 'assets/秋0.jpg'])
        self.assertEqual(self.ui.map_photos.curselection(), (0,))
        self.assertEqual(set(self.ui.map_selected_photos), {'assets/夏1.jpg', 'assets/秋0.jpg'})


if __name__ == '__main__':
    unittest.main()
