# -*- coding: utf-8 -*-
"""搜索工具包入口。

为什么不用 `python -m search_toolkit.cli`：
本机 Python 是嵌入式发行版，E:\\BotLauncher\\python\\python310._pth 锁死了 sys.path，
`-m` 和 PYTHONPATH 都绕不过去（_pth 里的 "." 是相对解释器目录，不是当前目录）。
所以这里手动把脚本所在目录塞进 sys.path，再调 CLI。

用法：
    python search.py web 伊丽莎白鼠 黑喂狗
    python search.py bili --kind hotword
    python search.py feed --group 游戏 --limit 5
    python search.py image 1girl cat_ears --limit 5
    python search.py music --limit 5
    python search.py weather 101010100
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from search_toolkit.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
