import sys
import time

import pytest

from benchmarks.process_utils import ProcessTreeTimeout, run_with_timeout


def test_timeout_terminates_sleeping_child_process_tree(tmp_path):
    marker = tmp_path / "orphan-survived.txt"
    child_code = (
        "import pathlib,sys,time; time.sleep(1.0); "
        "pathlib.Path(sys.argv[1]).write_text('survived')"
    )
    parent_code = (
        "import subprocess,sys,time; "
        "subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]); "
        "time.sleep(30)"
    )
    command = [sys.executable, "-c", parent_code, child_code, str(marker)]
    log_path = tmp_path / "timeout.log"

    with log_path.open("w", encoding="utf-8") as log:
        with pytest.raises(ProcessTreeTimeout) as caught:
            run_with_timeout(command, cwd=tmp_path, stdout=log, timeout_seconds=0.4)
        log.write(f"TIMEOUT_ELAPSED_SECONDS {caught.value.elapsed_seconds:.6f}\n")
        log.write(f"PROCESS_TREE_TERMINATED {str(caught.value.tree_terminated).lower()}\n")

    time.sleep(1.2)
    assert caught.value.tree_terminated is True
    assert caught.value.elapsed_seconds >= 0.4
    assert not marker.exists(), "a descendant process survived the timeout"
    text = log_path.read_text(encoding="utf-8")
    assert "TIMEOUT_ELAPSED_SECONDS" in text
    assert "PROCESS_TREE_TERMINATED true" in text
