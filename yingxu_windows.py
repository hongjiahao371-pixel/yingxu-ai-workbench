"""Print local video candidate windows as JSON. No network or frame exports."""
import argparse
import json
from pathlib import Path
import subprocess
from backend.shot_windows import scan

def main():
    parser = argparse.ArgumentParser(description='在原片可用区间内比较画质与变化，返回待审时间段。需另外核实画面内容和剪接时机。')
    parser.add_argument('video',type=Path)
    parser.add_argument('--start',type=float,default=0,help='起始秒')
    parser.add_argument('--end',type=float,required=True,help='结束秒，单次不超过十分钟')
    parser.add_argument('--seconds',type=float,default=2.5,help='候选时长，四舍五入到接近的四分之一秒')
    parser.add_argument('--limit',type=int,default=3,help='最多返回个数')
    parser.add_argument('--out',type=Path,help='另存为新 JSON 文件，省略时打印结果')
    args=parser.parse_args()
    try:
        if args.out and args.out.exists():
            parser.error('输出文件已经存在，请指定新文件名')
        rows=scan(args.video,args.start,args.end,args.seconds,args.limit)
        result=json.dumps(rows,ensure_ascii=False,indent=2)
        if args.out:
            with args.out.open('x',encoding='utf8') as handle:
                handle.write(result+'\n')
        else:
            print(result)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))

if __name__=='__main__':
    main()
