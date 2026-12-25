# video-ask

video-ask 把一句话 prompt（可选一段视频）发给视觉模型，并把接口返回的原始 JSON 打到 stdout。
用法：`video-ask '这段视频讲了什么' --video https://example.com/a.mp4`（prompt 可省略，默认问视频里发生了什么）。
--video 支持 http(s) URL、data: URI 或本地文件（本地文件会转成 base64 data URI，超过 --max-mb 默认 20MB 直接报错退出）。
模型名显式放在请求体里，用 --model 改（默认 qwen-vl-max）；端点用 --base-url 改（默认 DashScope 兼容模式，自动补 /chat/completions）。
API key 取 $DASHSCOPE_API_KEY 或 $OPENAI_API_KEY，也可 --api-key 传；请求超时 120 秒，失败时把错误原文打到 stderr 并以非 0 退出。
注意：不同的网关对视频字段的格式要求不一样，这里固定用 OpenAI 兼容的 video_url + text 两段式 content；如果某个网关只接受字符串 content，就不要传 --video。

> 这个工具是 AI 写的。用 `python cli.py --help` 看用法；删掉这个目录就等于撤销。
