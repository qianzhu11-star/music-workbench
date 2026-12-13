"""Isolated single-instance child probes; never use the real application's key."""
import json
import os
import sys
import time
from pathlib import Path
from single_instance import SingleInstance


def child_probe(namespace, report, crash=False):
    if not namespace.startswith('MusicWorkbench.Test.'): raise ValueError('Test namespace required')
    start = time.perf_counter()
    with SingleInstance(namespace) as instance:
        if not instance.is_primary: instance.notify_existing()
        result = {'primary': instance.is_primary, 'qt_loaded': 'PyQt5.QtWidgets' in sys.modules,
                  'download_loaded': 'workers' in sys.modules, 'elapsed_ms': round((time.perf_counter()-start)*1000, 2)}
        Path(report).write_text(json.dumps(result), encoding='utf-8')
        if crash: os._exit(0)
    return 0
