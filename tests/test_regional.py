import unittest
from unittest.mock import patch
import comments as c


class RegionalMatching(unittest.TestCase):
    def test_localized_recording_uses_same_store_id_and_edition(self):
        track = ('The Hoarder', 'Hebe Tien', 'The Land of Maybe', 245)
        original = dict(kind='song',trackName=track[0],artistName=track[1],collectionName=track[2],
                        artistId=7,trackId=42,trackTimeMillis=245512)
        local = dict(original,trackName='值得纪念的垃圾',artistName='田馥甄',collectionName='要去什么地方')
        for items, second, expected in [([original],[local],True),
                                         ([original,dict(original,trackId=92)],[],False),
                                         ([original],[dict(local,artistId=8)],False)]:
            c.regional_names.cache_clear()
            with patch.object(c,'catalog_page',side_effect=[items,second]):
                self.assertEqual(bool(c.regional_names(*track)),expected)

    def test_soundtrack_feature_and_versions(self):
        track=('小美满 (电影《热辣滚烫》热辣陪伴曲)','周深','小美满 - Single',214)
        self.assertTrue(c.recording_agrees(track,'小美满',['周深'],'小美满',214.2))
        self.assertFalse(c.recording_agrees(track,'小美满 (伴奏)',['周深'],'小美满',214.2))
        duet=('MR.SAYLESS (feat. 黄格雷)','THOME','SAYLESS MIXTAPE VOL.1',174)
        self.assertTrue(c.recording_agrees(duet,'MR.SAYLESS',['THOME','黄格雷'],duet[2],174.3))
        self.assertFalse(c.recording_agrees(duet,'MR.SAYLESS',['THOME'],duet[2],174.3))
        self.assertFalse(c.recording_agrees(duet,'MR.SAYLESS (Remix)',['THOME','黄格雷'],duet[2],174.3))
