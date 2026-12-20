import threading

from capacity_meter.protocol import (
    parse_stream_line,
    parse_changestate,
    parse_setcur_reply,
    extract_batnum_from_line,
)


class Dispatcher:
    def __init__(self, transport, controller, shared):
        self.transport = transport
        self.controller = controller
        self.shared = shared
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _run(self):
        while not self._stop.is_set():
            try:
                line = self.transport.readline()
            except IOError as e:
                if not self._stop.is_set():
                    self.shared.on_serial_disconnect(str(e))
                break
            except Exception as e:
                if not self._stop.is_set():
                    self.shared.on_serial_disconnect(f"unexpected: {e}")
                break
            if line is None:
                if not self.transport.is_open():
                    if not self._stop.is_set():
                        self.shared.on_serial_disconnect("port closed")
                    break
                continue
            self._handle_line(line)

    def _handle_line(self, line):
        raw = line
        cs = parse_changestate(line)
        if cs:
            self.shared.dispatch_changestate(cs, raw)
            return
        stream = parse_stream_line(line)
        if stream:
            self.shared.dispatch_stream(stream, raw)
            return
        setcur_reply = parse_setcur_reply(line)
        if setcur_reply:
            self.shared.log_rx(setcur_reply["batnum"], raw)
            return
        batnum = extract_batnum_from_line(line)
        self.shared.log_rx(batnum, raw)