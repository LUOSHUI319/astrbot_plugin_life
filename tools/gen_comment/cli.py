#!/usr/bin/env python3
'''生成中文短评论候选：离线模板组合，不联网。'''
import argparse
import sys

TEMPLATES = {
    'neutral': {
        'lead': ['关于{topic}，', '就{topic}来说，', '说到{topic}，', '{topic}这件事，'],
        'mid': ['目前看还有不少讨论空间', '关键还是看实际落地效果', '不同场景下结论可能不一样', '总体上值得保持关注'],
        'tail': ['，先观察一阵再说。', '，理性看待就好。', '，后续可以再看看。', '，不必急着下结论。'],
    },
    'positive': {
        'lead': ['{topic}这点确实不错，', '不得不说，{topic}挺让人眼前一亮的，', '关于{topic}，', '{topic}给我的感觉是，'],
        'mid': ['整体体验比较舒服', '方向是对的，完成度也不错', '有不少值得肯定的地方', '看得出是用了心的'],
        'tail': ['，继续保持就好。', '，希望后面越来越稳。', '，这点值得点赞。', '，期待更多好消息。'],
    },
    'negative': {
        'lead': ['{topic}这块，', '说实话，{topic}让我有点失望，', '关于{topic}，', '就{topic}而言，'],
        'mid': ['细节上还有明显不足', '实际体验没有预期那么好', '有些地方处理得不够到位', '问题还是比较明显的'],
        'tail': ['，希望能尽快改进。', '，建议再打磨打磨。', '，目前不太推荐。', '，有待进一步优化。'],
    },
}

def build(topic, tone):
    t = TEMPLATES[tone]
    leads, mids, tails = t['lead'], t['mid'], t['tail']
    out, seen = [], set()
    for i in range(len(leads)):
        lead = leads[i].format(topic=topic)
        mid = mids[(i + 1) % len(mids)].format(topic=topic)
        tail = tails[(i + 2) % len(tails)].format(topic=topic)
        s = lead + mid + tail
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out

def main(argv=None):
    p = argparse.ArgumentParser(description='根据主题生成几条中文短评论候选（离线模板组合，不联网）。')
    p.add_argument('--topic', required=True, help='评论对象，例如：新版本发布')
    p.add_argument('--tone', choices=['neutral', 'positive', 'negative'], default='neutral', help='语气，默认 neutral')
    args = p.parse_args(argv)
    topic = args.topic.strip()
    if not topic:
        print('错误：--topic 不能为空。', file=sys.stderr)
        return 2
    for line in build(topic, args.tone):
        print(line)
    return 0

if __name__ == '__main__':
    sys.exit(main())
