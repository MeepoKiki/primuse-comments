import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import urlopen

import comments
from catalog import ARTIST_DIRECTORY, CASES, OTHER_CONCERTS, Recording


class Catalog:
    """Simulate only platform I/O. Use the real matcher, adapters, cursors and HTTP handler."""

    def __init__(self):
        self.rows = {}
        self.searches = []
        self.empty_comment_ids = set()
        for case in CASES:
            self.rows.setdefault(case.keyword, []).append(case.recording)
        for query, candidate in OTHER_CONCERTS.items():
            self.rows[query] = [candidate]

    def search(self, source, query):
        self.searches.append((source, query))
        return [r for r in self.rows.get(query, []) if r.source == source]

    def netease(self, path, **p):
        if path == "cloudsearch":
            if p["type"] == 100:
                entry = ARTIST_DIRECTORY.get(p["keywords"])
                return {"result": {"artists": [entry] if entry else []}}
            songs = [{"id": r.id, "name": r.title, "ar": [{"name": a} for a in r.artists],
                      "al": {"name": r.album}, "dt": r.seconds * 1000, "alia": list(r.aliases)}
                     for r in self.search("netease", p["keywords"])]
            return {"result": {"songs": songs}}
        if path != "comment/new":
            raise AssertionError(path)
        sort = {2: "hot", 3: "latest"}[p["sortType"]]
        page = p["pageNo"]
        assert p["cursor"] == ("0" if page == 1 else "101")
        body = f"{p['id']}/{sort}/{page}"
        rows = [] if p["id"] in self.empty_comment_ids else [{"content": body, "time": 102 - page}]
        return {"data": {"comments": rows, "hasMore": page == 1, "cursor": "101", "totalCount": 2}}

    def qq(self, endpoint, params):
        if endpoint.endswith("/client_search_cp"):
            if params["t"] == 9:
                return {"data": {"singer": {"list": []}}}
            rows = [{"songid": r.id, "songname": r.title, "singer": [{"name": a} for a in r.artists],
                     "albumname": r.album, "interval": r.seconds} for r in self.search("qq", params["w"])]
            return {"data": {"song": {"list": rows}}}
        assert endpoint.endswith("/musicu.fcg")
        request = json.loads(params["data"])["req"]
        sort = {"GetHotCommentList": "hot", "GetNewCommentList": "latest"}[request["method"]]
        p = request["param"]
        page = p["PageNum"] + 1
        assert p["LastCommentSeqNo"] == ("" if page == 1 else "201")
        row = {"CmId": page, "Content": f"{p['BizId']}/{sort}/{page}", "PubTime": 102 - page, "SeqNo": 200 + page}
        listing = {"Comments": [row], "HasMore": page == 1, "Total": 2}
        return {"req": {"code": 0, "data": {"CommentList": listing}}}


class CommentsRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), comments.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.catalog = Catalog()
        for resolver in (comments.resolve_candidates, comments.resolve_qq_candidates, comments.artist_aliases):
            resolver.cache_clear()
        for name, stub in (("api", self.catalog.netease), ("qq_request", self.catalog.qq)):
            mock = patch.object(comments, name, stub)
            mock.start()
            self.addCleanup(mock.stop)

    def fetch(self, track, sort="hot", page=1, cursor=""):
        title, artist, album, duration = track
        query = urlencode(dict(title=title, artist=artist, album=album, duration=duration,
                               sort=sort, page=page, cursor=cursor, limit=5))
        url = f"http://127.0.0.1:{self.server.server_port}/primuse/comments?{query}"
        with urlopen(url, timeout=5) as response:
            return json.load(response)

    def test_historical_tracks_both_sorts_and_pages(self):
        for case in CASES:
            for sort in ("hot", "latest"):
                with self.subTest(track=case.request, sort=sort):
                    first = self.fetch(case.request, sort)
                    self.assertTrue(first["hasMore"])
                    search_count = len(self.catalog.searches)
                    second = self.fetch(case.request, sort, page=2, cursor=first["nextCursor"])
                    self.assertEqual(search_count, len(self.catalog.searches), "page 2 searched again")
                    self.assertFalse(second["hasMore"])
                    for page, result in enumerate((first, second), 1):
                        self.assertEqual((result["source"], result["songId"]), (case.recording.source, case.recording.id))
                        self.assertEqual(result["comments"][0]["content"], f"{case.recording.id}/{sort}/{page}")

    def test_wrong_artist_and_incomplete_duet(self):
        for request in [("坏的好人", "另一位歌手", "偷故事的人", 324),
                        ("7989", "TAEYEON • 另一位歌手", "Baby Baby (소녀시대 Repackage)", 212)]:
            # Make a plausible candidate visible even under the incorrect query.
            self.catalog.rows[request[0]] = [case.recording for case in CASES if case.request[0] == request[0]]
            with self.subTest(track=request):
                self.assertEqual(self.fetch(request)["comments"], [])

    def test_empty_search_can_recover_and_empty_netease_falls_back_to_qq(self):
        case = next(c for c in CASES if c.request[0] == "GiiiRIP")
        del self.catalog.rows[case.keyword]
        self.assertEqual(self.fetch(case.request)["comments"], [])
        upstream = Recording("netease", -103, "GiiiRIP", ("BIGBANG",), "GiiiRIP", 164)
        self.catalog.rows[case.keyword] = [upstream, case.recording]
        self.catalog.empty_comment_ids.add(upstream.id)
        result = self.fetch(case.request)
        self.assertEqual((result["source"], result["songId"]), ("qq", case.recording.id))
