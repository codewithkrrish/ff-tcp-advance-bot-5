import sys, os

bot_dir = sys.argv[1] if len(sys.argv) > 1 else '.'
workspace = os.path.dirname(os.path.abspath(__file__))

sys.path.insert(0, workspace)
os.chdir(os.path.join(workspace, bot_dir))

import asyncio
import main as bot_main
asyncio.run(bot_main.StarTinG())
