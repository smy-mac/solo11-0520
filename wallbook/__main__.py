import argparse
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from .fixtures import credential, demo
from .store import ACTIONS, Book
from .values import encode


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def parser():
    root = argparse.ArgumentParser(description='地下连续墙离线训练实绩簿')
    root.add_argument('--db',type=Path,help='SQLite 路径。demo 省略时使用临时库')
    commands = root.add_subparsers(dest='command',required=True)
    commands.add_parser('init')
    seed = commands.add_parser('seed')
    source = seed.add_mutually_exclusive_group(required=True)
    source.add_argument('--name',choices=('trench','cage','concrete'))
    source.add_argument('--file')
    for group, verbs in ACTIONS.items():
        sub = commands.add_parser(group).add_subparsers(dest='action',required=True)
        for verb in verbs:
            sub.add_parser(verb).add_argument('--file',required=True)
    commands.add_parser('plan').add_argument('--file',required=True)
    for command in ('show','audit'):
        query = commands.add_parser(command)
        query.add_argument('--case',default='training')
        query.add_argument('--through',nargs=2,type=int,metavar=('MINUTE','SEQUENCE'))
        if command=='show':
            query.add_argument('--at',type=int)
            query.add_argument('--target')
    commands.add_parser('demo').add_argument('--case',required=True,choices=(
        'trench','cage','concrete','narrow-to-wall','collapse-to-strip','interrupted-neighbor','sidecut'))
    return root


def run(book,args):
    if args.command in ACTIONS:
        return book.submit(f'{args.command}.{args.action}',read(args.file))
    if args.command=='plan':
        return book.submit('plan',read(args.file))
    if args.command=='seed':
        return book.seed(read(args.file) if args.file else credential(args.name))
    if args.command=='demo':
        book.init()
        return demo(book,args.case)
    if args.command=='init':
        return book.init()
    through = tuple(args.through) if args.through else None
    if args.command=='audit':
        return book.audit(args.case,through)
    return book.show(args.case,through,args.at,args.target)


def main():
    cli = parser()
    args = cli.parse_args()
    if not args.db and args.command!='demo':
        cli.error('--db PATH is required')
    try:
        if args.db:
            with Book(args.db) as book:
                result = run(book,args)
        else:
            with TemporaryDirectory(prefix='wallbook-') as folder, Book(Path(folder)/'demo.sqlite') as book:
                result = run(book,args)
    except (OSError,ValueError) as exc:
        result = dict(status='REJECTED',reason='INPUT_FILE',detail=str(exc))
    except sqlite3.Error:
        result = dict(status='RETRY_STORAGE',reason='DATABASE_UNAVAILABLE')
    print(json.dumps(result,ensure_ascii=False,default=encode,sort_keys=True))
    return {'REJECTED':2,'CONFLICT':3,'RETRY_STORAGE':4,'AUDIT_MISMATCH':5}.get(result.get('status'),0)


if __name__=='__main__':
    raise SystemExit(main())
