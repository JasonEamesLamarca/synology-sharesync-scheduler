#!/usr/bin/python3 -I
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from sss.webapp import cgi_main  # noqa: E402

cgi_main(var_dir="/var/packages/ShareSyncScheduler/var", ui_dir=HERE)
