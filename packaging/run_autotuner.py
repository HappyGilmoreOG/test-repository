"""Entry point for the packaged (installed) Windows program."""

import multiprocessing

from pid_autotuner.gui.main_window import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
