# comment-gen

离线根据 --topic 生成 4 条中文短评论候选，每条一行。
语气用 --tone 选择 neutral/positive/negative，默认 neutral。
示例：python comment_gen.py --topic '新功能上线' --tone positive
纯模板组合，不联网；空主题会报错并以非 0 退出。

> 这个工具是 AI 写的。用 `python cli.py --help` 看用法；删掉这个目录就等于撤销。
