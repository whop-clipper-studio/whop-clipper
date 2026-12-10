#!/usr/bin/env python3
"""Verify Python syntax for all source files."""
import py_compile
import sys
from pathlib import Path

files = [
    'src/config.py',
    'src/scout_agent.py', 
    'src/hook_agent.py',
    'src/clipper_agent.py',
    'src/notifier_agent.py',
    'src/mashup_agent.py',
    'src/virality_agent.py',
    'src/run_pipeline.py'
]

errors = []
for f in files:
    try:
        py_compile.compile(f, doraise=True)
        print(f'{f}: OK')
    except py_compile.PyCompileError as e:
        print(f'{f}: ERROR - {e}')
        errors.append(f)
    except FileNotFoundError:
        print(f'{f}: FILE NOT FOUND')
        errors.append(f)

if errors:
    print(f'\n{len(errors)} file(s) with errors')
    sys.exit(1)
else:
    print('\nAll files OK!')
    sys.exit(0)