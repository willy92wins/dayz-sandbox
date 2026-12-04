import sys
from pathlib import Path
sys.path.insert(0,'qa')
import gate_core
r=gate_core.check_oracle_files('S3','289c9ae',repo_root=Path('..').resolve())
print('ok',r['ok'],'problems',r['problems'])
