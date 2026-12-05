"""Public recording metadata for the regression suite. Comment bodies are synthetic."""

from typing import NamedTuple


class Recording(NamedTuple):
    source: str
    id: int
    title: str
    artists: tuple[str, ...]
    album: str
    seconds: int
    aliases: tuple[str, ...] = ()


class Case(NamedTuple):
    request: tuple[str, str, str, int]
    keyword: str
    recording: Recording


CASES = [
    Case(("Play On", "邓紫棋", "Play On - Single", 213), "任天堂 邓紫棋",
         Recording("netease", 3461983295, "任天堂", ("G.E.M.邓紫棋",), "任天堂", 214)),
    Case(("Play On", "Aaron Frazer", "Into The Blue", 168), "Play On Aaron Frazer",
         Recording("netease", 2135685670, "Play On", ("Aaron Frazer",), "Into The Blue", 168)),
    Case(("愿得一人心", "周深", "深深愛你", 301), "愿得一心人 周深",
         Recording("netease", 1401790402, "愿得一心人", ("周深",), "愿得一心人", 300)),
    Case(("愿得一人心", "李行亮", "中国HIFI好声音2", 277), "愿得一人心 李行亮",
         Recording("netease", 25731646, "愿得一人心", ("李行亮",), "中国HIFI好声音2", 277)),
    Case(("Against the Wind", "邓紫棋", "新的心跳", 225), "一路逆风 邓紫棋",
         Recording("netease", 36103237, "一路逆风", ("G.E.M.邓紫棋",), "新的心跳", 226)),
    Case(("Against the Wind", "Bob Seger", "Against the Wind", 334), "Against the Wind Bob Seger",
         Recording("netease", 19479805, "Against the Wind", ("Bob Seger",), "Against the Wind", 334)),
    Case(("現代的男女你如何看待", "EggPlantEgg", "我們以後要結婚", 209), "现代的男女你如何看待",
         Recording("netease", 1388181864, "现代的男女你如何看待", ("茄子蛋",), "我们以后要结婚", 210)),
    Case(("坏的好人", "A-Mei Chang", "偷故事的人", 324), "坏的好人 张惠妹",
         Recording("netease", 523046186, "坏的好人", ("张惠妹",), "偷故事的人", 324)),
    Case(("甲乙丙丁 Strangers", "李佳薇", "甲乙丙丁Strangers - Single", 210), "甲乙丙丁 (你我怎么两清)",
         Recording("netease", 3399839173, "甲乙丙丁 (你我怎么两清)", ("李佳薇",), "甲乙丙丁", 210)),
    Case(("GiiiRIP", "BIGBANG", "GiiiRIP - Single", 164), "GiiiRIP",
         Recording("qq", 742969101, "GiiiRIP", ("BIGBANG",), "GiiiRIP", 164)),
    Case(("不愛就不愛", "艾薇", "當大人", 194), "不爱就不爱",
         Recording("netease", 2695923897, "不爱就不爱", ("艾薇 Ivy",), "当大人", 195)),
    Case(("幾分之幾 (電影《花甲大人轉男孩》主題曲)", "盧廣仲 (Crowd Lu)", "幾分之幾", 228),
         "几分之几 卢广仲 (Crowd Lu)", Recording("netease", 530995517, "几分之几 (You Complete Me)",
         ("卢广仲",), "几分之几", 229, ("电影《花甲大人转男孩》主题曲",))),
    Case(("画心 (Live)", "张靓颖", "BANG THE WORLD", 365), "画心 (Live)",
         Recording("netease", 468513838, "画心 (Live)", ("张靓颖",), "BANG THE WORLD", 365)),
    Case(("夜曲 (Live)", "周杰伦", "2007世界巡回演唱会", 223), "夜曲 (Live)",
         Recording("qq", 4963126, "夜曲 (Live)", ("周杰伦",), "2007世界巡回演唱会", 223)),
    Case(("红豆", "王菲", "Eyes On Me", 262), "红豆",
         Recording("netease", 299757, "红豆", ("王菲",), "Eyes On Me", 260)),
    Case(("红豆", "王菲", "唱游", 255), "红豆",
         Recording("netease", 299936, "红豆", ("王菲",), "唱游", 256)),
    Case(("最伟大的作品", "周杰伦", "最伟大的作品", 244), "最伟大的作品",
         Recording("qq", 361947418, "最伟大的作品", ("周杰伦",), "最伟大的作品", 244)),
    Case(("Baby Steps", "Hearts2Hearts", "Lemon Tang - The 2nd Mini Album - EP", 171), "Baby Steps",
         Recording("qq", 672862766, "满是初次 (Baby Steps)", ("Hearts2Hearts",), "Lemon Tang - The 2nd Mini Album", 171)),
    Case(("VILLAIN DIES", "(G)I-DLE", "I NEVER DIE", 185), "VILLAIN DIES",
         Recording("netease", 1927417365, "VILLAIN DIES", ("i-dle",), "I NEVER DIE", 185)),
    Case(("All About U", "邓紫棋", "18...", 243), "All About U",
         Recording("netease", 234025, "All About U", ("G.E.M.邓紫棋",), "18", 243)),
    Case(("7989", "TAEYEON • KANGTA", "Baby Baby (소녀시대 Repackage)", 212), "7989",
         Recording("netease", 22735063, "7989", ("太妍", "安七炫"), "Baby Baby (소녀시대 Repackage)", 213)),
    Case(("连名带姓", "A-Mei Chang", "偷故事的人", 333), "连名带姓",
         Recording("qq", 212048594, "连名带姓", ("张惠妹",), "偷故事的人", 333)),
    Case(("SPEED DEMON", "Justin Bieber", "SWAG II (Explicit)", 211), "SPEED DEMON",
         Recording("netease", 2743481009, "SPEED DEMON", ("Justin Bieber",), "SWAG II", 212)),
    Case(("4x4xU", "Lainey Wilson", "Whirlwind (Deluxe)", 239), "4x4xU",
         Recording("netease", 2620071734, "4x4xU", ("Lainey Wilson",), "Whirlwind", 239)),
    Case(("Party", "Beyoncé", "4", 245), "Party",
         Recording("netease", 19550153, "Party", ("Beyoncé", "André 3000"), "4", 245)),
]

# Deliberately put a plausible but different concert in the first search batch.
OTHER_CONCERTS = {
    "画心 (Live) 张靓颖": Recording("netease", -101, "画心 (Live)", ("张靓颖",), "另一场巡回演唱会", 364),
    "夜曲 (Live) 周杰伦": Recording("qq", -102, "夜曲 (Live)", ("周杰伦",), "另一场巡回演唱会", 222),
}

ARTIST_DIRECTORY = {
    "EggPlantEgg": {"name": "茄子蛋", "alias": ["EggPlantEgg"]},
    "艾薇": {"name": "艾薇 Ivy", "alias": ["Ivy"]},
    "邓紫棋": {"name": "G.E.M.邓紫棋", "alias": ["G.E.M."]},
    "TAEYEON": {"name": "太妍", "alias": ["TAEYEON"]},
}
