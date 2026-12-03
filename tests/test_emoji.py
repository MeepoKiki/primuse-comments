import unittest
from copy import deepcopy
from unittest.mock import patch

import comments


class CommentEmojiTests(unittest.TestCase):
    def test_netease_page_renders_only_body_and_reply_text(self):
        row = {
            "commentId": 19, "time": 124, "likedCount": 3,
            "user": {"nickname": "[强]"}, "content": "[强][爆笑]\n[爱心]",
            "beReplied": [{"content": "[大哭]", "user": {"nickname": "[大哭]"}}],
        }
        expected = deepcopy(row)
        expected["content"] = "👍🤣\n❤️"
        expected["beReplied"][0]["content"] = "😭"
        data = {"data": {"comments": [row], "hasMore": True, "cursor": "42", "totalCount": 7}}
        with patch.object(comments, "api", return_value=data):
            for sort in ("hot", "latest"):
                with self.subTest(sort=sort):
                    page = comments.netease_comments_page(12, sort, 2, 5, "23")
                    self.assertEqual(page, {"source": "netease", "songId": 12, "comments": [expected],
                                             "hasMore": True, "nextCursor": "ne:12:42", "total": 7})

    def test_preserves_urls_unknown_markers_and_unicode_sequences(self):
        literal = "HTTPS://example.com/a(b)/[强] [VIP] [音频] [未知] 👩🏽‍🎓 🇨🇳 ❤️"
        rendered = comments.render_netease_emojis(literal + " [强]")
        self.assertEqual(rendered, literal + " 👍")
        self.assertEqual(comments.render_netease_emojis(rendered), rendered)

    def test_qq_content_is_preserved(self):
        body = "[强] [音频] 👨‍👩‍👧‍👦"
        listing = {"Comments": [{"Content": body, "CmId": 10, "PubTime": 5, "SeqNo": 7}],
                   "Total": 1, "HasMore": False}
        with patch.object(comments, "qq_request", return_value={"req": {"code": 0, "data": {"CommentList": listing}}}):
            for sort in ("hot", "latest"):
                with self.subTest(sort=sort):
                    page = comments.qq_comments(12, sort, 1, 5, "")
                    self.assertEqual(page["comments"][0]["content"], body)
