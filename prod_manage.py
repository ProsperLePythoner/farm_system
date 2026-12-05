import os, subprocess, sys
from dotenv import dotenv_values

vals = {**dotenv_values(".env.vercel.production"), **dotenv_values(".env.production.local")}
env = os.environ.copy()
env.update({k: v for k, v in vals.items() if v and v != "[SENSITIVE]"})
sys.exit(subprocess.run([sys.executable, "manage.py", *sys.argv[1:]], env=env).returncode)