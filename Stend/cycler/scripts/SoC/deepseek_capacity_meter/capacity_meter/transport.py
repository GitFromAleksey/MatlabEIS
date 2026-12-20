import threading
import serial


class SerialTransport:
    def __init__(self, port, baudrate, read_timeout=0.5):
        self.port = port
        self.baudrate = baudrate
        self.read_timeout = read_timeout
        self.ser = None
        self.write_lock = threading.Lock()

    def open(self):
        self.ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            timeout=self.read_timeout,
            write_timeout=1.0,
        )
        try:
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
        except Exception:
            pass

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

    def is_open(self):
        return self.ser is not None and self.ser.is_open

    def write_line(self, line: str):
        with self.write_lock:
            if not self.is_open():
                raise IOError("Serial port is closed")
            data = (line + "\r\n").encode("ascii", errors="replace")
            self.ser.write(data)
            self.ser.flush()

    def readline(self):
        if not self.is_open():
            raise IOError("Serial port is closed")
        try:
            raw = self.ser.readline()
        except serial.SerialException as e:
            raise IOError(f"Serial read error: {e}")
        if not raw:
            if not self.is_open():
                raise IOError("Serial port closed")
            return None
        return raw.decode("utf-8", errors="replace").rstrip("\r\n")