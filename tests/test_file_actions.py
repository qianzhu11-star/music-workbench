import tempfile
import unittest
from pathlib import Path
from file_actions import deletion_plan, recycle_plan, signature


class DeletePlanTests(unittest.TestCase):
    def test_library_and_renamed_identical_phone_copies_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            library, phone = root/'music', root/'phone'
            library.mkdir(); phone.mkdir()
            song, copy, other = library/'artist-song.mp3', phone/'renamed.mp3', phone/'artist-song.mp3'
            song.write_bytes(b'original recording')
            copy.write_bytes(song.read_bytes())
            other.write_bytes(b'different version!')
            plan = deletion_plan(song, library, phone)
            self.assertEqual({Path(item['path']) for item in plan}, {song,copy})
            self.assertTrue(all(path.exists() for path in (song,copy,other)))
            copy.write_bytes(b'changed')
            with self.assertRaises(ValueError): recycle_plan(plan, library, phone)
            self.assertTrue(song.exists())

    def test_wrong_root_cancel_and_empty_phone(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            library=root/'music'; library.mkdir()
            song=library/'song.wav'; song.write_bytes(b'fixture')
            outside=root/'outside.wav'; outside.write_bytes(b'fixture')
            with self.assertRaises(ValueError): deletion_plan(outside,library,root/'phone')
            with self.assertRaises(InterruptedError): deletion_plan(song,library,root/'phone',lambda:True)
            plan=deletion_plan(song,library,root/'phone')
            self.assertEqual(len(plan),1)
            self.assertEqual(tuple(plan[0]['signature']),signature(song))
