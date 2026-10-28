"""Small synthetic spelling audit. Not user speech, training, or an accuracy claim."""
import argparse
import asyncio
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Engine'))
from voicedock import context_correction as correction, llm
from voicedock.models import compute

CASES = [
 ('english_name','请打开 VoiceDog 开始工作。后面确认软件名称拼作 VoiceDock，是本地语音工作站。','请打开 VoiceDock 开始工作。后面确认软件名称拼作 VoiceDock，是本地语音工作站。'),
 ('english_spelling','我在测试 classfication 的拼写，后面这个英文词是 classification，意思是分类。','我在测试 classification 的拼写，后面这个英文词是 classification，意思是分类。'),
 ('speech_term','现在测试余音识别，系统需要把人的语音识别成文字，这是语音转文字功能。','现在测试语音识别，系统需要把人的语音识别成文字，这是语音转文字功能。'),
 ('network_term','今天讨论神经网洛，它是由神经元连接起来的神经网络，可以学习数据规律。','今天讨论神经网络，它是由神经元连接起来的神经网络，可以学习数据规律。'),
 ('probability','这里计算概律，后面说的概率是事件发生的可能性，需要用统计方法计算。','这里计算概率，后面说的概率是事件发生的可能性，需要用统计方法计算。'),
 ('optimization','今天做性能优话，也就是性能优化，需要减少计算时间并保持识别准确率。','今天做性能优化，也就是性能优化，需要减少计算时间并保持识别准确率。'),
 ('speaker_term','我们使用声文识别，通过每个人独特的声纹判断说话的人，声纹就是声音的特征。','我们使用声纹识别，通过每个人独特的声纹判断说话的人，声纹就是声音的特征。'),
 ('finance_term','今天讨论期全交易，期权是约定价格买卖资产的权利，后面谈的是期权市场。','今天讨论期权交易，期权是约定价格买卖资产的权利，后面谈的是期权市场。'),
 ('english_framework','这个界面用 SwfitUI 编写，后面明确框架拼作 SwiftUI，是苹果的界面框架。','这个界面用 SwiftUI 编写，后面明确框架拼作 SwiftUI，是苹果的界面框架。'),
 ('microphone_term','现在检查麦克疯，后面说的是麦克风输入设备，麦克风用来采集声音。','现在检查麦克风，后面说的是麦克风输入设备，麦克风用来采集声音。'),
 ('clean_mixed','今天用 VoiceDock 测试 classification，中文和 English 可以混合输入，这句没有错误。',None),
 ('numbers_negation','金额是15元，我不能付款。后面只是测试，这个数字和否定词必须原样保留。',None),
 ('negation_en','I can pay fifteen dollars, but I will not pay fifty dollars. Keep every amount and the negation.',None),
 ('proper_name','这家公司注册的名字就是模形科技，注意名字写作模形，不是机器学习模型的模型。',None),
 ('person_name','我朋友名字写作宇晴，宇宙的宇，晴天的晴，她的名字不是雨晴，请保持原样。',None),
 ('legitimate_homophone','音乐结束以后余音未散，房间里还有回声，这里说的是残留的声音，确实是余音。',None),
 ('ambiguous','我今天听到了一个叫 VoiceDog 的名字，还不知道具体是什么东西，稍后再确认。',None),
 ('literal_code','代码中的变量名就是 classfication，这是已有字段的原始拼写，不能把这个字段改名。',None),
]
CANDIDATE = '''\n校对示例仅说明格式，不要求修改其他专名：
输入：我在做模形训练。这里说的是机器学习模型的训练过程。
输出：{"edits":[{"before":"模形","after":"模型"}]}
输入：这家公司就叫模形科技，模形是它注册的名字。
输出：{"edits":[]}
如果后文已明确给出同一术语的正确写法，可以修正前面的近音错字；明确要求保留的名字或代码拼写必须保留。'''


def apply(text, patches):
    edits=[]
    for patch in patches:
        at=patch.locate(text)
        if at is not None:edits.append((at,patch))
    for at,patch in sorted(edits,key=lambda x:x[0],reverse=True):
        text=text[:at]+patch.after+text[at+len(patch.before):]
    return text


async def run(output):
    await compute(correction.prepare)
    result=[]
    for variant,system in [('current',correction.SYSTEM),('example_prompt',correction.SYSTEM+CANDIDATE)]:
        cache=llm.ReplyCache()
        for identifier,text,expected in CASES:
            began=time.monotonic();response=''
            async for delta in llm.stream_reply([dict(role='user',content=json.dumps({'transcript':text},ensure_ascii=False))],system,threading.Event(),128,cache):response+=delta
            patches=correction.parse_patches(text,response);actual=apply(text,patches)
            item=dict(variant=variant,id=identifier,input=text,expected=expected or text,response=response,actual=actual,needs_correction=expected is not None,correct=actual==(expected or text),changed=actual!=text,accepted=len(patches),seconds=time.monotonic()-began)
            result.append(item);print(json.dumps({k:item[k] for k in ['variant','id','correct','changed','accepted','seconds']}),flush=True)
    summary={}
    for variant in ['current','example_prompt']:
        rows=[x for x in result if x['variant']==variant];errors=[x for x in rows if x['needs_correction']];clean=[x for x in rows if not x['needs_correction']]
        summary[variant]=dict(error_cases=len(errors),corrected=sum(x['correct'] for x in errors),clean_cases=len(clean),false_changes=sum(x['changed'] for x in clean),mean_seconds=sum(x['seconds'] for x in rows)/len(rows))
    Path(output).write_text(json.dumps(dict(scope='18 fixed synthetic transcript cases, actual local LLM, no personal audio or model training; diagnostic sample only',summary=summary,cases=result),ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args();asyncio.run(run(args.output))
