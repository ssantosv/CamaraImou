import os, sys, re, time, queue, threading, subprocess, configparser, webbrowser
from pathlib import Path
import tkinter as tk
import shutil
from tkinter import ttk, messagebox
from PIL import Image, ImageTk, ImageDraw
from panel_conexion import ConnectionPanel
from panel_ptz import PTZPanel
from red_camaras import split_url
BASE = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent
RESOURCE_DIR = Path(getattr(sys, '_MEIPASS', BASE))
DATA_DIR = Path(os.environ.get('LOCALAPPDATA', BASE)) / 'CamaraImouControl'
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / 'config.ini'

class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title('RTSP Camera - Control')
        width = min(1240, max(900, self.winfo_screenwidth() - 80))
        height = min(860, max(620, self.winfo_screenheight() - 100))
        self.geometry(f'{width}x{height}')
        self.minsize(860, 600)
        self.proc = None
        self.busy = False
        self.restart_pending = False
        self.closing = False
        self.events = queue.Queue()
        self.frames = queue.Queue(maxsize=1)
        self.preview_stop = None
        self.preview_thread = None
        self.photo = None
        self.runtime_path = DATA_DIR / '.motor.ini'
        self.source_size = None
        self.loaded_source = None
        self.make_icons()
        self.set_app_icon()
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.tabs = ttk.Notebook(self)
        self.tabs.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 5))
        footer = ttk.Frame(self, padding=(10, 4, 10, 8))
        footer.grid(row=1, column=0, sticky='ew')
        footer.columnconfigure(0, weight=1)
        keys = ('rtsp', 'ancho', 'alto', 'dispositivo', 'transporte', 'franja_negra_arriba', 'franja_negra_abajo', 'recorte_izquierda', 'recorte_arriba', 'recorte_derecha', 'recorte_abajo')
        self.vars = {key: tk.StringVar() for key in keys}
        self.connection = ConnectionPanel(self.tabs, BASE)
        preview_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(preview_tab, text='Preview')
        preview_tab.rowconfigure(0, weight=1)
        preview_tab.columnconfigure(1, weight=1)
        settings_container = ttk.Frame(preview_tab)
        settings_container.grid(row=0, column=0, sticky='ns', padx=(0, 10))
        canvas = tk.Canvas(settings_container, width=340, highlightthickness=0)
        scrollbar = ttk.Scrollbar(settings_container, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        settings = ttk.Frame(canvas, padding=(0, 0, 8, 0))
        window = canvas.create_window((0, 0), window=settings, anchor='nw')
        settings.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(window, width=event.width))
        canvas.bind('<MouseWheel>', lambda event: canvas.yview_scroll(int(-event.delta / 120), 'units'))
        ttk.Label(settings, text='Output and image settings').pack(anchor='w', pady=(0, 8))
        ttk.Label(settings, text='Output resolution').pack(anchor='w')
        self.resolution = tk.StringVar()
        self.resolution_box = ttk.Combobox(settings, textvariable=self.resolution, state='readonly', values=['640 x 360', '640 x 480', '854 x 480', '1280 x 720', '1920 x 1080', '2560 x 1440', '3840 x 2160'])
        self.resolution_box.pack(fill='x', pady=(2, 8))
        self.resolution_box.bind('<<ComboboxSelected>>', self.set_resolution)
        for key, label in [('dispositivo', 'Unity output (0 = first)'), ('transporte', 'RTSP transport')]:
            row = ttk.Frame(settings)
            row.pack(fill='x', pady=4)
            ttk.Label(row, text=label).pack(side='left')
            if key == 'transporte':
                ttk.Combobox(row, textvariable=self.vars[key], values=['tcp', 'udp'], state='readonly', width=8).pack(side='right')
            else:
                ttk.Spinbox(row, from_=0, to=41, textvariable=self.vars[key], width=6).pack(side='right')
        self.slider_vars = {}
        self.sliders = {}
        for key, label in [('franja_negra_arriba', 'Top black bar'), ('franja_negra_abajo', 'Bottom black bar')]:
            box = ttk.Frame(settings)
            box.pack(fill='x', pady=6)
            ttk.Label(box, text=label).pack(anchor='w')
            row = ttk.Frame(box)
            row.pack(fill='x')
            value = tk.DoubleVar(value=0)
            self.slider_vars[key] = value
            scale = ttk.Scale(row, from_=0, to=120, variable=value, command=lambda val, k=key: self.move_slider(k, val))
            scale.pack(side='left', fill='x', expand=True)
            self.sliders[key] = scale
            ttk.Label(row, textvariable=self.vars[key], width=5, anchor='e').pack(side='right')
        self.band_info = tk.StringVar(value='Bars: provisional range 0-120 px; the engine will report the RTSP height.')
        ttk.Label(settings, textvariable=self.band_info, wraplength=310).pack(anchor='w', pady=(0, 6))
        for key, label in [('recorte_izquierda', 'Left crop'), ('recorte_arriba', 'Top crop'), ('recorte_derecha', 'Right crop'), ('recorte_abajo', 'Bottom crop')]:
            row = ttk.Frame(settings)
            row.pack(fill='x', pady=4)
            ttk.Label(row, text=label).pack(side='left')
            ttk.Spinbox(row, from_=0, to=3840, increment=1, textvariable=self.vars[key], width=7).pack(side='right')
        self.flip = tk.BooleanVar()
        ttk.Checkbutton(settings, text='Flip vertically', variable=self.flip).pack(anchor='w', pady=8)
        ttk.Label(settings, text='Save applies bars and crops. Restart applies connection and resolution.', wraplength=310).pack(anchor='w', pady=4)
        video = ttk.Frame(preview_tab)
        video.grid(row=0, column=1, sticky='nsew')
        header = ttk.Frame(video)
        header.pack(anchor='w', pady=(0, 4))

        if getattr(self, 'app_logo', None):
            ttk.Label(header, image=self.app_logo).pack(side='left', padx=(0, 8))
        ttk.Label(header, text='Unity Capture output via FFmpeg').pack(side='left')
        self.preview_button = ttk.Button(video, text='Open preview', image=self.icons['previa'], compound='left', command=self.toggle_preview)
        self.preview_button.pack(anchor='w', pady=8)
        self.view = tk.Label(video, bg='#202020', fg='white', text='Preview disabled', width=1, height=1)
        self.view.pack(fill='both', expand=True)
        self.preview_state = tk.StringVar(value='Click Open preview.')
        ttk.Label(video, textvariable=self.preview_state, wraplength=580).pack(anchor='w', pady=4)
        self.ptz = PTZPanel(video, self.connection.ptz_params, logger=self.write_log)
        self.ptz.pack(anchor='w', fill='x', pady=6)
        motorbar = ttk.Frame(footer)
        motorbar.grid(row=0, column=0, sticky='ew')
        self.motor_buttons = {}
        for label, command in [('Save', self.save), ('Start', self.start), ('Stop', self.stop), ('Restart', self.restart)]:
            button = ttk.Button(motorbar, text=label, image=self.icons[label], compound='left', command=command)
            button.pack(side='left', padx=(0, 6))
            self.motor_buttons[label] = button
        self.state = tk.StringVar(value='Engine: stopped')
        ttk.Label(motorbar, textvariable=self.state).pack(side='left', padx=10)
        logbar = ttk.Frame(footer)
        logbar.grid(row=1, column=0, sticky='ew', pady=(7, 3))
        ttk.Label(logbar, text='Log').pack(side='left')
        ttk.Button(logbar, text='Copy', image=self.icons['copiar'], compound='left', command=self.copy_logs).pack(side='right')
        ttk.Button(logbar, text='Clear', command=self.clear_log).pack(side='right', padx=5)
        logframe = ttk.Frame(footer)
        logframe.grid(row=2, column=0, sticky='ew')
        self.log = tk.Text(logframe, height=6, state='disabled', wrap='word')
        logscroll = ttk.Scrollbar(logframe, orient='vertical', command=self.log.yview)
        self.log.configure(yscrollcommand=logscroll.set)
        logscroll.pack(side='right', fill='y')
        self.log.pack(side='left', fill='x', expand=True)
        author = tk.Label(footer, text='by ssantosv  \u00b7  github.com/ssantosv', fg='#8a8f98', font=('Segoe UI', 8), cursor='hand2')
        author.grid(row=3, column=0, sticky='e', pady=(4, 0))
        author.bind('<Button-1>', lambda event: webbrowser.open('https://github.com/ssantosv'))
        author.bind('<Enter>', lambda event: author.configure(fg='#3876bd', font=('Segoe UI', 8, 'underline')))
        author.bind('<Leave>', lambda event: author.configure(fg='#8a8f98', font=('Segoe UI', 8)))
        self.load()
        initial = self.vars['rtsp'].get()
        self.connection.url.set(initial)
        if initial:
            self.connection.notebook.select(self.connection.advanced)
            self.connection.active_mode = 'url'
            try:
                split_url(initial)
                self.connection.import_url(initial)
                self.connection.remember.set(True)
            except ValueError:
                pass
        self.connection.transport = lambda: self.vars['transporte'].get()
        self.connection.ffmpeg = self.find_ffmpeg
        self.connection.logger = self.write_log
        for key, value in self.slider_vars.items():
            try:
                current = int(self.vars[key].get())
                self.sliders[key].configure(to=max(120, current))
                value.set(current)
            except ValueError:
                value.set(0)
        resolution = self.vars['ancho'].get() + ' x ' + self.vars['alto'].get()
        choices = list(self.resolution_box['values'])
        if resolution not in choices:
            self.resolution_box.configure(values=choices + [resolution])
        self.resolution.set(resolution)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.update_buttons()
        self.after(100, self.tick)
        self.after(500, self.autostart)

    def clear_log(self):
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')

    def move_slider(self, key, value):
        self.vars[key].set(str(round(float(value))))

    def update_source_size(self, width, height):
        if width < 16 or height < 16:
            return
        self.source_size = (width, height)
        maximum = max(1, height // 4)
        for key, scale in self.sliders.items():
            current = int(self.vars[key].get() or 0)
            scale.configure(to=max(maximum, current))
            self.slider_vars[key].set(current)
        self.band_info.set(f'Input {width}x{height}. Typical range 0-{maximum} px per bar. Click Save to apply.')

    def set_resolution(self, event=None):
        width, height = self.resolution.get().split(' x ')
        self.vars['ancho'].set(width)
        self.vars['alto'].set(height)

    def make_icons(self):
        self.icons = {}
        for name, color in [('Start', '#209750'), ('Stop', '#cc4242'), ('Save', '#3876bd'), ('logs', '#d49a25'), ('previa', '#3876bd'), ('cerrar_previa', '#cc4242'), ('Restart', '#3876bd'), ('copiar', '#3876bd')]:
            im = Image.new('RGBA', (22, 22), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            if name == 'Start':
                d.polygon([(6, 3), (19, 11), (6, 19)], fill=color)
            elif name == 'Stop':
                d.rounded_rectangle((4, 4, 18, 18), radius=2, fill=color)
            elif name == 'Save':
                d.rounded_rectangle((3, 3, 19, 19), radius=2, fill=color)
                d.rectangle((6, 4, 15, 9), fill='white')
                d.rectangle((7, 13, 15, 18), fill='white')
            elif name == 'Restart':
                d.arc((3, 3, 19, 19), 40, 315, fill=color, width=3)
                d.polygon([(16, 2), (21, 8), (14, 8)], fill=color)
            elif name == 'copiar':
                d.rectangle((3, 3, 14, 16), outline=color, width=2)
                d.rectangle((8, 7, 19, 20), fill='white', outline=color, width=2)
            elif name == 'cerrar_previa':
                d.ellipse((1, 5, 21, 17), outline=color, width=2)
                d.line((3, 20, 20, 2), fill=color, width=2)
            elif name == 'logs':
                d.rectangle((4, 2, 18, 20), outline=color, width=2)
                for y in (7, 11, 15):
                    d.line((7, y, 15, y), fill=color, width=2)
            else:
                d.ellipse((1, 5, 21, 17), outline=color, width=2)
                d.ellipse((8, 8, 14, 14), fill=color)
            self.icons[name] = ImageTk.PhotoImage(im)

    def set_app_icon(self):
        icon_path = RESOURCE_DIR / 'camara-imou-control.ico'
        png_path = RESOURCE_DIR / 'camara-imou-control.png'

        try:
            if icon_path.is_file():
                self.iconbitmap(str(icon_path))
        except Exception:
            pass

        try:
            if png_path.is_file():
                logo = Image.open(png_path).convert('RGBA')
                logo.thumbnail((96, 96), Image.LANCZOS)
                self.app_logo = ImageTk.PhotoImage(logo)
        except Exception:
            self.app_logo = None
        
    def copy_logs(self):
        self.clipboard_clear()
        self.clipboard_append(self.log.get('1.0', 'end-1c'))

    def load(self):
        defaults = {'rtsp': '', 'ancho': '1280', 'alto': '720', 'dispositivo': '0', 'transporte': 'tcp', 'franja_negra_arriba': '70', 'franja_negra_abajo': '30', 'recorte_izquierda': '0', 'recorte_arriba': '0', 'recorte_derecha': '0', 'recorte_abajo': '0'}
        p = configparser.ConfigParser(interpolation=None)
        try:
            if not CONFIG_PATH.is_file():
                plantilla = BASE / 'config.ini'
                if plantilla.is_file():
                    shutil.copy2(plantilla, CONFIG_PATH)
            p.read(CONFIG_PATH, encoding='utf-8-sig')
            for k, v in self.vars.items():
                v.set(p.get('video', k, fallback=defaults[k]))
            self.flip.set(p.get('video', 'voltear_vertical', fallback='1') == '1')
        except Exception as e:
            messagebox.showerror('Configuration', str(e))

    @staticmethod
    def find_ffmpeg():
        import shutil
        local = BASE / 'ffmpeg.exe'
        return str(local) if local.is_file() else shutil.which('ffmpeg')

    def autostart(self):
        self.kill_orphan_motor()

        if self.connection.url.get().strip():
            self.start()
        
    def save(self):
        try:
            url = self.connection.get_url()
            self.vars['rtsp'].set(url)
            values = {k: v.get().strip() for k, v in self.vars.items()}
            for key, value in values.items():
                if key not in ('rtsp', 'transporte') and int(value) < 0:
                    raise ValueError('Numeric values cannot be negative.')
            if not 16 <= int(values['ancho']) <= 3840 or not 16 <= int(values['alto']) <= 2160:
                raise ValueError('Resolution out of bounds.')
            if not 0 <= int(values['dispositivo']) <= 41:
                raise ValueError('Unity Capture index out of bounds.')
            values['transporte'] = values['transporte'].lower()
            if values['transporte'] not in ('tcp', 'udp'):
                raise ValueError('Transport: tcp or udp.')
            source = (url, values['transporte'])
            if self.source_size and source == self.loaded_source:
                iw, ih = self.source_size
                if int(values['recorte_izquierda']) + int(values['recorte_derecha']) > iw - 16:
                    raise ValueError('Excessive horizontal crop for this input.')
                if int(values['recorte_arriba']) + int(values['recorte_abajo']) > ih - 16:
                    raise ValueError('Excessive vertical crop for this input.')
                if int(values['franja_negra_arriba']) + int(values['franja_negra_abajo']) >= ih:
                    raise ValueError('The bars cannot cover the entire image.')
            values['voltear_vertical'] = '1' if self.flip.get() else '0'
            parser = configparser.ConfigParser(interpolation=None)
            parser.read(CONFIG_PATH, encoding='utf-8-sig')
            if not parser.has_section('video'):
                parser.add_section('video')
            for key, value in values.items():
                parser.set('video', key, value)
            if self.proc is not None and self.proc.poll() is None:
                self.write_ini(parser, self.runtime_path)
            if not self.connection.remember.get():
                parser.set('video', 'rtsp', '')
            self.write_ini(parser, CONFIG_PATH)
            self.write_log('Configuration saved. Restart to change connection, resolution, or output; bars/crops are read on the fly.')
            return True
        except Exception as exc:
            messagebox.showerror('Could not save', str(exc))
            return False

    @staticmethod
    def write_ini(parser, path):
        temporary = path.with_suffix(path.suffix + '.tmp')
        with temporary.open('w', encoding='utf-16' if path.name == '.motor.ini' else 'utf-8') as stream:
            parser.write(stream)
        os.replace(temporary, path)

    def prepare_runtime(self):
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(CONFIG_PATH, encoding='utf-8-sig')
        if not parser.has_section('video'):
            parser.add_section('video')
        parser.set('video', 'rtsp', self.vars['rtsp'].get())
        self.write_ini(parser, self.runtime_path)

    def remove_runtime(self):
        for path in (self.runtime_path, self.runtime_path.with_suffix('.ini.tmp')):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                self.write_log('Could not delete the temporary INI file; check folder permissions.')

    def read_log(self, p):
        for line in iter(p.stdout.readline, b''):
            self.events.put(line.decode('utf-8', errors='replace').rstrip())
        p.stdout.close()

    def write_log(self, text):
        dimensions = re.search('Input(?: RTSP)?:\\s*(\\d+)\\s*x\\s*(\\d+)', text)
        if dimensions:
            self.update_source_size(int(dimensions.group(1)), int(dimensions.group(2)))
        text = re.sub('(?i)(rtsp://)[^\\s]+@', '\\1****@', text)
        self.log.configure(state='normal')
        self.log.insert('end', text + '\n')
        if int(self.log.index('end-1c').split('.')[0]) > 600:
            self.log.delete('1.0', '100.0')
        self.log.see('end')
        self.log.configure(state='disabled')

    def update_buttons(self):
        running = self.proc is not None and self.proc.poll() is None
        self.motor_buttons['Start'].configure(state='normal' if not running and (not self.busy) and (not self.closing) else 'disabled')
        for label in ('Stop', 'Restart'):
            self.motor_buttons[label].configure(state='normal' if running and (not self.busy) and (not self.closing) else 'disabled')
        self.state.set('Engine: closing...' if self.closing else 'Engine: stopping...' if self.busy else 'Engine: running' if running else 'Engine: stopped')

    def start(self):
        if self.busy or self.closing or (self.proc is not None and self.proc.poll() is None):
            return
        if not self.save():
            return
        self.launch_motor()
    def kill_orphan_motor(self):
        try:
            result = subprocess.run(
                ['taskkill', '/IM', 'CamaraImou.exe', '/F'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=5,
            )
            if result.returncode == 0:
                self.write_log('Previous engine detected and terminated before starting.')
        except Exception as exc:
            self.write_log('Could not check for a previous engine: ' + str(exc))
        
    def launch_motor(self):
        if self.closing or self.busy or (self.proc is not None and self.proc.poll() is None):
            return
        self.kill_orphan_motor()
        exe = BASE / 'CamaraImou.exe'
        if not exe.is_file():
            messagebox.showerror('Engine', 'CamaraImou.exe is missing next to the interface.')
            return
        try:
            self.prepare_runtime()
            process = subprocess.Popen([str(exe), '--config', str(self.runtime_path)], cwd=str(BASE), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc = process
            source = (self.vars['rtsp'].get(), self.vars['transporte'].get())
            if source != self.loaded_source:
                self.source_size = None
            self.loaded_source = source
            threading.Thread(target=self.read_log, args=(process,), daemon=True).start()
            self.write_log(f'Engine started: PID {process.pid}. This does not confirm video is being sent.')
        except Exception as exc:
            self.remove_runtime()
            messagebox.showerror('Startup', str(exc))
        self.update_buttons()

    def restart(self):
        if self.busy or self.closing:
            return
        if not self.save():
            return
        self.restart_pending = True
        self.stop()

    def stop(self):
        if self.busy:
            return
        process = self.proc
        if process is None or process.poll() is not None:
            self.proc = None
            self.finish_stop()
            return
        self.busy = True
        self.update_buttons()
        try:
            process.terminate()
            self.write_log(f'Stop requested for PID {process.pid}; waiting for it to exit.')
        except OSError as exc:
            self.write_log('Stop: ' + str(exc))
        self.after(50, lambda: self.check_stopped(process, time.monotonic() + 3))

    def check_stopped(self, process, deadline):
        if process.poll() is not None:
            process.wait()
            self.write_log(f'Engine PID {process.pid} finished (code {process.returncode}).')
            if self.proc is process:
                self.proc = None
            self.busy = False
            self.finish_stop()
            return
        if time.monotonic() >= deadline:
            try:
                process.kill()
            except OSError as exc:
                self.write_log('Could not terminate the engine: ' + str(exc))
            deadline = time.monotonic() + 3
        self.after(50, lambda: self.check_stopped(process, deadline))

    def finish_stop(self):
        self.remove_runtime()
        self.update_buttons()
        if self.closing:
            self.wait_close()
            return
        if self.restart_pending:
            self.restart_pending = False
            self.launch_motor()

    def close(self):
        if self.closing:
            return
        if self.proc is not None and self.proc.poll() is None:
            if not messagebox.askyesno('Close', 'This will stop the video engine. Continue?'):
                return
        self.closing = True
        self.restart_pending = False
        self.ptz.close()
        self.connection.close()
        if self.preview_stop:
            self.preview_stop.set()
        self.update_buttons()
        if not self.busy:
            self.stop()

    def wait_close(self):
        if self.preview_thread is not None and self.preview_thread.is_alive():
            self.after(50, self.wait_close)
            return
        self.remove_runtime()
        self.destroy()

    def toggle_preview(self):
        if self.preview_thread and self.preview_thread.is_alive():
            self.preview_stop.set()
            self.preview_state.set('Closing preview...')
            return
        if self.vars['dispositivo'].get().strip() != '0':
            messagebox.showinfo('Preview', 'The preview is locked to the first Unity Capture output (0).')
            return
        while not self.frames.empty():
            try:
                self.frames.get_nowait()
            except queue.Empty:
                break
        self.preview_stop = threading.Event()
        self.preview_button.configure(text='Close preview', image=self.icons['cerrar_previa'])
        self.preview_state.set('Opening Unity Video Capture...')
        self.preview_thread = threading.Thread(target=self.capture, args=(self.preview_stop,), daemon=True)
        self.preview_thread.start()

    def capture(self, stop):
        executable = self.find_ffmpeg()
        if not executable:
            self.events.put('Preview: ffmpeg.exe is missing next to the interface or in PATH.')
            return
        cmd = [executable, '-hide_banner', '-loglevel', 'warning', '-f', 'dshow', '-rtbufsize', '32M', '-i', 'video=Unity Video Capture', '-an', '-vf', 'fps=10,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1']
        process = None
        finished = threading.Event()
        try:
            process = subprocess.Popen(cmd, cwd=str(BASE), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)

            def errors():
                for line in iter(process.stderr.readline, b''):
                    self.events.put('FFmpeg: ' + line.decode('utf-8', errors='replace').rstrip())

            def monitor():
                while not finished.wait(0.1):
                    if stop.is_set():
                        if process.poll() is None:
                            try:
                                process.terminate()
                            except OSError:
                                pass
                        return
            threading.Thread(target=errors, daemon=True).start()
            threading.Thread(target=monitor, daemon=True).start()
            size = 640 * 360 * 3
            while not stop.is_set():
                data = bytearray()
                while len(data) < size and (not stop.is_set()):
                    chunk = process.stdout.read(size - len(data))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) != size:
                    break
                image = Image.frombytes('RGB', (640, 360), bytes(data))
                try:
                    self.frames.get_nowait()
                except queue.Empty:
                    pass
                self.frames.put_nowait(image)
        except Exception as exc:
            self.events.put('FFmpeg preview: ' + str(exc))
        finally:
            finished.set()
            if process is not None:
                if process.poll() is None:
                    try:
                        process.terminate()
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    except OSError:
                        pass
                if process.stdout:
                    process.stdout.close()

    def tick(self):
        if not self.winfo_exists():
            return
        if self.proc is not None and self.proc.poll() is not None and (not self.busy):
            self.write_log(f'Engine finished: code {self.proc.returncode}.')
            self.proc = None
            self.remove_runtime()
        for _ in range(100):
            try:
                self.write_log(self.events.get_nowait())
            except queue.Empty:
                break
        try:
            image = self.frames.get_nowait()
            image.thumbnail((max(100, self.view.winfo_width()), max(100, self.view.winfo_height())))
            self.photo = ImageTk.PhotoImage(image)
            self.view.configure(image=self.photo, text='')
            self.preview_state.set('Frame received: 640 x 360.')
        except queue.Empty:
            pass
        if self.preview_thread and (not self.preview_thread.is_alive()):
            self.preview_thread = None
            self.preview_button.configure(text='Open preview', image=self.icons['previa'])
            self.view.configure(image='', text='Preview closed')
            self.photo = None
            self.preview_state.set('Preview closed. Check the log if there was an error.')
        self.update_buttons()
        self.after(100, self.tick)
if __name__ == '__main__':
    import msvcrt
    try:
        lock = open(DATA_DIR / '.interfaz.lock', 'a+b')
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b'0')
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        root = tk.Tk(); root.withdraw()
        messagebox.showerror('Imou Camera', 'Another instance of the interface is already open, or cannot write to:\n' + str(DATA_DIR))
        root.destroy()
        sys.exit(1)
    try:
        App().mainloop()
    finally:
        lock.close()
