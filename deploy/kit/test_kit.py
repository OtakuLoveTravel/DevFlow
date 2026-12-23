"""用临时数据测试备份文件和版本切换前的检查。"""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import devflow


class BackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / 'sets' / 'sample'
        (self.data / 'db').mkdir(parents=True)
        with sqlite3.connect(self.data / 'db' / 'task-center.sqlite3') as db:
            db.execute('create table users(id integer)')
            db.execute('insert into users values(1)')
        self.state = dict(release='old', data='sample')
        (self.data / 'example').write_text('最初的结果')

    def test_copy_covers_database_and_files(self):
        folder = self.root / 'copies' / devflow.snapshot(self.root, self.state)
        meta = json.loads((folder/'manifest.json').read_text())
        self.assertEqual(meta['state'], self.state)
        self.assertEqual(meta['files'], devflow.inventory(folder/'data'))
        (folder/'data'/'example').write_text('改变内容')
        self.assertNotEqual(meta['files'], devflow.inventory(folder/'data'))
        self.assertEqual((self.data/'example').read_text(), '最初的结果')

    def test_reject_symlink(self):
        (self.data/'linked').symlink_to(self.data/'example')
        with self.assertRaises(SystemExit):
            devflow.snapshot(self.root, self.state)

    def test_empty_source_is_not_valid(self):
        with self.assertRaises(SystemExit):
            devflow.checkdb(self.root)
        self.assertFalse((self.root/'db').exists())


if __name__ == '__main__':
    unittest.main()
