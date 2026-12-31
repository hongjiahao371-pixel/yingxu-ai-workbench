"""List, verify or restore managed backups even if a project is no longer open."""
import argparse
import json
from backend import core, vault61, storage61


def main():
    parser=argparse.ArgumentParser(description='映序本机备份管理')
    parser.add_argument('action',choices=['list','status','backup','verify','restore'])
    parser.add_argument('project',nargs='?')
    parser.add_argument('slot',nargs='?',choices=['latest','rollback'],default='latest')
    args=parser.parse_args()
    pid=args.project
    if args.action=='list':
        parent=core.DATA/'backups61'
        result={}
        if parent.is_dir():
            vault61.plain(parent)
            for path in parent.iterdir():
                if path.is_dir() and (path/'catalog.json').exists():
                    result[path.name]=storage61._vault_usage(vault61.root(path.name))
    elif not pid:
        parser.error('请提供工程编号')
    elif args.action=='status':
        result=storage61.status(pid)
    elif args.action=='backup':
        result=vault61.backup(pid)
    else:
        folder=vault61.root(pid)
        entries=vault61.read_catalog(folder)
        index=0 if args.slot=='latest' else 1
        if index>=len(entries):
            parser.error('未找到对应备份')
        uid=entries[index]['manifest']['id']
        if args.action=='verify':
            result={'verified_bytes':vault61.verify(pid,uid)}
        else:
            if not (core.DATA/'workbench.db').exists():
                core.init()
            result={'project_id':vault61.restore(pid,uid)}
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
