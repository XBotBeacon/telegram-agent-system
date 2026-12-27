"""Run everyday assistant work directly in Python without waking Codex or Qwen."""
import argparse
from pathlib import Path


def main():
    import sys
    if hasattr(sys.stdout,'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['find','pack','checklist','usage','clear-cache'])
    p.add_argument('query', nargs='?', default='')
    p.add_argument('--include-done', action='store_true')
    p.add_argument('--budget', type=int, default=12000)
    args = p.parse_args()
    root = Path(__file__).resolve().parent
    if args.command in ('usage','clear-cache'):
        from model_usage import Usage
        usage=Usage(root)
        if args.command=='clear-cache':
            with usage.connect() as c:c.execute('DELETE FROM cache')
            print('Cleared cached local AI drafts. Usage counters were preserved.')
        else:print(usage.report())
    elif args.command == 'checklist':
        from store import Store
        from task_tools import checklist
        print(checklist(Store(root/'state/assistant.db')))
    else:
        if not args.query.strip():
            p.error('find and pack require a query')
        from local_search import search, packet
        if args.command == 'pack':
            print(packet(root/'state/assistant.db',args.query,args.budget))
        else:
            import json
            print(json.dumps(search(root/'state/assistant.db',args.query,include_done=args.include_done),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
