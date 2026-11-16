"""Advice for unchanged repeated caption reads, never a forced edit or API cap."""
from . import core

def advice(run,name,args,result):
    if run.get('scope')!='full' or not isinstance(result,dict) or result.get('error'):return None
    if name!='content_audit' and not (name in ('project_read','timeline_read') and args.get('section') in ('captions','caption_overview')):return None
    revision=result.get('revision',run.get('observed_revision'))
    state=run.get('caption_read_progress',{})
    if state.get('revision')!=revision:state={'revision':revision,'pages':{}}
    key=core.dump({k:v for k,v in {'tool':name,**args}.items() if k not in ('project_id','limit')})
    pages=state['pages'];pages[key]=pages.get(key,0)+1
    while len(pages)>64:pages.pop(next(iter(pages)))
    run['caption_read_progress']=state
    if pages[key]<3:return None
    return {'same_page_reads':pages[key],'revision':revision,
        'scope':'仅记录同版读取次数，不代表已理解、已复核或已修正；不增加/减少授权，不强制改字。',
        'next':'当前工程未改变，这一页已重复读取。用project_read(caption_overview,limit=20)取简洁文字；只处理当前小批，明确错字用captions_refine先dry_run再保存(reflow=false)，不确定项用progress_record(status=needs_review)保留，再继续下一页。不要再次从头读全文，也不要为了制造进度修改正确内容。'}
