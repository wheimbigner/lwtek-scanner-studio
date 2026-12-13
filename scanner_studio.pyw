"""Tkinter desktop utility for LWTEK LW-6.01P scanners."""

import json
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import firmware_export
import lwtek_core as core
import native_usb
from settings import PARAMETER_EXAMPLES, SETTINGS


class Studio(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("LWTEK Scanner Studio")
        self.geometry("1180x780")
        self.minsize(960, 660)
        self.option_add("*Font", ("Segoe UI", 10))
        style = ttk.Style(self)
        style.configure("Treeview", rowheight=29)
        style.configure("Title.TLabel", font=("Segoe UI", 23, "bold"), foreground="#122536")
        style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Status.TLabel", foreground="#25435b")
        self.evidence = json.loads((core.HERE / "evidence.json").read_text(encoding="utf-8"))
        self.steps = []
        self.dirty = False
        self.devices = []
        self.records = []
        self.config_data = None
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.active = None
        self.protocol("WM_DELETE_WINDOW", self.close)

        outer = ttk.Frame(self, padding=(20, 14, 20, 12))
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="LWTEK Scanner Studio", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="LW-6.01P controller  •  LW-6.00B bootloader",
                  style="Status.TLabel").pack(anchor="w", pady=(0, 12))
        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Ready. Build a profile or open an existing configuration capture.")
        ttk.Label(outer, textvariable=self.status, style="Status.TLabel").pack(anchor="w", pady=(9, 0))
        self.build_editor()
        self.build_usb()
        self.build_direct()
        self.build_catalog()
        self.build_inspector()
        self.after(80, self.process_events)

    def tab(self, name):
        frame = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(frame, text=name)
        return frame

    def action(self, fn):
        try:
            return fn()
        except (OSError, ValueError, RuntimeError, tk.TclError) as exc:
            self.status.set(str(exc))
            messagebox.showerror("Scanner Studio", str(exc), parent=self)
            return None

    def buttons(self, parent, entries):
        line = ttk.Frame(parent)
        line.pack(fill="x", pady=(6, 6))
        for text, fn in entries:
            ttk.Button(line, text=text, command=lambda f=fn: self.action(f)).pack(side="left", padx=(0, 6))
        return line

    def combo(self, parent, var, values, event, width=30):
        box = ttk.Combobox(parent, textvariable=var, state="readonly", values=values, width=width)
        box.pack(fill="x", pady=(3, 8))
        if event:
            box.bind("<<ComboboxSelected>>", event)
        return box

    def tree(self, parent, columns, height=10):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[k for k, _, _ in columns], show="headings",
                            height=height, selectmode="browse")
        for key, heading, width in columns:
            tree.heading(key, text=heading)
            tree.column(key, width=width, minwidth=min(width, 90), stretch=width > 90)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def build_editor(self):
        self.editor = self.tab("Configure")
        panes = ttk.Panedwindow(self.editor, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left = ttk.Frame(panes, padding=(1, 0, 12, 0), width=300)
        right = ttk.Frame(panes, padding=(12, 0, 0, 0), width=660)
        panes.add(left, weight=0)
        panes.add(right, weight=1)
        self.category, self.setting, self.option, self.entry = [tk.StringVar() for _ in range(4)]
        self.guidance = tk.StringVar()
        ttk.Label(left, text="Choose a setting", style="Section.TLabel").pack(anchor="w", pady=(1, 10))
        ttk.Label(left, text="Category").pack(anchor="w")
        self.combo(left, self.category, tuple(SETTINGS), self.select_category)
        ttk.Label(left, text="Setting").pack(anchor="w")
        self.setting_box = self.combo(left, self.setting, (), self.select_setting)
        ttk.Label(left, text="Value").pack(anchor="w")
        self.value_area = ttk.Frame(left)
        self.value_area.pack(fill="x")
        ttk.Label(left, textvariable=self.guidance, wraplength=270).pack(anchor="w", pady=(4, 8))
        self.buttons(left, [("Add to profile", self.add_setting), ("Send now", self.send_setting)])
        ttk.Label(left, text="Send now uses the target in Direct USB commands. "
                            "Scan profile steps in order.",
                  wraplength=260, style="Status.TLabel").pack(anchor="w", pady=(14, 0))
        self.category.set(next(iter(SETTINGS)))
        self.select_category()

        ttk.Label(right, text="Ordered scan profile", style="Section.TLabel").pack(anchor="w")
        self.plan = self.tree(right, [("num", "#", 42), ("name", "Step", 235), ("code", "Payload", 275)], 6)
        self.plan.bind("<<TreeviewSelect>>", lambda _: self.action(self.preview))
        self.buttons(right, [("Move up", lambda: self.move_step(-1)), ("Move down", lambda: self.move_step(1)),
                             ("Remove", self.remove_step), ("Clear", self.clear_plan)])
        self.buttons(right, [("Open profile", self.open_profile), ("Save profile", self.save_profile),
                             ("Export print sheet", self.export_sheet)])
        ttk.Separator(right).pack(fill="x", pady=(4, 9))
        controls = ttk.Frame(right)
        controls.pack(fill="x")
        ttk.Label(controls, text="Scan preview", style="Section.TLabel").pack(side="left")
        ttk.Button(controls, text="Previous code", command=lambda: self.step_preview(-1)).pack(side="left", padx=(10, 3))
        ttk.Button(controls, text="Next code", command=lambda: self.step_preview(1)).pack(side="left")
        self.qr = tk.BooleanVar(value=False)
        ttk.Checkbutton(controls, text="QR instead of Code 128", variable=self.qr,
                        command=lambda: self.action(self.preview)).pack(side="right")
        self.canvas = tk.Canvas(right, height=168, background="white", highlightthickness=1,
                                highlightbackground="#c7d3dc")
        self.canvas.pack(fill="x", pady=(6, 0))
        self.canvas.bind("<Configure>", lambda _: self.draw_barcode())
        scroll = ttk.Scrollbar(right, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=scroll.set)
        scroll.pack(fill="x")
        self.preview_text = tk.StringVar(value="Add or select a step to see its barcode.")
        ttk.Label(right, textvariable=self.preview_text, wraplength=570).pack(anchor="w", pady=(5, 0))
        self.display_pattern = None
        self.display_qr = None

    def select_category(self, _=None):
        group = SETTINGS[self.category.get()]
        self.setting_box.configure(values=tuple(group))
        self.setting.set(next(iter(group)))
        self.select_setting()

    def select_setting(self, _=None):
        for child in self.value_area.winfo_children():
            child.destroy()
        name = self.setting.get()
        options = SETTINGS[self.category.get()][name]
        if name == "Custom key slot (BA11)":
            self.build_custom_key_editor(options)
        elif isinstance(options, tuple):
            self.option.set(options[0])
            self.combo(self.value_area, self.option, options, None)
            hints = {
                "Keyboard layout": "Manual labels. Selection and table application depend on the connection mode.",
                "Wireless and USB mode": "Manual labels. The transition can disconnect the current connection.",
                "Version and identity": "BA0800–BA0803 have prior hardware observations. Other forms are firmware traces.",
                "GS replacement preset": "Add after the GS enable step, which resets the selector.",
                "Trigger-linked GPIO timing": "GPIO 9 is verified in firmware. Its board wiring is unknown.",
                "USB session routing": "Ignoring the session may interrupt wired commands. Test this as a separate step.",
                "Alternate BLE keyboard profile": "Takes effect on supported transport transitions.",
                "Sleep transition feedback": "Applies to subsequent software sleep transitions while enabled.",
                "Linux Unicode keyboard entry": "Requires a host input method that accepts Ctrl+Shift+U.",
                "Escape-prefixed keyboard entry": "Enabling this clears the Linux Unicode entry flag.",
                "Russian keyboard byte order": "Applies to the Russian keyboard layout (4C).",
                "Unidentified flag 23": "The saved bit changes. No feature-specific effect has been identified.",
            }
            self.guidance.set(hints.get(name, ""))
        else:
            self.entry.set("")
            field = ttk.Entry(self.value_area, textvariable=self.entry)
            field.pack(fill="x", pady=(3, 8))
            field.bind("<Return>", lambda _: self.action(self.add_setting))
            if name == "Set clock":
                self.buttons(self.value_area, [("Use PC time",
                                                lambda: self.entry.set(datetime.now().strftime("%Y%m%d%H%M%S")))])
            self.guidance.set(options)

    def build_custom_key_editor(self, guidance):
        self.key_slot = tk.StringVar(value="1")
        self.custom_key = tk.StringVar(value="9")
        self.key_modifiers = {name: tk.BooleanVar(value=False) for name in core.CUSTOM_MODIFIERS}
        self.key_prefix = tk.BooleanVar(value=False)
        self.key_suffix = tk.BooleanVar(value=False)
        self.key_payloads = tk.StringVar()
        ttk.Label(self.value_area, text="Custom slot").pack(anchor="w")
        self.combo(self.value_area, self.key_slot, ("1", "2", "3", "4"), self.preview_custom_key)
        ttk.Label(self.value_area, text="Key").pack(anchor="w")
        self.combo(self.value_area, self.custom_key, tuple(core.CUSTOM_KEYS), self.preview_custom_key)
        modifier_row = ttk.Frame(self.value_area)
        modifier_row.pack(fill="x")
        for name, variable in self.key_modifiers.items():
            ttk.Checkbutton(modifier_row, text=name, variable=variable,
                            command=self.preview_custom_key).pack(side="left", padx=(0, 5))
        ttk.Checkbutton(self.value_area, text="Replace current prefix with this slot",
                        variable=self.key_prefix, command=self.preview_custom_key).pack(anchor="w", pady=4)
        ttk.Checkbutton(self.value_area, text="Replace current suffix with this slot",
                        variable=self.key_suffix, command=self.preview_custom_key).pack(anchor="w")
        ttk.Label(self.value_area, textvariable=self.key_payloads, wraplength=270).pack(anchor="w")
        self.guidance.set(guidance)
        self.preview_custom_key()

    def selected_custom_key_steps(self, direct=False):
        return core.custom_key_steps(
            int(self.key_slot.get()), self.custom_key.get(),
            {name: variable.get() for name, variable in self.key_modifiers.items()},
            replace_prefix=self.key_prefix.get(),
            replace_suffix=self.key_suffix.get(), direct=direct,
        )

    def preview_custom_key(self, _=None):
        slot = int(self.key_slot.get())
        self.key_payloads.set(f"Slot {slot} uses byte {slot + 3:02X} on map 0. Scan in order.\n" +
                              "\n".join(step.payload for step in self.selected_custom_key_steps()))

    @staticmethod
    def option_step(option):
        opcode, label = option.split(" ", 1)
        return core.Step(label, "%%" + opcode) if opcode in ("EnterSet", "ExitSet") else core.spec(label, opcode)

    def setting_steps(self, direct=False):
        name = self.setting.get()
        value = SETTINGS[self.category.get()][name]
        if name == "Custom key slot (BA11)":
            return self.selected_custom_key_steps(direct=direct)
        if isinstance(value, str):
            return [core.parameter(name, self.entry.get())]
        return [self.option_step(self.option.get())]

    def add_setting(self):
        steps = self.setting_steps()
        if len(self.steps) + len(steps) > 250:
            raise ValueError("A profile can contain up to 250 steps.")
        for step in steps:
            self.append_step(step)

    def send_setting(self):
        steps = self.setting_steps(direct=True)
        if self.command_devices_box.current() < 0 and not self.command_targets:
            self.refresh_command_devices()
        self.send_steps(steps)

    def append_step(self, step):
        if len(self.steps) == 250:
            raise ValueError("A profile can contain up to 250 steps.")
        self.steps.append(step)
        self.dirty = True
        self.refresh_plan(len(self.steps) - 1)
        self.tabs.select(self.editor)

    def refresh_plan(self, index=None):
        self.plan.delete(*self.plan.get_children())
        for i, step in enumerate(self.steps):
            self.plan.insert("", "end", iid=str(i), values=(i + 1, step.name, step.payload))
        if index is not None and 0 <= index < len(self.steps):
            self.plan.selection_set(str(index))
            self.plan.see(str(index))
        self.action(self.preview)

    def current_step(self):
        selected = self.plan.selection()
        return int(selected[0]) if selected else None

    def step_preview(self, delta):
        index = self.current_step()
        dest = index + delta if index is not None else 0
        if 0 <= dest < len(self.steps):
            self.plan.selection_set(str(dest))
            self.plan.see(str(dest))

    def move_step(self, delta):
        index = self.current_step()
        if index is not None and 0 <= index + delta < len(self.steps):
            dest = index + delta
            self.steps[index], self.steps[dest] = self.steps[dest], self.steps[index]
            self.dirty = True
            self.refresh_plan(dest)

    def remove_step(self):
        index = self.current_step()
        if index is not None:
            del self.steps[index]
            self.dirty = True
            self.refresh_plan(min(index, len(self.steps) - 1))

    def discard_profile(self):
        return not self.dirty or messagebox.askyesno("Unsaved profile", "Discard unsaved profile changes?", parent=self)

    def clear_plan(self):
        if self.discard_profile():
            self.steps.clear()
            self.dirty = False
            self.refresh_plan()

    def open_profile(self):
        chosen = filedialog.askopenfilename(parent=self, filetypes=[("Scan profile", "*.json"), ("All files", "*.*")])
        if chosen and self.discard_profile():
            self.steps = core.load_profile(Path(chosen))
            self.dirty = False
            self.refresh_plan(0)
            self.status.set(f"Opened {len(self.steps)} steps from {Path(chosen).name}.")

    def save_profile(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json",
                                            filetypes=[("Scan profile", "*.json")])
        if path:
            core.save_profile(Path(path), self.steps)
            self.dirty = False
            self.status.set(f"Saved {len(self.steps)} steps to {Path(path).name}.")

    def export_sheet(self):
        if not self.steps:
            raise ValueError("Add at least one step first.")
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".html",
                                            filetypes=[("Printable HTML", "*.html")])
        if path:
            Path(path).write_text(core.print_sheet(self.steps, self.qr.get()), encoding="utf-8")
            self.status.set(f"Exported {Path(path).name}. Open it in a browser to print.")

    def preview(self):
        self.display_pattern = self.display_qr = None
        self.canvas.xview_moveto(0)
        index = self.current_step()
        if index is None:
            self.preview_text.set("Add or select a step to see its barcode.")
        else:
            step = self.steps[index]
            self.preview_text.set(f"{index + 1} of {len(self.steps)}  •  {step.payload}")
            if self.qr.get():
                try:
                    zxingcpp, code = core.qr_barcode(step.payload)
                    self.display_qr = memoryview(zxingcpp.write_barcode_to_image(code)).tolist()
                except ValueError as exc:
                    self.qr.set(False)
                    self.status.set(str(exc))
            if self.display_qr is None:
                self.display_pattern = core.code128_modules(step.payload)
        self.draw_barcode()

    def draw_barcode(self):
        self.canvas.delete("all")
        width = self.canvas.winfo_width()
        content = width
        if self.display_qr:
            image = self.display_qr
            scale = max(1, 146 // len(image))
            left = (width - len(image[0]) * scale) // 2
            for y, row in enumerate(image):
                for x, pixel in enumerate(row):
                    if pixel == 0:
                        self.canvas.create_rectangle(left + x * scale, 10 + y * scale,
                                                     left + (x + 1) * scale, 10 + (y + 1) * scale,
                                                     fill="#000", width=0)
        elif self.display_pattern:
            modules = self.display_pattern
            scale = max(1, min(5, (width - 12) // len(modules)))
            content = max(width, len(modules) * scale + 20)
            left = (content - len(modules) * scale) // 2
            for i, module in enumerate(modules):
                if module == "1":
                    self.canvas.create_rectangle(left + i * scale, 23, left + (i + 1) * scale, 143,
                                                 fill="#000", width=0)
        self.canvas.configure(scrollregion=(0, 0, content, 168))

    def build_usb(self):
        frame = self.tab("USB & snapshots")
        ttk.Label(frame, text="Scanner USB configuration interface", style="Section.TLabel").pack(anchor="w")
        self.selected_device = tk.StringVar()
        self.device_box = self.combo(frame, self.selected_device, (), None)
        self.buttons(frame, [("Refresh devices", self.refresh_devices), ("Read saved settings", self.read_usb),
                             ("Cancel read", self.cancel.set), ("Set PC time via USB", self.set_usb_clock)])
        ttk.Label(frame, text="Connect the scanner directly in USB HID mode. A clock receipt confirms "
                              "queueing. Use Direct USB commands for other setup payloads.", wraplength=865).pack(anchor="w")
        ttk.Separator(frame).pack(fill="x", pady=10)
        ttk.Label(frame, text="Saved configuration records", style="Section.TLabel").pack(anchor="w")
        self.selected_record = tk.StringVar()
        self.record_box = self.combo(frame, self.selected_record, (), self.show_record)
        self.buttons(frame, [("Open capture", self.open_capture), ("Save raw capture", self.save_capture),
                             ("Compare with defaults", self.compare_defaults), ("Build restore steps", self.restore_record)])
        self.snapshot = self.tree(frame, [("key", "Field", 220), ("value", "Saved value", 580)])

    def refresh_devices(self):
        if self.active:
            raise ValueError("Wait for the USB operation to finish.")
        self.devices = core.find_scanners()
        display = [f"{i}. {row.get('product_string') or 'LWTEK scanner'}  •  "
                   f"{row.get('serial_number') or 'serial unavailable'}  •  0581:0115 MI_01"
                   for i, row in enumerate(self.devices, 1)]
        self.device_box.configure(values=display)
        self.selected_device.set(display[0] if len(display) == 1 else "")
        self.status.set(f"Found {len(display)} matching USB configuration interface(s).")

    def device_path(self):
        index = self.device_box.current()
        if index < 0:
            raise ValueError("Refresh devices and select the connected scanner.")
        if self.active:
            raise ValueError("A USB operation is already active.")
        return self.devices[index]["path"]

    def start_usb(self, name, path, job):
        self.start_device(name, path, core.scanner_device, job)

    def start_device(self, name, path, open_device, job):
        self.active = name
        self.cancel.clear()
        self.status.set(name + "…")

        def run():
            try:
                with open_device(path) as device:
                    result = job(device)
                self.events.put(("done", result))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        threading.Thread(target=run, daemon=True).start()

    def read_usb(self):
        path = self.device_path()
        self.start_usb("Reading saved settings", path, lambda dev: core.read_configuration(
            dev, self.cancel.is_set, lambda done, total: self.events.put(("progress", (done, total)))))

    def set_usb_clock(self):
        path = self.device_path()
        if not messagebox.askyesno("Set scanner clock", "Send the PC’s local date and time to the "
                                   "selected scanner via USB?", parent=self):
            return
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")

        def write(dev):
            if dev.read(core.REPORT_SIZE, 100):
                raise OSError("The interface already has a pending report. Reconnect before sending.")
            core.hid_delivery(dev, core.clock_request(stamp))
            return f"Clock command queued for {stamp}. Verify the resulting time on the scanner."

        self.start_usb("Sending clock report", path, write)

    def process_events(self):
        try:
            while True:
                event, value = self.events.get_nowait()
                if event == "progress":
                    self.status.set(f"Reading saved settings  •  {value[0]:,} / {value[1]:,} bytes")
                    continue
                if event == "direct_progress":
                    self.status.set(f"Sending direct commands  •  {value[0]} / {value[1]}")
                    continue
                if event == "native_progress":
                    self.status.set(f"Reading live settings  •  {value[0]} / {value[1]} blocks")
                    continue
                if event == "firmware_progress":
                    region, done = value
                    self.status.set(f"Reading {region}  •  {done:,} / {firmware_export.TOTAL_BYTES:,} bytes")
                    continue
                self.active = None
                if event == "error":
                    self.status.set(value)
                    if value != "Read cancelled.":
                        messagebox.showerror("USB operation", value, parent=self)
                elif isinstance(value, bytes):
                    self.action(lambda: self.load_capture(value, "USB readback"))
                elif isinstance(value, firmware_export.ExportResult):
                    self.show_firmware_export(value)
                elif isinstance(value, tuple):
                    lines, conclusion = value
                    self.log_direct("\n".join([*lines, conclusion]))
                    self.status.set(conclusion)
                else:
                    self.status.set(value)
        except queue.Empty:
            pass
        self.after(80, self.process_events)

    def build_direct(self):
        frame = self.tab("Direct USB commands")
        self.direct_tab = frame
        ttk.Label(frame, text="Send the same setup payloads over the USB cable",
                  style="Section.TLabel").pack(anchor="w")
        self.command_transport = tk.StringVar(value="USB HID")
        self.command_device = tk.StringVar()
        self.command_targets = []
        self.combo(frame, self.command_transport, ("USB HID", "USB-COM"),
                   lambda _: self.clear_command_devices())
        self.command_devices_box = self.combo(frame, self.command_device, (), None)
        self.buttons(frame, [
            ("Refresh interfaces", self.refresh_command_devices),
            ("Probe radio field", lambda: self.send_commands("probe")),
            ("Send selected profile step", lambda: self.send_commands("selected")),
            ("Send entire profile", lambda: self.send_commands("profile")),
            ("Cancel", self.cancel.set),
        ])
        ttk.Label(frame, text="HID and USB-COM are alternate USB modes. HID supports up to 57 ASCII bytes "
                              "per command. COM supports 30 ASCII bytes or 30 packed hexadecimal bytes. "
                              "Build setup profiles in Configure.",
                  wraplength=865).pack(anchor="w", pady=(4, 5))
        ttk.Label(frame, text="A HID receipt confirms queueing. COM output is shown when available. "
                              "Use Read live settings to check the values the controller is using.",
                  wraplength=865).pack(anchor="w", pady=(0, 8))
        ttk.Separator(frame).pack(fill="x", pady=(0, 7))
        ttk.Label(frame, text="Native device commands", style="Section.TLabel").pack(anchor="w")
        native = ttk.Frame(frame)
        native.pack(fill="x", pady=5)
        self.native_action = tk.StringVar()
        self.native_box = ttk.Combobox(native, textvariable=self.native_action, state="readonly", width=31)
        self.native_box.pack(side="left", padx=(0, 8))
        self.native_box.bind("<<ComboboxSelected>>", self.update_native_value)
        self.native_value = tk.StringVar()
        self.native_entry = ttk.Entry(native, textvariable=self.native_value, width=26)
        self.native_entry.pack(side="left", padx=(0, 8))
        ttk.Button(native, text="Run command", command=lambda: self.action(self.run_native)).pack(side="left")
        self.prefer_packed = tk.BooleanVar()
        self.packed_check = ttk.Checkbutton(frame, variable=self.prefer_packed,
                                            text="Prefer compact COM encoding for hex SpecCodes")
        self.packed_check.pack(anchor="w", pady=(0, 6))
        self.native_hint = tk.StringVar()
        ttk.Label(frame, textvariable=self.native_hint, wraplength=865).pack(anchor="w", pady=(0, 6))
        self.command_log = tk.Text(frame, wrap="word", state="disabled", relief="solid", borderwidth=1,
                                   padx=8, pady=6)
        self.command_log.pack(fill="both", expand=True)
        self.update_native_options()

    def update_native_options(self):
        hid = self.command_transport.get() == "USB HID"
        actions = ("HID status flags", "Radio identifier") if hid else (
            "Firmware version", "Battery level", "Inventory count (low 16 bits)",
            "Play stock feedback", "Forward UART bytes",
        )
        options = ("Read live settings", *actions)
        self.native_box.configure(values=options)
        if self.native_action.get() not in options:
            self.native_box.current(0)
        self.packed_check.configure(state="disabled" if hid else "normal")
        self.update_native_value()

    def update_native_value(self, _=None):
        action = self.native_action.get()
        uart = action == "Forward UART bytes"
        self.native_entry.configure(state="normal" if uart else "disabled")
        hints = {
            "Read live settings": "Read controller settings from RAM.",
            "HID status flags": "Show USB, radio and identity-check flags with the raw status bytes.",
            "Forward UART bytes": "Enter 1–30 hex bytes for the selected internal UART. The downstream protocol is unverified.",
            "Play stock feedback": "Queue the scanner's built-in feedback event 2. Uses the current volume.",
        }
        self.native_hint.set(hints.get(action, ""))

    def clear_command_devices(self):
        self.command_device.set("")
        self.command_devices_box.configure(values=())
        self.command_targets = []
        if hasattr(self, "native_box"):
            self.update_native_options()

    def refresh_command_devices(self):
        if self.active:
            raise ValueError("Wait for the active operation to finish.")
        self.clear_command_devices()
        if self.command_transport.get() == "USB HID":
            devices = core.find_scanners()
            self.command_targets = [row["path"] for row in devices]
            labels = [f"{i}. {row.get('product_string') or 'LWTEK scanner'}  •  "
                      f"{row.get('serial_number') or 'serial unavailable'}  •  0581:0115"
                      for i, row in enumerate(devices, 1)]
        else:
            devices = core.find_com_ports()
            self.command_targets = [row.device for row in devices]
            labels = [f"{row.device}  •  {row.description}  •  1A86:7523" for row in devices]
        self.command_devices_box.configure(values=labels)
        if len(labels) == 1:
            self.command_devices_box.current(0)
        self.status.set(f"Found {len(labels)} matching interface(s).")

    def log_direct(self, text):
        self.command_log.configure(state="normal")
        self.command_log.insert("end", text + "\n")
        self.command_log.see("end")
        self.command_log.configure(state="disabled")

    def send_commands(self, mode):
        if mode == "probe":
            steps = [core.spec("Report radio field 0", "BA0800")]
        elif mode == "selected":
            selected = self.current_step()
            if selected is None:
                raise ValueError("Select a step in Configure first.")
            steps = [self.steps[selected]]
        else:
            steps = self.steps[:]
        self.send_steps(steps)

    def send_steps(self, steps):
        if self.active:
            raise ValueError("A device operation is already active.")
        index = self.command_devices_box.current()
        if index < 0:
            self.tabs.select(self.direct_tab)
            raise ValueError("Choose the USB transport, refresh the interfaces, and select your scanner.")
        if not steps:
            raise ValueError("Add at least one step in Configure.")
        over_hid = self.command_transport.get() == "USB HID"
        prefer_packed = self.prefer_packed.get()
        encoder = core.hid_command if over_hid else lambda payload: native_usb.packed_com_command(
            payload, prefer_packed)
        packet_list = []
        for i, step in enumerate(steps, 1):
            try:
                packet_list.append((step.name, encoder(step.payload)))
            except ValueError as exc:
                raise ValueError(f"Step {i} ({step.name}). {exc}") from exc
        summary = "\n".join(f"{step.name}\n{step.payload}" for step in steps) if len(steps) <= 3 else steps[0].name
        if not messagebox.askyesno("Send setup commands",
                                   f"Send {len(steps)} command(s) to {self.command_device.get()}?\n\n{summary}",
                                   parent=self):
            return
        self.log_direct(f"\n{self.command_transport.get()}  •  {self.command_device.get()}")
        open_device = core.scanner_device if over_hid else core.com_device
        deliver = core.hid_delivery if over_hid else core.com_delivery

        def job(device):
            if over_hid and device.read(core.REPORT_SIZE, 100):
                raise OSError("The interface already has a pending report. Reconnect before sending.")
            return core.deliver_steps(device, packet_list, deliver, self.cancel.is_set,
                                      lambda done, total: self.events.put(("direct_progress", (done, total))))

        self.start_device("Sending direct commands", self.command_targets[index], open_device, job)

    def run_native(self):
        index = self.command_devices_box.current()
        if index < 0:
            raise ValueError("Refresh the interfaces and select your scanner.")
        if self.active:
            raise ValueError("A device operation is already active.")
        over_hid = self.command_transport.get() == "USB HID"
        action = self.native_action.get()
        packet = None
        if action == "Play stock feedback":
            packet = bytes.fromhex("BA0702")
        elif action == "Forward UART bytes":
            packet = native_usb.uart_payload(self.native_value.get())
            if not messagebox.askyesno("Forward UART bytes",
                                       f"Forward {packet[2:].hex(' ').upper()} to the scanner's internal UART?",
                                       parent=self):
                return

        def job(device):
            if over_hid and device.read(core.REPORT_SIZE, 100):
                raise OSError("The interface already has a pending report. Reconnect before sending.")
            if action == "Read live settings":
                fields = native_usb.read_live(device, over_hid, self.cancel.is_set,
                                              lambda done, total: self.events.put(("native_progress", (done, total))))
            elif action == "HID status flags":
                fields = native_usb.hid_status(device)
            elif action == "Radio identifier":
                fields = native_usb.radio_identifier(device)
            elif packet:
                fields = [(action, core.com_delivery(device, packet))]
            else:
                fields = native_usb.com_status(device, action)
            return [f"{key}  •  {value}" for key, value in fields], "Native command finished."

        self.log_direct(f"\n{self.command_transport.get()}  •  {action}")
        opener = core.scanner_device if over_hid else core.com_device
        self.start_device(action, self.command_targets[index], opener, job)

    def open_capture(self):
        path = filedialog.askopenfilename(parent=self,
                                          filetypes=[("Configuration captures", "*.bin"), ("All files", "*.*")])
        if path:
            file = Path(path)
            if file.stat().st_size not in (16, 244, 4096, 8192, 12288):
                raise ValueError("Open a 16-byte probe, 244-byte record, or 4, 8 or 12 KiB configuration dump.")
            data = file.read_bytes()
            reports = core.verify_capture_sidecars(file, data)
            label = f"{file.name}  •  {reports} verified report(s)" if reports else file.name
            if len(data) == 16:
                self.load_probe(data, label)
            else:
                self.load_capture(data, label)

    def load_probe(self, data, label):
        if data[:4] != bytes.fromhex("3412AA55"):
            raise ValueError("Expected the opening signature of a settings record.")
        self.config_data, self.records = data, []
        self.record_box.configure(values=())
        self.selected_record.set("Settings probe")
        word = int.from_bytes(data[4:8], "little")
        self.fill_rows(self.snapshot, [("Record start signature", "0x55AA1234"),
                                       ("Flags +04", f"0x{word:08X}"),
                                       ("Transport value", str(data[8])),
                                       ("GS replacement byte", f"{data[15]:02X}"),
                                       ("GS handling", core.gs_handling(word, data[15]))])
        self.status.set(f"{label}  •  16-byte settings probe")

    def load_capture(self, data, label):
        records = core.config_records(data)
        self.config_data, self.records = data, records
        self.record_box.configure(values=[f"{name}  •  0x{addr:06X}" if addr is not None else name
                                          for name, _, addr in records])
        self.record_box.current(len(records) - 1)
        self.show_record()
        self.status.set(f"{label}  •  {len(data):,} bytes  •  {len(records)} valid saved record(s)")

    def show_record(self, _=None):
        n = self.record_box.current()
        if n >= 0:
            self.fill_rows(self.snapshot, core.config_fields(self.records[n][1]))

    def save_capture(self):
        if self.config_data is None:
            raise ValueError("Read or open a capture first.")
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".bin",
                                            filetypes=[("Raw configuration", "*.bin")])
        if path:
            Path(path).write_bytes(self.config_data)
            self.status.set(f"Saved {Path(path).name}. Raw captures can contain pairing data.")

    def compare_defaults(self):
        index = self.record_box.current()
        if not self.records or index < 0 or self.records[0][0] != "Saved defaults":
            raise ValueError("Open a capture containing saved defaults and select a record.")
        rows = core.config_differences(self.records[0][1], self.records[index][1])
        self.fill_rows(self.snapshot, rows)
        self.status.set(f"{len(rows)} displayed difference(s) from saved defaults.")

    def restore_record(self):
        index = self.record_box.current()
        if index < 0:
            raise ValueError("Select a saved record.")
        steps = core.restore_steps(self.records[index][1])
        if len(self.steps) + len(steps) > 250:
            raise ValueError("The restore steps would exceed the 250-step profile limit.")
        first = len(self.steps)
        self.steps.extend(steps)
        self.dirty = True
        self.refresh_plan(first)
        self.tabs.select(self.editor)
        self.status.set(f"Added {len(steps)} restore steps for supported fields. Review them before scanning.")

    @staticmethod
    def fill_rows(tree, rows):
        tree.delete(*tree.get_children())
        for row in rows:
            tree.insert("", "end", values=row)

    def build_catalog(self):
        frame = self.tab("Command reference")
        self.reference_kind, self.search = tk.StringVar(value="Configure commands"), tk.StringVar()
        line = ttk.Frame(frame)
        line.pack(fill="x")
        combo = ttk.Combobox(line, state="readonly", textvariable=self.reference_kind, width=25,
                             values=("Configure commands", "Firmware handlers", "All firmware opcode slots",
                                     "Native USB commands", "Manual barcodes", "Settings fields",
                                     "Packed flags", "Runtime fields and events"))
        combo.pack(side="left", padx=(0, 8))
        combo.bind("<<ComboboxSelected>>", self.filter_catalog)
        ttk.Entry(line, textvariable=self.search).pack(side="left", fill="x", expand=True)
        ttk.Label(line, text="  Search code, field or label").pack(side="right")
        self.catalog = self.tree(frame, [("key", "Code / offset", 200), ("state", "Evidence", 160),
                                         ("meaning", "Meaning", 490)], 12)
        self.catalog.bind("<<TreeviewSelect>>", self.catalog_detail)
        detail_frame = ttk.Frame(frame)
        detail_frame.pack(fill="x", pady=(8, 0))
        self.detail = tk.Text(detail_frame, height=6, wrap="word", relief="solid", borderwidth=1,
                              state="disabled", padx=8, pady=6)
        detail_scroll = ttk.Scrollbar(detail_frame, orient="vertical", command=self.detail.yview)
        self.detail.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right", fill="y")
        self.detail.pack(side="left", fill="x", expand=True)
        self.buttons(frame, [("Copy payload / value", self.copy_catalog),
                             ("Add manual barcode to profile", self.add_manual_barcode)])
        self.search.trace_add("write", self.filter_catalog)
        self.filter_catalog()

    def configure_reference(self, dispatch):
        handlers = {row.get("payload", row.get("payload_family")): row
                    for row in dispatch["base_opcodes"] + dispatch["ba_subaddresses"]}
        rows = []
        labels = {}
        for category, controls in SETTINGS.items():
            for setting, options in controls.items():
                where = f"Configure → {category} → {setting}"
                if isinstance(options, tuple):
                    choices = [(self.option_step(option), "") for option in options]
                elif setting == "Custom key slot (BA11)":
                    choices = [(core.spec(f"Custom key slot {slot}", f"BA11{slot:02X}"),
                                f"{options}\nUse map 0 and affix byte {slot + 3:02X}. "
                                "For direct USB, Studio uses BA3E06 with the selected slot, modifiers and key usage.")
                               for slot in range(1, 5)]
                elif setting in PARAMETER_EXAMPLES:
                    example = PARAMETER_EXAMPLES[setting]
                    choices = [(core.parameter(setting, example), f"{options}\nExample input {example!r}")]
                else:
                    rows.append(("User-supplied payload", "Configure", setting, f"{where}\n{options}"))
                    continue
                for step, notes in choices:
                    opcode = step.payload.removeprefix(core.PREFIX)
                    family = core.PREFIX + opcode[:(4 if opcode.startswith("BA") else 2)]
                    row = handlers.get(family, {})
                    detail = "\n".join(filter(None, (where, notes, self.dispatch_detail(row))))
                    rows.append((step.payload, "Configure example" if notes and setting in PARAMETER_EXAMPLES
                                 else "Configure", f"{setting} · {step.name}" if setting != step.name else setting,
                                 detail))
                    labels.setdefault(family, []).append(f"{step.payload}  •  {setting} / {step.name}")
        return rows, labels

    @staticmethod
    def dispatch_detail(row):
        return "\n".join(filter(None, (row.get("meaning"), row.get("arguments"), row.get("notes"),
                                        "Image offset " + row["image_offset"] if "image_offset" in row else "")))

    def filter_catalog(self, *_):
        kind = self.reference_kind.get()
        terms = self.search.get().casefold().split()
        data = self.evidence
        entries = []
        if kind == "Configure commands":
            entries, _ = self.configure_reference(data["dispatch"])
        elif kind in ("Firmware handlers", "All firmware opcode slots"):
            dispatch = data["dispatch"]
            _, labels = self.configure_reference(dispatch)
            valid = {"handler_present", "conditional_table_index", "extended_family"}
            for row in dispatch["base_opcodes"] + dispatch["ba_subaddresses"]:
                status = row["status"]
                if kind == "Firmware handlers" and status not in valid:
                    continue
                key = row.get("payload", row.get("payload_family"))
                label = row.get("meaning") or "Default branch or unresolved behavior"
                detail = self.dispatch_detail(row)
                if key in labels:
                    detail += "\n\nConfigure\n" + "\n".join(labels[key])
                entries.append((key, status.replace("_", " "), label, detail))
        elif kind == "Native USB commands":
            entries = [(row["key"], "Native USB", row["meaning"], row["notes"])
                       for row in data["native_usb"]]
        elif kind == "Manual barcodes":
            for row in data["references"]:
                label = " / ".join(row["labels"])
                sources = [data["sources"][key] for key in row["sources"] if key in data["sources"]]
                detail = "\n".join([row["hex"].upper(), label, row["family"],
                                    f"{row['occurrences']} catalog occurrence(s)",
                                    *(f"{s['title']}  {s['url']}" for s in sources)])
                key = row["payload"] if row["payload"].isprintable() else row["hex"].upper()
                entries.append((key, "Manual or vendor source", label, detail))
        elif kind == "Settings fields":
            entries = [(row["offset"], "Record field", row["meaning"] or "Unresolved",
                        f"RAM {row['address']}\nWriters {' / '.join(row.get('spec_code_writers', []))}")
                       for row in data["flags"]["settings_bytes"]]
        elif kind == "Packed flags":
            entries = [(row["mask"], f"Bit {row['bit']}", row["meaning"],
                        f"{row['writers']}\n{row['consumer_status']}")
                       for row in data["flags"]["settings_word_bits"]]
        else:
            for row in data["flags"]["runtime_fields"]:
                writes = ", ".join(row.get("write_offsets", []))
                reads = ", ".join(row.get("read_or_use_offsets", []))
                entries.append((row["address"], "Runtime RAM", row["meaning"] or "Unresolved",
                                f"Capture writes {writes or 'unresolved'}\nCapture reads {reads or 'unresolved'}"))
            for row in data["flags"]["runtime_event_word_bits"]:
                writers = ", ".join(row.get("spec_code_writers", []))
                entries.append((f"Event bit {row['bit']}", "Runtime event", row["meaning"] or "Unresolved",
                                f"Writers {writers or 'unresolved'}"))
        self.catalog_rows = [row for row in entries if all(term in " ".join(row).casefold() for term in terms)]
        self.fill_rows(self.catalog, [row[:3] for row in self.catalog_rows])
        self.catalog_detail()

    def catalog_detail(self, _=None):
        selected = self.catalog.selection()
        text = "Select a row for arguments and provenance."
        if selected:
            key, evidence, _, detail = self.catalog_rows[self.catalog.index(selected[0])]
            text = f"{key}  •  {evidence}\n{detail}"
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.yview_moveto(0)
        self.detail.configure(state="disabled")

    def copy_catalog(self):
        selected = self.catalog.selection()
        if selected:
            self.clipboard_clear()
            self.clipboard_append(self.catalog_rows[self.catalog.index(selected[0])][0])
            self.status.set("Copied the selected value.")

    def add_manual_barcode(self):
        selected = self.catalog.selection()
        if self.reference_kind.get() != "Manual barcodes" or not selected:
            raise ValueError("Select a row in Manual barcodes.")
        key, _, label, detail = self.catalog_rows[self.catalog.index(selected[0])]
        raw = bytes.fromhex(detail.splitlines()[0])
        try:
            payload = raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("This payload uses non-ASCII bytes. Copy its hexadecimal value for reference.") from exc
        name = " ".join((label or key).split())[:150]
        self.append_step(core.Step(name, payload))
        self.status.set("Manual barcode added. Check its source model before applying it.")

    def build_inspector(self):
        frame = self.tab("Firmware & scan test")
        self.buttons(frame, [("Export firmware via USB HID", self.export_firmware),
                             ("Cancel read", self.cancel.set),
                             ("Inspect ARM image", self.open_image)])
        ttk.Label(frame, text="Export the bootloader and application from a wired USB HID scanner. "
                  "If multiple scanners are connected, select one in USB & snapshots.",
                  wraplength=865).pack(anchor="w")
        self.images = self.tree(frame, [("field", "Firmware property", 230), ("value", "Value", 550)], 7)
        ttk.Separator(frame).pack(fill="x", pady=10)
        ttk.Label(frame, text="Keyboard scan output", style="Section.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Focus the input below before scanning into a keyboard-mode connection. "
                              "Enter and Tab are captured as line ending and tab.").pack(anchor="w")
        self.scan_input = tk.Text(frame, height=5, wrap="char", relief="solid", borderwidth=1)
        self.scan_input.pack(fill="x", pady=6)
        self.buttons(frame, [("Focus input", self.scan_input.focus_set),
                             ("Show escaped output", self.show_scan), ("Clear input", self.clear_scan)])
        self.scan_value = tk.StringVar()
        ttk.Label(frame, textvariable=self.scan_value, wraplength=860).pack(anchor="w")

    def export_firmware(self):
        if self.active:
            raise ValueError("A device operation is already active.")
        if self.device_box.current() < 0:
            self.refresh_devices()
        path = self.device_path()
        scanner = self.devices[self.device_box.current()]
        parent = filedialog.askdirectory(parent=self, title="Save firmware export in a new subfolder of")
        if not parent:
            return
        self.start_usb("Reading firmware", path, lambda device: firmware_export.export_images(
            device, scanner, parent, self.cancel,
            lambda region, done: self.events.put(("firmware_progress", (region, done)))))

    def show_firmware_export(self, result):
        manifest = result.manifest
        rows = [("Export folder", str(result.folder))]
        for record in manifest["regions"]:
            label = record["region"].capitalize()
            if record.get("raw_file"):
                rows.append((label, record["raw_file"]))
            if record.get("word_reordered_file"):
                rows.append((f"{label} reordered", record["word_reordered_file"]))
                name = record["reference_image"] or "Capture differs from the supplied reference image."
                rows.append((f"{label} ARM image", name))
        self.fill_rows(self.images, rows)
        if manifest["status"] == "complete":
            self.status.set("Bootloader and application exported. See the export folder for files and checksums.")
        else:
            self.status.set(manifest["error"])

    def open_image(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("ARM images", "*.bin"), ("All files", "*.*")])
        if path:
            file = Path(path)
            if file.stat().st_size > 8 * 1024**2:
                raise ValueError("Image exceeds the 8 MiB inspection limit.")
            self.fill_rows(self.images, [("File", file.name), *core.image_report(file.read_bytes())])

    def show_scan(self):
        self.scan_value.set(repr(self.scan_input.get("1.0", "end-1c")))

    def clear_scan(self):
        self.scan_input.delete("1.0", "end")
        self.scan_value.set("")

    def close(self):
        if self.active:
            messagebox.showinfo("USB operation in progress", "Cancel the read or wait for the operation to finish.",
                                parent=self)
        elif self.discard_profile():
            self.destroy()


if __name__ == "__main__":
    Studio().mainloop()
