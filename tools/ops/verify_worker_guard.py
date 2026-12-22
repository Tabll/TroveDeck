"""Verify admission control in the running Worker with process-local thresholds, without host stress."""

import subprocess

script = r"""
import json
from unittest.mock import patch
from knowledgecenter import worker

class CheckedStop(BaseException):
    pass

cfg = worker.settings()
normal = worker.pressure()
with patch.object(cfg, 'import_min_disk_free_gib', 1000000):
    assert worker.pressure()
    with patch.object(worker, 'qdrant', return_value=object()), \
         patch.object(worker, 'scan') as scan, \
         patch.object(worker, 'call') as call, \
         patch.object(worker.time, 'sleep', side_effect=CheckedStop) as sleep:
        try:
            worker.main()
        except CheckedStop:
            pass
        assert not scan.called and not call.called
        sleep.assert_called_once_with(15)
with patch.object(cfg, 'import_min_host_memory_gib', 1000000):
    assert worker.pressure()
print(json.dumps({'current_pressure': normal, 'high_disk_floor_blocks_import': True,
                  'high_memory_floor_blocks_import': True,
                  'worker_waits_without_scan_or_claim': True,
                  'configuration_changed': False, 'physical_host_stress': False}))
"""
result = subprocess.run(
    ["docker", "exec", "-i", "knowledgecenter-kb-worker-1", "python", "-"],
    input=script,
    text=True,
    capture_output=True,
    timeout=30,
)
if result.returncode:
    raise SystemExit("Worker admission verification failed; no production thresholds were changed")
print(result.stdout.strip())
