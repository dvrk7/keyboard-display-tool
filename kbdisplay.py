import queue
import tkinter as tk
import _tkinter
from pynput import keyboard, mouse
from pathlib import Path
import json
import os
import sys
if sys.platform.startswith("win"):
    from ctypes import windll

print_to_console = False

PRESS_EVENTS = {0x0100, 0x0104}  #WM_KEYDOWN, WM_SYSKEYDOWN
RELEASE_EVENTS = {0x0101, 0x0105}  #WM_KEYUP, WM_SYSKEYUP
LLKHF_EXTENDED = 0x01

NUMPAD_SCANCODES = {
    0x52: "num0", 0x4F: "num1", 0x50: "num2", 0x51: "num3", 0x4B: "num4", 0x4C: "num5",
    0x4D: "num6", 0x47: "num7", 0x48: "num8", 0x49: "num9", 0x53: "num.",
}

FAKE_KEY_SCANCODES = {0x21D, 0x22a, 0x236}

VK_NAMES = {
    0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x13: "pause", 0x14: "caps_lock", 0x1B: "esc", 0x20: "space",
    0x21: "pg_up", 0x22: "pg_down", 0x23: "end", 0x24: "home",
    0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
    0x2c: "prt_sc", 0x2d: "insert", 0x2e: "delete",
    0x5b: "win", 0x5d: "menu",
    0x6A: "num*", 0x6B: "num+", 0x6D: "num-", 0x6E: "num.", 0x6F: "num/",
    0x90: "num_lock", 0x91: "scroll_lock",
    0xA0: "shift_l", 0xA1: "shift_r", 0xA2: "ctrl_l", 0xA3: "ctrl_r",
    0xA4: "alt_l", 0xA5: "alt_r",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".",
    0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}

def parse_key(data):
    scan_code = data.scanCode
    virtual_key = data.vkCode
    is_extended = bool(data.flags & LLKHF_EXTENDED)

    key_id = (is_extended, scan_code) #unique identifier - e.g. num8 and uparrow have the same scancode, but uparrow is an extended key

    if(print_to_console):
        print("scan code: ", hex(scan_code), scan_code)
        print("virtual key: ", hex(virtual_key), virtual_key)
        print("extended: ", is_extended)

    if not is_extended and scan_code in NUMPAD_SCANCODES:
        return key_id, NUMPAD_SCANCODES[scan_code]
    if is_extended and scan_code == 0x1C: #same scancode and vk as enter
        return key_id, "num_enter"
    if 0x30 <= virtual_key <= 0x39 or 0x41 <= virtual_key <= 0x5A: #alnum keys
        return key_id, chr(virtual_key).lower()
    if 0x70 <= virtual_key <= 0x87: #f keys
        return key_id, "f" + str(virtual_key-111)
    return key_id, VK_NAMES.get(virtual_key)


def dict_to_text(d):
    res = " ".join(d.values())
    return res

def make_appwindow(root): #makes window an app window rather than tooltip despite overrideredirect
    root.update_idletasks()  # force tkinter to create hwnd immediately
    hwnd = windll.user32.GetParent(root.winfo_id())
    if not hwnd:
        hwnd = root.winfo_id()

    GWL_EXSTYLE = -20 #const flags
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_TOOLWINDOW = 0x00000080

    #we get window extended style flags and change them bitwise
    ex_style = windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    ex_style &= ~WS_EX_TOOLWINDOW
    ex_style |= WS_EX_APPWINDOW
    windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)

    root.wm_withdraw() #hide and unhide the window to force flag rescanning
    root.wm_deiconify()

def get_config_file_location():
    if sys.platform.startswith("win"):
        base_dir = Path(os.getenv("APPDATA", Path.home()))
    elif sys.platform.startswith("darwin"):
        base_dir = Path.home() / "Library" / "Application Support"
    else:
        base_dir = Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config"))

    directory = base_dir / "kbdisplay"
    directory.mkdir(parents=True, exist_ok=True) #create dir and parents if it doesn't exist yet
    return directory / "config.json"

def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", Path(__file__).resolve().parent) #falls back to file's parent directory if _MEIPASS doesn't exist
    return Path(base_path) / relative_path

def resize_cursor():
    if sys.platform.startswith("win"):
        return "size_nw_se"
    elif sys.platform.startswith("darwin"):
        return "resizenwse"
    else:
        return "bottom_right_corner"


class KBDApp:

    def __init__(self, root):
        self.config = self.load_config()

        self.keys_active = {}
        self.scroll_clearing_tasks = {}

        self.root = root
        self.root.title("keyboard display")

        icon_path = resource_path("bkbd.ico")
        if sys.platform.startswith("win") and icon_path.exists():
            self.root.iconbitmap(default=str(icon_path)) #default so popups also feature the icon

        self.transparent_hex = "#000001" #makes it impossible to have 000001 as bg color at the moment

        if sys.platform.startswith("win"):
            self.root.wm_attributes("-transparentcolor", self.transparent_hex)
        #elif sys.platform.startswith("darwin"):
        #    self.root.wm_attributes("-transparent", True)

        self.root.overrideredirect(True)
        self.menu = tk.Menu(self.root, tearoff=0)

        self.window_size_x = self.config["window_size_x"]
        self.window_size_y = self.config["window_size_y"]
        self.root.geometry(f"{self.window_size_x}x{self.window_size_y}")
        self.root.geometry(self.config["window_pos"])
        self.bg_hex = self.config["bg_hex"]
        self.label_bg_hex = self.config["label_bg_hex"]
        self.font = self.config["font"]
        self.font_size = self.config["font_size"]
        self.font_color = self.config["font_color"]
        self.label = tk.Label(self.root, font=(self.font, self.font_size), fg=self.font_color, bg=self.bg_hex) #label invisible at first
        self.label.pack()
        self.show_mouse_pos = tk.BooleanVar(value=self.config["show_mouse_pos"])
        self.keep_on_top = tk.BooleanVar(value=self.config["keep_on_top"])

        self.menu.add_checkbutton(label="show mouse position", onvalue=True, offvalue=False, variable=self.show_mouse_pos, command=self.toggle_mouse_pos)
        self.menu.add_checkbutton(label="keep on top", onvalue=True, offvalue=False, variable=self.keep_on_top, command=self.toggle_on_top)
        self.menu.add_separator()
        self.menu.add_command(label="change font", command = self.font_menu)
        self.menu.add_command(label="change background color", command = self.color_menu)
        self.menu.add_separator()
        self.menu.add_command(label="reset to default", command = self.reset_config)
        self.menu.add_separator()
        self.menu.add_command(label="exit", command=self.on_close)

        self.resize_grip = tk.Frame(self.root, bg=self.bg_hex, cursor=resize_cursor(), width=8, height=8)
        self.resize_grip.place(relx=1.0, rely=1.0, anchor="se") #relx and rely place it in the bottom right; anchor means the se corner of resize_grip is what gets placed there

        self.resize_start_x = 0
        self.resize_start_y = 0
        self.resize_start_width = 0
        self.resize_start_height = 0
        self.resize_grip.bind("<Button-1>", self.start_resize)
        self.resize_grip.bind("<B1-Motion>", self.do_resize)

        self.move_offset_x = 0 #initializing offset vars
        self.move_offset_y = 0
        self.root.bind("<Button-3>", self.show_context_menu)
        self.root.bind("<Button-1>", self.drag_set_offset)
        self.root.bind("<B1-Motion>", self.drag)

        self.root.config(bg=self.bg_hex)

        self.event_queue = queue.SimpleQueue()
        self.kb_listener = keyboard.Listener(win32_event_filter=self.win32_event_filter)
        self.kb_listener.start()
        self.mouse_listener = mouse.Listener(on_click=self.on_mouse_click, on_scroll=self.on_mouse_scroll)
        self.mouse_listener.start()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.check_mouse_position()

        self.process_events()

    def process_events(self):
        update = False
        while not self.event_queue.empty():
            action, item_id, item_name = self.event_queue.get_nowait()

            if action == "press":
                if item_id not in self.keys_active:
                    self.keys_active[item_id] = item_name
                    update = True
            elif action == "release":
                if item_id in self.keys_active:
                    del self.keys_active[item_id]
                    update = True
            elif action == "scroll":
                if item_id not in self.keys_active:
                    self.keys_active[item_id] = item_name
                    update = True
                #we cancel the task to hide scroll_down/up if user keeps scrolling
                if item_id in self.scroll_clearing_tasks: self.root.after_cancel(self.scroll_clearing_tasks[item_id])
                self.scroll_clearing_tasks[item_id] = self.root.after(100, lambda: self.clear_input(item_id))

        if update: self.update_label()
        self.root.after(10, self.process_events)

    def load_config(self):
        try:
            with open(CONFIG_FILE, "r") as file:
                return DEFAULT_CONFIG.copy() | json.load(file) #if some options missing in config file add them from DEFAULT_CONFIG
        except FileNotFoundError:
            return DEFAULT_CONFIG.copy()

    def save_config(self):
        to_save = {
            "window_size_x": self.window_size_x,
            "window_size_y": self.window_size_y,
            "window_pos": f"+{self.root.winfo_x()}+{self.root.winfo_y()}",
            "bg_hex": self.bg_hex,
            "label_bg_hex": self.label_bg_hex,
            "font_size": self.font_size,
            "font_color": self.font_color,
            "font": self.font,
            "show_mouse_pos": self.show_mouse_pos.get(),
            "keep_on_top": self.keep_on_top.get(),
        }
        with open(CONFIG_FILE, "w") as file:
            json.dump(to_save, file, indent=4)

    def reset_config(self):
        self.config = DEFAULT_CONFIG.copy()
        self.root.attributes('-topmost', True) #put window on top
        self.root.attributes('-topmost', False)
        self.reload_config()

    def reload_config(self):
        if self.config["show_mouse_pos"] != self.show_mouse_pos.get():
            self.show_mouse_pos.set(self.config["show_mouse_pos"])
            self.toggle_mouse_pos()
        if self.config["keep_on_top"] != self.keep_on_top.get():
            self.keep_on_top.set(self.config["keep_on_top"])
            self.toggle_on_top()
        self.window_size_x = self.config["window_size_x"]
        self.window_size_y = self.config["window_size_y"]
        self.root.geometry(f"{self.window_size_x}x{self.window_size_y}")
        self.root.geometry(self.config["window_pos"])
        self.update_bg(self.config["bg_hex"])
        self.update_bg(self.config["label_bg_hex"], True)
        self.font = self.config["font"]
        self.font_size = self.config["font_size"]
        self.font_color = self.config["font_color"]
        self.label.config(font=(self.font, self.font_size), fg=self.font_color, bg=self.bg_hex)

    #sets offset to keep position of the window relative to cursor, when starting to drag
    #otherwise it would snap its top-left corner to the cursor
    def drag_set_offset(self, event):
        self.move_offset_x = event.x
        self.move_offset_y = event.y

    def drag(self, event):
        #current window pos + new mouse pos - mouse pos when started dragging
        x = self.root.winfo_x() + event.x - self.move_offset_x
        y = self.root.winfo_y() + event.y - self.move_offset_y
        self.root.geometry(f"+{x}+{y}")

    def start_resize(self, event):
        self.resize_start_x = event.x_root
        self.resize_start_y = event.y_root
        self.resize_start_width = self.root.winfo_width()
        self.resize_start_height = self.root.winfo_height()
        return "break" #stops root from registering the mouse press and starting window drag logic

    def do_resize(self, event):
        self.window_size_x = max(self.resize_start_width + event.x_root - self.resize_start_x, self.label.winfo_reqwidth(), 20)
        self.window_size_y = max(self.resize_start_height + event.y_root - self.resize_start_y, self.label.winfo_reqheight(), 20)
        self.root.geometry(f"{self.window_size_x}x{self.window_size_y}")
        return "break"

    def show_context_menu(self, event):
        #x_root - absolute coordinates rather than relative to window
        self.menu.tk_popup(event.x_root, event.y_root)

    def win32_event_filter(self, msg, data):
        if data.scanCode in FAKE_KEY_SCANCODES: return

        if msg in PRESS_EVENTS:
            key_id, key_name = parse_key(data)
            if key_name:
                self.event_queue.put(("press", key_id, key_name))

        if msg in RELEASE_EVENTS:
            key_id, _ = parse_key(data)
            self.event_queue.put(("release", key_id, None))


    def check_mouse_position(self):
        if self.show_mouse_pos.get():
            x, y = self.root.winfo_pointerxy()

            if self.keys_active.get("x") != str(x) or self.keys_active.get("y") != str(y):
                self.keys_active["x"] = str(x)
                self.keys_active["y"] = str(y)
                self.update_label()

            self.root.after(16, self.check_mouse_position)

    def toggle_mouse_pos(self):
        if self.show_mouse_pos.get():
            self.check_mouse_position()
        else:
            self.keys_active.pop("x")
            self.keys_active.pop("y")
            self.root.after(0, self.update_label)

    def toggle_on_top(self):
        self.root.attributes("-topmost", self.keep_on_top.get())

    def on_mouse_click(self, x, y, button, pressed):
        labels = {"left": "lmb", "right": "rmb", "middle": "mmb"}

        if button.name not in labels: return
        button_id = labels[button.name]
        action = "press" if pressed else "release"

        self.event_queue.put((action, button_id, button_id))

    def on_mouse_scroll(self, x, y, dx, dy):
        if dy > 0: self.event_queue.put(("scroll", "scroll_up", "scroll_up"))
        elif dy < 0: self.event_queue.put(("scroll", "scroll_down", "scroll_down"))

    def clear_input(self, id_to_delete):
        if id_to_delete in self.keys_active:
            self.keys_active.pop(id_to_delete)
        self.root.after(0, self.update_label)

    def on_close(self, save_options=True):
        self.kb_listener.stop()
        self.mouse_listener.stop()
        if save_options: self.save_config()
        self.root.destroy()

    def update_label(self):
        to_display = dict_to_text(self.keys_active)
        self.label.config(text=to_display)
        if to_display == "":
            #need to set it to background colour or it would leave a small black rectangle
            self.label.config(bg=self.bg_hex)
        else:
            self.label.config(bg=self.label_bg_hex)

        new_window_width = max(self.window_size_x, self.label.winfo_reqwidth())
        new_window_height = max(self.window_size_y, self.label.winfo_reqheight())
        self.root.geometry(f"{new_window_width}x{new_window_height}")

    def update_bg(self, new_hex, apply_to_label=False):
        try:
            if new_hex[0] != '#': new_hex = "#" + new_hex
            if apply_to_label:
                self.label_bg_hex = new_hex
                self.label.config(bg=self.label_bg_hex)
            else:
                self.bg_hex = new_hex
                self.root.config(bg=self.bg_hex)
                self.resize_grip.config(bg=self.bg_hex)
            return True
        except:
            return False

    def font_menu(self):
        def apply_font():
            warning_label.config(text="")
            new_font = entry_font.get()
            new_size = entry_size.get()
            new_color = entry_color.get()

            if new_font != "":
                try:
                    self.label.config(font=(new_font, self.font_size))
                    self.font = new_font
                except:
                    self.label.config(font=("Bahnschrift", self.font_size))
                    warning_label.config(text="Not all changes could be applied")

            if new_size != "":
                try:
                    new_size = int(new_size)
                    self.label.config(font=(self.font, new_size))
                    self.font_size = new_size
                except ValueError:
                    self.label.config(font=(self.font, 20))
                    warning_label.config(text="Not all changes could be applied")

            if new_color != "":
                if new_color[0] != '#': new_color = "#" + new_color #recoloring logic should generally be refactored probably
                try:
                    self.label.config(fg=new_color)
                    self.font_color = new_color
                except _tkinter.TclError:
                    self.label.config(fg="#ffffff")
                    warning_label.config(text="Not all changes could be applied")

        top = tk.Toplevel(self.root)
        top.title("change font")
        top.geometry("220x220")

        label_font = tk.Label(top, text="font typeface (default: Bahnschrift)")
        entry_font = tk.Entry(top, width=30)
        label_size = tk.Label(top, text="font size (default: 20)")
        entry_size = tk.Entry(top, width=30)
        label_color = tk.Label(top, text="font color (default: white)")
        entry_color = tk.Entry(top, width=30)
        button = tk.Button(top, text="apply", command=apply_font)
        label_font.pack(anchor="w")
        entry_font.pack(anchor="w")
        label_size.pack(anchor="w")
        entry_size.pack(anchor="w")
        label_color.pack(anchor="w")
        entry_color.pack(anchor="w")
        button.pack()
        warning_label = tk.Label(top, text="", wraplength=200)
        warning_label.pack()

    def color_menu(self):
        top = tk.Toplevel(self.root)
        top.title("change color")
        top.geometry("220x220")

        lb = tk.Listbox(top, height=4, width=30)
        lb.insert(1, "black")
        lb.insert(2, "greenscreen")
        lb.insert(3, "transparent (windows only)")
        lb.insert(4, "custom hex (enter below first!)")
        lb.pack()

        entry = tk.Entry(top, width=30)
        entry.pack()
        apply_to_label = tk.BooleanVar()
        checkbox = tk.Checkbutton(top, text="apply to label background", onvalue=True, offvalue=False, variable=apply_to_label)
        checkbox.pack()
        warning_label = tk.Label(top, text="", fg="red", wraplength=200)
        warning_label.pack()


        def on_select(event):
            selection = lb.curselection()
            if not selection: return

            selected = lb.get(selection[0])
            warning_label.config(text="")

            if selected == "black":
                self.update_bg("#000000", apply_to_label.get())
            elif selected == "greenscreen":
                self.update_bg("#00ff00", apply_to_label.get())
            elif selected == "transparent (windows only)":
                self.update_bg(self.transparent_hex, apply_to_label.get())
                warning_label.config(text="you will only be able to interact with the app when it's displaying a keypress in transparent mode!")
            elif selected == "custom hex (enter below first!)":
                custom_hex = entry.get()
                if not self.update_bg(custom_hex, apply_to_label.get()):
                    warning_label.config(text="enter valid hex code!")

        lb.bind("<<ListboxSelect>>", on_select)

def start_app():
    root = tk.Tk()
    app = KBDApp(root)

    if sys.platform.startswith("win"):
        make_appwindow(root)

    root.mainloop()

DEFAULT_CONFIG = {
    "window_size_x": 500,
    "window_size_y": 39,
    "window_pos": "+20+20",
    "bg_hex": "#00ff00",
    "label_bg_hex": "#000000",
    "font_size": "20",
    "font_color": "#ffffff",
    "font": "Bahnschrift",
    "show_mouse_pos": False,
    "keep_on_top": False,
}
CONFIG_FILE = get_config_file_location()

if __name__ == "__main__":
    start_app()

