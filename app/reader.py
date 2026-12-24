"""Isolate PDFium and the CPU OCR model from the local preview server."""
import multiprocessing
import threading
import time

from ingest import document_pages
from invoices import extract


def _worker(channel):
    # This process never touches the ledger or handles browser requests.
    def progress(index, count):
        channel.send(('page', (index, count)))

    while True:
        try:
            data = channel.recv_bytes()
        except EOFError:
            return
        try:
            results = document_pages(data, extract, progress)
        except Exception:
            channel.send(('error', None))
        else:
            channel.send(('done', results))
            del results
        finally:
            del data


class Reader:
    def __init__(self, timeout=90):
        self.timeout = timeout
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._job = None
        self._page = None
        self._cancel = threading.Event()
        self._process = None

    def status(self, key, cancel=False):
        with self._state_lock:
            if not key or self._job != key:
                return {}
            if cancel:
                self._cancel.set()
            return dict(page=self._page, active=True)

    def close(self):
        if self._process is not None:
            self._pipe.close()
            if self._process.is_alive():
                self._process.terminate()
            self._process.join(3)
            if self._process.is_alive():
                self._process.kill()
                self._process.join()
            self._process.close()
            self._process = None

    def _start(self):
        ctx = multiprocessing.get_context('spawn')
        self._pipe, child = ctx.Pipe()
        process = ctx.Process(target=_worker, args=(child,), daemon=True)
        try:
            process.start()
            self._process = process
        except Exception:
            self._pipe.close()
            raise
        finally:
            child.close()

    def read(self, data, key):
        # Serialize engine access even if two browser tabs import at once.
        with self._run_lock:
            with self._state_lock:
                self._job, self._page = key, None
                self._cancel.clear()
            try:
                if self._process is None or not self._process.is_alive():
                    self.close()
                    self._start()
                self._pipe.send_bytes(data)
                deadline = time.monotonic() + self.timeout
                while True:
                    if self._cancel.is_set():
                        self.close()
                        return None
                    if time.monotonic() > deadline:
                        self.close()
                        raise ValueError('单页识别超时，请单独重试或手动补录')
                    if not self._pipe.poll(.25):
                        continue
                    kind, value = self._pipe.recv()
                    if kind == 'error':
                        raise ValueError('文件无法识别，请检查是否损坏或加密')
                    if kind == 'done':
                        return value
                    with self._state_lock:
                        self._page = value
                    deadline = time.monotonic() + self.timeout
            except (OSError, EOFError, RuntimeError) as exc:
                self.close()
                raise ValueError('识别进程中断，请单独重试或手动补录') from exc
            finally:
                with self._state_lock:
                    self._job = None
