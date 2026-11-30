import queue
import threading
import tkinter as tk
from tkinter import ttk

from onvif_direct import preparar_ptz, ptz_mover, ptz_parar

MAX_HOLD_MS = 4000


class PTZPanel(ttk.LabelFrame):
    def __init__(self, master, get_params, logger=None):
        super().__init__(master, text='Camera control (PTZ)', padding=8)
        self.get_params = get_params
        self.logger = logger or (lambda text: None)
        self.speed = tk.DoubleVar(value=0.4)
        self.status = tk.StringVar(value='Hold an arrow to move the camera.')
        self.commands = queue.Queue()
        self.results = queue.Queue()
        self.cache = None
        self.last_params = None
        self.moving = False
        self.watchdog = None
        self.closed = False

        pad = ttk.Frame(self)
        pad.pack(side='left', padx=(0, 16))
        layout = [
            (0, 1, '\u25b2', (0, 1)),
            (1, 0, '\u25c0', (-1, 0)),
            (1, 1, '\u25a0', None),
            (1, 2, '\u25b6', (1, 0)),
            (2, 1, '\u25bc', (0, -1)),
        ]
        for row, col, text, direction in layout:
            button = ttk.Button(pad, text=text, width=4)
            button.grid(row=row, column=col, padx=2, pady=2)
            if direction is None:
                button.bind('<ButtonPress-1>', lambda e: self.stop_now())
            else:
                button.bind('<ButtonPress-1>', lambda e, d=direction: self.press(d))
                button.bind('<ButtonRelease-1>', self.release)

        side = ttk.Frame(self)
        side.pack(side='left', fill='x', expand=True)
        ttk.Label(side, text='Speed').pack(anchor='w')
        ttk.Scale(side, from_=0.1, to=1.0, variable=self.speed, orient='horizontal').pack(fill='x', pady=2)
        ttk.Label(side, textvariable=self.status, wraplength=300).pack(anchor='w', pady=4)

        threading.Thread(target=self.worker, daemon=True).start()
        self.after(150, self.poll)

    def press(self, direction):
        if self.closed:
            return
        try:
            params = self.get_params()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        self.last_params = params
        self.moving = True
        speed = round(self.speed.get(), 2)
        self.commands.put(('move', params, direction[0] * speed, direction[1] * speed))
        self.cancel_watchdog()
        self.watchdog = self.after(MAX_HOLD_MS, self.release)

    def release(self, event=None):
        if not self.moving:
            return
        self.moving = False
        self.cancel_watchdog()
        self.commands.put(('stop', self.last_params))

    def stop_now(self):
        self.moving = False
        self.cancel_watchdog()
        if self.last_params:
            self.commands.put(('stop', self.last_params))

    def cancel_watchdog(self):
        if self.watchdog is not None:
            self.after_cancel(self.watchdog)
            self.watchdog = None

    def ensure(self, params):
        if self.cache and self.cache[0] == params:
            return self.cache[1], self.cache[2]
        host, port, user, password = params
        url, token = preparar_ptz(host, port, user, password)
        if not token:
            raise RuntimeError('No valid PTZ profile was returned.')
        self.cache = (params, url, token)
        return url, token

    def worker(self):
        while True:
            cmd = self.commands.get()
            if cmd[0] == 'quit':
                return
            kind, params = cmd[0], cmd[1]
            try:
                if kind == 'move':
                    if not self.moving:
                        continue
                    url, token = self.ensure(params)
                    ptz_mover(url, params[2], params[3], token, cmd[2], cmd[3])
                elif self.cache and params:
                    _, url, token = self.cache
                    try:
                        ptz_parar(url, params[2], params[3], token)
                    except Exception:
                        ptz_parar(url, params[2], params[3], token)
            except Exception as exc:
                self.results.put(str(exc))

    def poll(self):
        if self.closed:
            return
        try:
            while True:
                message = self.results.get_nowait()
                self.status.set('PTZ: ' + message)
                self.logger('PTZ: ' + message)
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def close(self):
        self.closed = True
        self.cancel_watchdog()
        self.commands.put(('quit', None))
        if self.cache and self.last_params:
            _, url, token = self.cache
            try:
                ptz_parar(url, self.last_params[2], self.last_params[3], token, timeout=2)
            except Exception:
                pass
