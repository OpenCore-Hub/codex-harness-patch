"""Process environment injection only. No HTTP client and no usage reporting."""
import os,sys
from pathlib import Path
key=Path(os.environ.pop('CODEX_ORIGINAL_CREDENTIAL_FILE')).read_text().strip()
os.environ['OPENAI_API_KEY']=key
os.environ['OPENROUTER_API_KEY']=key
os.environ['OPENAI_BASE_URL']='https://openrouter.ai/api/v1'
os.environ['PYTHONDONTWRITEBYTECODE']='1'
os.execv(sys.argv[1],sys.argv[1:])
