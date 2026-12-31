"""Add local, opt-in reading-area measurements to a new edit specification."""
import argparse, json, math
from pathlib import Path
from backend import screen_hold

def main():
    parser=argparse.ArgumentParser(description='在相同内容的屏幕镜头中测量文字区域的细节')
    for k in ['schema','source','out']:parser.add_argument('--'+k,type=Path,required=True)
    parser.add_argument('--asset',required=True)
    parser.add_argument('--region',nargs=4,required=True,type=float,metavar=('LEFT','TOP','RIGHT','BOTTOM'))
    parser.add_argument('--interchangeable',action='store_true',help='确认该源片的可用区间在叙事上等价，允许调整入点')
    p=parser.parse_args()
    if p.out.exists():parser.error('输出文件已存在，请使用新路径')
    if not p.source.is_file():parser.error('需要本地源片')
    cfg=json.loads(p.schema.read_text('utf-8-sig'))
    asset=cfg.get('assets',{}).get(p.asset,{})
    if cfg.get('edition') not in (40,41,42,43,44,45,46,47) or not asset.get('screen') or asset.get('still'):
        parser.error('需要 0.40 至 0.47 的视频素材，且已标注为屏幕')
    a,b=asset['start'],asset['end']
    x,y,r,t=p.region
    if not (0<=x<r<=1 and 0<=y<t<=1 and math.isfinite(a) and math.isfinite(b) and 0<=a<b):
        parser.error('阅读范围或源片时段无效')
    record=screen_hold.index(p.source,p.region,a,b)
    if not any(d is not None for _,d in record['samples']):parser.error('无足够阅读区数据，请检查素材和框选范围')
    asset['screen_detail']=record
    asset['settle_ok']=p.interchangeable
    with p.out.open('x',encoding='utf8')as f:json.dump(cfg,f,ensure_ascii=False,indent=2)
    print('已写入',len(record['samples']),'个测量点，允许同源调整'if p.interchangeable else '个测量点，仅复核')
if __name__=='__main__':main()
