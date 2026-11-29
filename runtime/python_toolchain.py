"""Bind subprocess python3 to the same supported interpreter as the collector."""
from pathlib import Path
import json,subprocess,sys,shlex

def python_tools(directory, executable=None):
    actual=Path(executable or sys.executable).expanduser().absolute()
    version=json.loads(subprocess.check_output([str(actual),'-I','-c','import json,sys;print(json.dumps(list(sys.version_info[:3])))'],text=True))
    if version[:2] < [3,12]:raise ValueError('Qualification requires Python 3.12+')
    directory=Path(directory);directory.mkdir(exist_ok=False)
    launcher=directory/'python3'
    launcher.write_text('#!/bin/sh\nexec '+shlex.quote(str(actual))+' \"$@\"\n');launcher.chmod(0o755)
    (directory/'toolchain.json').write_text(json.dumps({'python_executable':str(actual),'python_version':version},indent=2))
    return directory
