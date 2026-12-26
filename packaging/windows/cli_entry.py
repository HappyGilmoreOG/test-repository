"""Entry point of plantmon.exe (the web server and command-line tools).
The control panel runs this in the background; it can also be used from a Command Prompt:
    "C:\\Program Files\\Plant Monitor\\plantmon.exe" check-config C:\\ProgramData\\PlantMonitor\\config\\plant.yaml
"""
import sys

from plantmon.__main__ import main

sys.exit(main())
