"""Run the fixed offline agent acceptance set; never reads production credentials."""
import argparse
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='build/agent-evals-v1.json');args=parser.parse_args()
    manifest=json.loads((ROOT/'contract/evals/agent-v1.json').read_text())
    results=[]
    for case in manifest['cases']:
        suite=unittest.defaultTestLoader.loadTestsFromName(case['test'])
        result=unittest.TestResult();suite.run(result)
        results.append({'id':case['id'],'test':case['test'],'passed':result.wasSuccessful() and result.testsRun>0,
                        'testsRun':result.testsRun,'failures':len(result.failures),'errors':len(result.errors)})
    report={'version':manifest['version'],'passed':all(case['passed'] for case in results),'cases':results}
    target=Path(args.output);target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(f"Agent fixed evaluation: {sum(case['passed'] for case in results)}/{len(results)} passed; {target}")
    return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
