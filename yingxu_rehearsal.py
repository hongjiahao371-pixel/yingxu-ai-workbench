"""映序 · 独立实拍试题。默认仅本机预检，传入本次确认码才调用保存的视觉模型。"""
import argparse,json,sys
from pathlib import Path
from backend import core,rehearsal as lab

def main():
    ap=argparse.ArgumentParser(description=__doc__,epilog='示例  python yingxu_rehearsal.py manifest.json --measured --out result.json。检查后在同一命令追加 --confirm 本次确认码。分轨试混见 docs/实拍复核-0.26.md。')
    ap.add_argument('manifest',type=Path,help='人工筛查过的题面、参考答案及相对媒体文件名')
    ap.add_argument('--out',required=True,type=Path,help='新建的报告 JSON，禁止覆盖')
    ap.add_argument('--measured',action='store_true',help='调色题追加所选中性区域的 RGB 均值')
    ap.add_argument('--color-only',action='store_true',help='只复测调色题，其他题不发送')
    ap.add_argument('--confirm',help='前一次预检的确认码，提交后可能计费')
    args=ap.parse_args()
    pack=lab.prepare(args.manifest,args.measured)
    all_cases=pack['cases']
    if args.color_only:
        pack['cases']=[r for r in pack['cases'] if r['category']=='color']
        lab.required(pack['cases'],'清单无调色题')
        pack['total']=sum(len(m[1]) for r in pack['cases'] for m in pack['cache'][r['id']].values())
    cfg=core.provider_config()
    meta=lab.preview(pack,cfg)
    print('模型',meta['model'],'服务',meta['host'],'每轮字节',meta['bytes_per_round'],'最多请求',meta['max_requests'])
    for r in pack['cases']:print(r['id'],r['prompt'],len(pack['cache'][r['id']]),'份媒体')
    if not args.confirm:
        print('仅预检，未联网。请逐一查看素材和题面。将发送上列题面、对应图片或无声视频，测量模式另含局部 RGB。不会发送参考答案、路径和音轨。')
        print('确认发送并承担费用后，追加 --confirm',meta['confirm'])
        return
    out=lab.trial(pack,cfg,args.confirm,args.out)
    print('报告',args.out,'两轮命中',sum(c['picks']==[c['gold']]*2 for c in out['cases']),'/',len(out['cases']))
    if args.color_only:
        tested={r['id']:r for r in out['cases']}
        out['cases']=[tested.get(r['id'],dict(r,picks=None)) for r in all_cases]
        core.write_json(args.out,out)
if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,TypeError,OSError) as e:sys.exit('未完成。'+str(e))
