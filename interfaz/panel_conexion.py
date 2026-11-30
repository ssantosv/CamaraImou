import json
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import unquote, urlsplit
import tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk, ImageDraw
from red_camaras import make_url, split_url, with_credentials
from onvif_direct import consultar_perfiles_onvif, obtener_url_stream_onvif
from red_camaras import discover, test_video
import red_camaras as rc

class ConnectionPanel(ttk.Frame):

    def get_url(self):
        value = self.url.get().strip() if self.active_mode == 'url' else self.simple_url()
        split_url(value)
        return value

    def __init__(self, master, base, initial_url='', logger=None):
        super().__init__(master)
        self.base = Path(base)
        self.logger = logger or (lambda text: None)
        eye = Image.new('RGBA', (22, 22), (0, 0, 0, 0))
        draw = ImageDraw.Draw(eye)
        draw.ellipse((1, 5, 21, 17), outline='#3876bd', width=2)
        draw.ellipse((8, 8, 14, 14), fill='#3876bd')
        self.eye_icon = ImageTk.PhotoImage(eye)
        self.pending = queue.Queue()
        self.process = None
        self.closed = False
        self.running = False
        self.devices = []
        self.profiles = []
        self.profile_identity = None
        self.fields = {key: tk.StringVar(value=value) for key, value in {'host': '', 'onvif_port': '80', 'rtsp_port': '554', 'username': '', 'password': '', 'kind': 'Imou / Dahua', 'channel': '1', 'stream': 'Secondary', 'path': ''}.items()}
        self.url = tk.StringVar(value=initial_url)
        self.remember = tk.BooleanVar(value=False)
        self.notebook = master
        self.advanced = ttk.Frame(master, padding=15)
        self.simple = ttk.Frame(master, padding=15)
        master.add(self.advanced, text='URL')
        master.add(self.simple, text='Advanced')
        self.active_mode = 'url'
        master.bind('<<NotebookTabChanged>>', self.select_connection_tab, add='+')
        ttk.Label(self.advanced, text='Full RTSP URL, including its credentials. Paths and parameters are not modified.').pack(anchor='w', pady=(0, 8))
        row = ttk.Frame(self.advanced)
        row.pack(fill='x', pady=5)
        self.url_entry = ttk.Entry(row, textvariable=self.url, show='*')
        self.url_entry.pack(side='left', fill='x', expand=True)
        ttk.Button(row, image=self.eye_icon, width=3, command=lambda: self.toggle_secret(self.url_entry)).pack(side='left', padx=4)
        ttk.Button(self.advanced, text='Import URL to Advanced', command=self.import_advanced).pack(anchor='w', pady=6)
        ttk.Label(self.simple, text='Find a camera or set the IP, credentials and video profile.').pack(anchor='w', pady=(0, 8))
        row = ttk.Frame(self.simple)
        row.pack(fill='x', pady=4)
        self.search_button = ttk.Button(row, text='Search ONVIF', command=self.discover)
        self.search_button.pack(side='left')
        self.device_var = tk.StringVar()
        self.device_box = ttk.Combobox(row, textvariable=self.device_var, state='readonly', width=50)
        self.device_box.pack(side='left', fill='x', expand=True, padx=5)
        self.device_box.bind('<<ComboboxSelected>>', self.select_device)
        form = ttk.Frame(self.simple)
        form.pack(fill='x', pady=5)
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)
        entries = [('host', 'IP / name', 0, 0), ('onvif_port', 'ONVIF port', 0, 2), ('username', 'Username', 1, 0), ('password', 'Password', 1, 2), ('rtsp_port', 'RTSP port', 2, 0), ('channel', 'Channel', 2, 2)]
        for key, label, r, c in entries:
            ttk.Label(form, text=label).grid(row=r, column=c, sticky='w', padx=(0, 6), pady=5)
            holder = ttk.Frame(form)
            holder.grid(row=r, column=c + 1, sticky='ew', padx=(0, 18), pady=5)
            entry = ttk.Entry(holder, textvariable=self.fields[key], show='*' if key == 'password' else '')
            entry.pack(side='left', fill='x', expand=True)
            if key == 'password':
                self.password_entry = entry
                ttk.Button(holder, image=self.eye_icon, width=3, command=lambda: self.toggle_secret(self.password_entry)).pack(side='left', padx=3)
        row = ttk.Frame(self.simple)
        row.pack(fill='x', pady=5)
        ttk.Label(row, text='Type / path', width=16).pack(side='left')
        self.kind_box = ttk.Combobox(row, textvariable=self.fields['kind'], state='readonly', values=['ONVIF (profile)', 'Imou / Dahua', 'Axis', 'Reolink', 'Manual path'])
        self.kind_box.pack(side='left', fill='x', expand=True)
        ttk.Combobox(row, textvariable=self.fields['stream'], values=['Main', 'Secondary'], state='readonly', width=15).pack(side='left', padx=8)
        row = ttk.Frame(self.simple)
        row.pack(fill='x', pady=5)
        ttk.Label(row, text='Manual path', width=16).pack(side='left')
        ttk.Entry(row, textvariable=self.fields['path']).pack(fill='x', expand=True)
        row = ttk.Frame(self.simple)
        row.pack(fill='x', pady=5)
        self.profiles_button = ttk.Button(row, text='Query profiles', command=self.query_profiles)
        self.profiles_button.pack(side='left')
        self.profile_var = tk.StringVar()
        self.profile_box = ttk.Combobox(row, textvariable=self.profile_var, state='readonly', width=42)
        self.profile_box.pack(side='left', fill='x', expand=True, padx=5)
        self.profile_box.bind('<<ComboboxSelected>>', lambda event: self.fields['kind'].set('ONVIF (profile)'))
        ttk.Label(self.simple, text='Channel and stream are used by the Imou/Dahua and Reolink templates. Axis uses its default stream.').pack(anchor='w', pady=4)
        ttk.Button(self.simple, text='Send to URL', command=self.export_advanced).pack(anchor='w', pady=4)
        self.status = tk.StringVar(value='ONVIF is optional. If the camera does not appear, enter the IP or URL.')
        self.test_buttons = []
        for tab in (self.advanced, self.simple):
            ttk.Checkbutton(tab, text='Remember connection and credentials (plain-text INI)', variable=self.remember).pack(anchor='w', pady=6)
            button = ttk.Button(tab, text='Test connection', command=self.test)
            button.pack(anchor='w', pady=4)
            self.test_buttons.append(button)
            ttk.Label(tab, textvariable=self.status, wraplength=950).pack(anchor='w', pady=5)
        self.test_button = self.test_buttons[0]
        self.transport = lambda: 'tcp'
        self.ffmpeg = lambda: None
        if initial_url:
            self.notebook.select(self.advanced)
            try:
                split_url(initial_url)
                self.remember.set(True)
                self.import_url(initial_url)
            except ValueError:
                pass
        self.after(100, self.poll)

    def select_connection_tab(self, event=None):
        selected = self.notebook.select()
        if selected == str(self.advanced):
            self.active_mode = 'url'
        elif selected == str(self.simple):
            self.active_mode = 'form'

    @staticmethod
    def toggle_secret(entry):
        entry.configure(show='' if entry.cget('show') else '*')

    def import_url(self, url):
        p = split_url(url)
        self.fields['host'].set(p.hostname)
        self.fields['rtsp_port'].set(str(p.port or 554))
        self.fields['username'].set(unquote(p.username or ''))
        self.fields['password'].set(unquote(p.password or ''))
        self.fields['kind'].set('Manual path')
        self.fields['path'].set(p.path + ('?' + p.query if p.query else ''))
        self.profile_identity = None

    def import_advanced(self):
        try:
            self.import_url(self.url.get())
            self.notebook.select(self.simple)
        except ValueError as exc:
            messagebox.showerror('URL', str(exc))

    def export_advanced(self):
        try:
            self.url.set(self.simple_url())
            self.notebook.select(self.advanced)
        except ValueError as exc:
            messagebox.showerror('Connection', str(exc))

    def identity(self):
        return tuple((self.fields[key].get() for key in ('host', 'onvif_port', 'username', 'password')))

    def simple_url(self):
        f = {k: v.get() for k, v in self.fields.items()}
        if f['kind'] == 'ONVIF (profile)':
            index = self.profile_box.current()
            if self.profile_identity != self.identity() or index < 0 or index >= len(self.profiles):
                raise ValueError('Query and select a profile with these credentials and this IP.')
            return with_credentials(self.profiles[index]['url'], f['username'], f['password'])
        return make_url(f['kind'], f['host'], f['rtsp_port'], f['username'], f['password'], f['channel'], f['stream'], f['path'])

    def ptz_params(self):
        host = self.fields['host'].get().strip()
        username = self.fields['username'].get().strip()
        password = self.fields['password'].get()
        try:
            port = int(self.fields['onvif_port'].get().strip())
        except ValueError:
            raise ValueError('The ONVIF port must be a number.')
        if not host or not username or not password:
            raise ValueError('Fill in IP, username and password in the Advanced tab.')
        return host, port, username, password

    def select_device(self, event=None):
        index = self.device_box.current()
        if index < 0:
            return
        device = self.devices[index]
        self.fields['host'].set(device['host'])
        self.fields['onvif_port'].set(str(device['port']))
        self.fields['kind'].set('ONVIF (profile)')
        self.profiles = []
        self.profile_identity = None
        self.profile_box.configure(values=[])
        self.profile_var.set('')
        self.status.set('Enter the username/password and press Query profiles. Passwords are never tried automatically.')

    def discover(self):
        self.run('discover', {'action': 'discover'})

    def query_profiles(self):
        host = self.fields['host'].get().strip()
        username = self.fields['username'].get().strip()
        password = self.fields['password'].get()
        if not host:
            messagebox.showerror('ONVIF', 'Enter an IP or select a camera.')
            return
        try:
            port = int(self.fields['onvif_port'].get().strip())
        except ValueError:
            messagebox.showerror('ONVIF', 'The ONVIF port must be a number.')
            return
        if not username or not password:
            messagebox.showerror('ONVIF', 'Enter the ONVIF username and password.')
            return
        payload = {'action': 'profiles', 'host': host, 'port': port, 'username': username, 'password': password}
        self.run('profiles', payload, self.identity())

    def test(self):
        try:
            url = self.get_url()
            self.run('test', {'action': 'test', 'url': url, 'ffmpeg': self.ffmpeg(), 'transport': self.transport()})
        except ValueError as exc:
            messagebox.showerror('Connection', str(exc))

    @staticmethod
    def fetch_profiles(payload):
        host, port = payload['host'], payload['port']
        username, password = payload['username'], payload['password']
        profiles = []
        for item in consultar_perfiles_onvif(host, port, username, password):
            uri = obtener_url_stream_onvif(host, port, username, password, item['token'])
            if not uri.lower().startswith('rtsp'):
                continue
            profiles.append({'label': item['nombre'] or item['token'], 'token': item['token'], 'url': rc.without_credentials(uri)})
        if not profiles:
            raise ValueError('No compatible RTSP profiles were found.')
        return profiles

    def run(self, action, payload, identity=None):
        if self.running or self.closed:
            return
        self.running = True
        for button in (self.search_button, self.profiles_button, *self.test_buttons):
            button.configure(state='disabled')
        self.status.set({'discover': 'Searching the local network (IPv4)...', 'profiles': 'Querying ONVIF profiles...', 'test': 'Testing video (short RTSP connection)...'}[action])

        def worker():
            try:
                if action == 'discover':
                    data = rc.discover()
                elif action == 'profiles':
                    data = self.fetch_profiles(payload)
                elif action == 'test':
                    data = rc.test_video(payload)
                else:
                    raise ValueError('Unknown operation.')
                result = {'ok': True, 'data': data}
            except (ValueError, RuntimeError) as exc:
                result = {'ok': False, 'error': str(exc)}
            except Exception:
                result = {'ok': False, 'error': 'The task could not be completed. Check the network and the data.'}
            self.pending.put((action, result, identity))

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def kill_task(process):
        if process is None or process.poll() is not None:
            return
        if sys.platform == 'win32':
            try:
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def poll(self):
        if self.closed:
            return
        try:
            action, result, identity = self.pending.get_nowait()
        except queue.Empty:
            self.after(100, self.poll)
            return
        self.running = False
        for button in (self.search_button, self.profiles_button, *self.test_buttons):
            button.configure(state='normal')
        if not result.get('ok'):
            self.status.set(result.get('error', 'Connection error.'))
        elif action == 'discover':
            self.devices = result['data']
            labels = [f'{d['name']} - {d['host']}:{d['port']}' for d in self.devices]
            self.device_box.configure(values=labels)
            self.status.set(f'{len(labels)} devices found. Select one.' if labels else 'No results. ONVIF may be disabled or blocked by a firewall/VPN. You can enter the IP.')
        elif action == 'profiles':
            if identity != self.identity():
                self.status.set('The IP or credentials have changed. Query the profiles again.')
            else:
                self.profiles = result['data']
                self.profile_identity = identity
                self.profile_box.configure(values=[f'{i + 1}. {p['label']}' for i, p in enumerate(self.profiles)])
                self.profile_box.current(0)
                self.fields['kind'].set('ONVIF (profile)')
                self.status.set('Profiles retrieved. Choose one and test the connection.')
        else:
            self.status.set(result['data'])
        self.logger('Connection: ' + self.status.get())
        self.after(100, self.poll)

    def close(self):
        self.closed = True
        process = self.process
        if process is not None and process.poll() is None:
            self.kill_task(process)
