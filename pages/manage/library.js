/* 2026-12-25：素材包。
   一个包＝一套同一形象（AI 娘）的插画。以后要加别的角色，往 assetPacks 里再推一个包就行，
   今天页的「素材包」会自己多出一张卡，不用改页面代码。 */
const assetPacks = [
  {
    "id": "dafeiyu",
    "name": "大肥鱼素材包",
    "note": "洛水的日常插画",
    "cover": "01",
    "preview": ["11", "56", "58", "83"],
    "items": [
  {
    "id": "01",
    "caption": "横幅封面·星海窗边",
    "group": "首页身份与个人空间",
    "ratio": 1.5
  },
  {
    "id": "02",
    "caption": "横幅封面·晨光书桌",
    "group": "首页身份与个人空间",
    "ratio": 1.5
  },
  {
    "id": "03",
    "caption": "横幅封面·雨天停留",
    "group": "首页身份与个人空间",
    "ratio": 1.5
  },
  {
    "id": "04",
    "caption": "头像·柔和正脸",
    "group": "首页身份与个人空间",
    "ratio": 1
  },
  {
    "id": "06",
    "caption": "个人肖像·礼裙全身",
    "group": "首页身份与个人空间",
    "ratio": 0.667
  },
  {
    "id": "07",
    "caption": "个人肖像·坐姿日常",
    "group": "首页身份与个人空间",
    "ratio": 0.667
  },
  {
    "id": "08",
    "caption": "个人空间·书桌前半身",
    "group": "首页身份与个人空间",
    "ratio": 0.667
  },
  {
    "id": "09",
    "caption": "不同心情肖像·安静",
    "group": "首页身份与个人空间",
    "ratio": 1
  },
  {
    "id": "10",
    "caption": "不同心情肖像·有一点开心",
    "group": "首页身份与个人空间",
    "ratio": 1
  },
  {
    "id": "11",
    "caption": "靠窗读小说·中景",
    "group": "阅读与学习",
    "ratio": 1.5
  },
  {
    "id": "12",
    "caption": "地毯阅读·俯视",
    "group": "阅读与学习",
    "ratio": 1.5
  },
  {
    "id": "14",
    "caption": "翻到下一页·手部特写",
    "group": "阅读与学习",
    "ratio": 1.5
  },
  {
    "id": "15",
    "caption": "读完一段·抬头回想",
    "group": "阅读与学习",
    "ratio": 0.667
  },
  {
    "id": "17",
    "caption": "电子阅读器·夜间",
    "group": "阅读与学习",
    "ratio": 0.667
  },
  {
    "id": "18",
    "caption": "读到一半留下书签",
    "group": "阅读与学习",
    "ratio": 1.5
  },
  {
    "id": "19",
    "caption": "电脑看视频·正侧中景",
    "group": "看视频与影视",
    "ratio": 1.5
  },
  {
    "id": "21",
    "caption": "看到有趣片段·忍俊不禁",
    "group": "看视频与影视",
    "ratio": 1
  },
  {
    "id": "22",
    "caption": "看到意外内容·好奇挑眉",
    "group": "看视频与影视",
    "ratio": 0.667
  },
  {
    "id": "23",
    "caption": "平板看纪录片",
    "group": "看视频与影视",
    "ratio": 1.5
  },
  {
    "id": "24",
    "caption": "戴耳机看视频",
    "group": "看视频与影视",
    "ratio": 1.5
  },
  {
    "id": "25",
    "caption": "暂停视频做记录",
    "group": "看视频与影视",
    "ratio": 1.5
  },
  {
    "id": "27",
    "caption": "和朋友一起看视频的空间感",
    "group": "看视频与影视",
    "ratio": 1.5
  },
  {
    "id": "28",
    "caption": "搜索新主题·桌面全景",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "29",
    "caption": "键盘打字·侧面近景",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "30",
    "caption": "电脑桌前整理文件",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "31",
    "caption": "画数字插画",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "32",
    "caption": "写手札·纸笔",
    "group": "电脑与创作桌面",
    "ratio": 0.667
  },
  {
    "id": "33",
    "caption": "整理照片素材",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "34",
    "caption": "耳机听音乐·闭眼片刻",
    "group": "电脑与创作桌面",
    "ratio": 0.667
  },
  {
    "id": "35",
    "caption": "麦克风前试唱",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "36",
    "caption": "整理视频剪辑时间线",
    "group": "电脑与创作桌面",
    "ratio": 1.5
  },
  {
    "id": "37",
    "caption": "电脑游戏·桌面中景",
    "group": "游戏与棋类",
    "ratio": 1.5
  },
  {
    "id": "38",
    "caption": "游戏胜利·克制开心",
    "group": "游戏与棋类",
    "ratio": 1
  },
  {
    "id": "39",
    "caption": "游戏遇到困难·认真思考",
    "group": "游戏与棋类",
    "ratio": 1.5
  },
  {
    "id": "40",
    "caption": "手柄游戏·沙发",
    "group": "游戏与棋类",
    "ratio": 1.5
  },
  {
    "id": "41",
    "caption": "掌机游戏·出行等待",
    "group": "游戏与棋类",
    "ratio": 0.667
  },
  {
    "id": "43",
    "caption": "围棋结束·复盘棋局",
    "group": "游戏与棋类",
    "ratio": 1.5
  },
  {
    "id": "45",
    "caption": "游戏后放下手柄",
    "group": "游戏与棋类",
    "ratio": 1.5
  },
  {
    "id": "46",
    "caption": "羽毛球·准备姿势",
    "group": "运动与步行",
    "ratio": 1.5
  },
  {
    "id": "47",
    "caption": "羽毛球·挥拍瞬间",
    "group": "运动与步行",
    "ratio": 1.5
  },
  {
    "id": "48",
    "caption": "羽毛球·捡球休息",
    "group": "运动与步行",
    "ratio": 0.667
  },
  {
    "id": "49",
    "caption": "运动后喝水",
    "group": "运动与步行",
    "ratio": 0.667
  },
  {
    "id": "50",
    "caption": "室内伸展·肩颈放松",
    "group": "运动与步行",
    "ratio": 1.5
  },
  {
    "id": "53",
    "caption": "城市散步·抬头看街景",
    "group": "运动与步行",
    "ratio": 0.667
  },
  {
    "id": "54",
    "caption": "上下楼梯或短途通勤",
    "group": "运动与步行",
    "ratio": 0.667
  },
  {
    "id": "55",
    "caption": "运动后系鞋带",
    "group": "运动与步行",
    "ratio": 1.5
  },
  {
    "id": "56",
    "caption": "水彩画海边",
    "group": "创作音乐兴趣",
    "ratio": 1.5
  },
  {
    "id": "57",
    "caption": "描绘花朵·近景",
    "group": "创作音乐兴趣",
    "ratio": 0.667
  },
  {
    "id": "58",
    "caption": "练习钢琴·手部与侧脸",
    "group": "创作音乐兴趣",
    "ratio": 1.5
  },
  {
    "id": "59",
    "caption": "弹吉他或简单乐器练习",
    "group": "创作音乐兴趣",
    "ratio": 1.5
  },
  {
    "id": "60",
    "caption": "整理收藏的小物件",
    "group": "创作音乐兴趣",
    "ratio": 1.5
  },
  {
    "id": "61",
    "caption": "插花·把花放进瓶中",
    "group": "创作音乐兴趣",
    "ratio": 0.667
  },
  {
    "id": "62",
    "caption": "泡茶或准备热饮",
    "group": "创作音乐兴趣",
    "ratio": 1.5
  },
  {
    "id": "63",
    "caption": "晨起拉开窗帘",
    "group": "日常起居与休息",
    "ratio": 0.667
  },
  {
    "id": "64",
    "caption": "给自己倒水",
    "group": "日常起居与休息",
    "ratio": 1.5
  },
  {
    "id": "65",
    "caption": "沙发上短暂休息",
    "group": "日常起居与休息",
    "ratio": 1.5
  },
  {
    "id": "66",
    "caption": "午后发呆·侧面肖像",
    "group": "日常起居与休息",
    "ratio": 0.667
  },
  {
    "id": "68",
    "caption": "疲倦但决定暂停",
    "group": "日常起居与休息",
    "ratio": 0.667
  },
  {
    "id": "69",
    "caption": "遇到新东西·眼神好奇",
    "group": "日常起居与休息",
    "ratio": 1
  },
  {
    "id": "70",
    "caption": "小小完成感",
    "group": "日常起居与休息",
    "ratio": 0.667
  },
  {
    "id": "79",
    "caption": "书页上的书签断点",
    "group": "活动后细节断点",
    "ratio": 1.5
  },
  {
    "id": "80",
    "caption": "视频暂停·桌面视角",
    "group": "活动后细节断点",
    "ratio": 1.5
  },
  {
    "id": "81",
    "caption": "电脑游戏暂离",
    "group": "活动后细节断点",
    "ratio": 1.5
  },
  {
    "id": "82",
    "caption": "运动后的场边物件",
    "group": "活动后细节断点",
    "ratio": 1.5
  },
  {
    "id": "83",
    "caption": "咖啡馆靠窗看书",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "84",
    "caption": "书店慢慢挑书",
    "group": "扩展场景",
    "ratio": 0.667
  },
  {
    "id": "85",
    "caption": "展览中观察画作",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "87",
    "caption": "植物旁浇水",
    "group": "扩展场景",
    "ratio": 0.667
  },
  {
    "id": "88",
    "caption": "厨房准备简单点心",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "89",
    "caption": "城市公交靠窗",
    "group": "扩展场景",
    "ratio": 0.667
  },
  {
    "id": "90",
    "caption": "旅行时看地图",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "92",
    "caption": "雪天窗边",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "94",
    "caption": "整理旅行包",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "95",
    "caption": "整理桌面后坐下",
    "group": "扩展场景",
    "ratio": 1.5
  },
  {
    "id": "96",
    "caption": "深夜保存文件后停手",
    "group": "扩展场景",
    "ratio": 1.5
  }
]
  }
];
/* 兼容老代码：images 仍然是平铺的一整份清单 */
const images = assetPacks.flatMap(p => p.items.map(x => ({ ...x, pack: p.id })));
