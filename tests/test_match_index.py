import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import comments as c


class MatchIndexTests(unittest.TestCase):
    track = ("'Til We Die", "aespa", "LEMONADE", 203)
    good = {"source": "qq", "songId": 23, "comments": [{"content": "live"}]}
    empty = {"comments": [], "total": 0, "hasMore": False}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "matches.db")
        c.initialize_index(self.path)
        self.enterContext(patch.object(c, "INDEX_PATH", self.path))

    def entry(self, instant=None):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("INSERT INTO matches VALUES(?,?,?,?,?)",
                       (c.track_key(self.track), "hot", "qq", 23, instant or int(time.time())))

    def test_learns_persistently_per_sort_and_exact_track(self):
        with patch.object(c, "search_comments", return_value=self.good) as search:
            c.get_comments(self.track, "hot", 1, 20, "")
            c.initialize_index(self.path)
            with patch.object(c, "qq_comments", return_value=self.good) as qq:
                c.get_comments(self.track, "hot", 1, 20, "")
                qq.assert_called_once_with(23, "hot", 1, 20, "")
            self.assertEqual(search.call_count, 1)
            c.get_comments(self.track, "latest", 1, 20, "")
            c.get_comments((*self.track[:3], 201), "hot", 1, 20, "")
            self.assertEqual(search.call_count, 3)

    def test_empty_or_unreachable_link_switches_to_working_source(self):
        self.entry()
        alt = dict(self.good, songId=45, source="netease")
        for failure in (self.empty, OSError("upstream offline")):
            with self.subTest(failure=failure):
                c.index_query("UPDATE matches SET source='qq',song=23", ())
                with patch.object(c, "qq_comments", side_effect=[failure]), \
                     patch.object(c, "search_comments", return_value=alt) as search:
                    self.assertEqual(c.get_comments(self.track, "hot", 1, 20, ""), alt)
                    self.assertEqual(search.call_args.kwargs["skip"], ("qq", 23))
                    self.assertEqual(c.index_query("SELECT source,song FROM matches", ()), ("netease", 45))

    def test_expired_mapping_and_flagged_match(self):
        self.entry(1)
        c.index_query("INSERT INTO excluded VALUES(?,?,?)", (c.track_key(self.track), "qq", 23))
        with patch.object(c, "search_comments", return_value=self.good) as search:
            for _ in range(2):
                self.assertEqual(c.get_comments(self.track, "hot", 1, 20, ""), self.good)
            self.assertEqual(search.call_count, 2)
