#!/usr/bin/python3
"""Entry point: python3 -I sssd.py [--var-dir ...] [--once]"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
from sss.daemon import main  # noqa: E402

sys.exit(main())
