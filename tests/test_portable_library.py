import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from library_store import archive_copy, download_filename
from local_library import LocalLibrary
from runtime_paths import APP_DIR, default_settings, portable_path, resolve_path


class PortableLibraryTests(unittest.TestCase):
    def test_paths_are_independent_of_working_directory(self):
        previous = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            self.assertEqual(Path(resolve_path('phone')), APP_DIR / 'phone')
            self.assertEqual(portable_path(APP_DIR / 'music'), 'music')
            self.assertEqual(default_settings()['organized_dir'], 'music')
        finally:
            os.chdir(previous)

    def test_filename_preserves_version_and_removes_invalid_characters(self):
        self.assertEqual(download_filename({'singers': 'A/B', 'song_name': 'Song (DJ版)', 'ext': 'MP3'}),
                         'A_B-Song (DJ版).mp3')

    def test_copies_are_independent_and_conflicts_do_not_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inbox, library = root / 'phone', root / 'music'
            inbox.mkdir()
            source = inbox / 'Singer-Song.mp3'
            source.write_bytes(b'first')
            destination, created = archive_copy(source, library)
            self.assertTrue(created)
            self.assertEqual(Path(destination).read_bytes(), b'first')
            source.write_bytes(b'second')
            second, created = archive_copy(source, library)
            self.assertTrue(created)
            self.assertNotEqual(destination, second)
            self.assertEqual(Path(destination).read_bytes(), b'first')
            same, created = archive_copy(source, library)
            self.assertFalse(created)
            self.assertEqual(second, same)
            groups = LocalLibrary([str(library), str(inbox)]).grouped_search('Song', str(library))
            self.assertEqual(len(groups), 1)
            self.assertFalse(groups[0]['needs_review'])
            source.unlink()
            self.assertEqual(Path(second).read_bytes(), b'second')

    def test_failed_copy_keeps_source_and_removes_temporary_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'Singer-Song.mp3'
            source.write_bytes(b'downloaded')
            with patch('library_store.shutil.copyfile', side_effect=OSError('simulated disk failure')):
                with self.assertRaises(OSError):
                    archive_copy(source, root / 'library')
            self.assertEqual(source.read_bytes(), b'downloaded')
            self.assertFalse(list((root / 'library').iterdir()))


if __name__ == '__main__':
    unittest.main()
