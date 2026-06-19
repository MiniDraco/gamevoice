"""Universal drag-select region picker -- tell GameVoice where a game's text box is.

No game cooperation required: the user drags a rectangle over the on-screen dialogue
box once, and we store it (in absolute virtual-desktop pixels) in the per-game profile.
Reading ONLY that rectangle is what guarantees we never speak the wrong UI element.

Uses only stdlib tkinter, so it adds no dependency and runs on a potato.
"""
import tkinter as tk


def _virtual_bounds():
    """Absolute bounding box of ALL monitors, so the overlay can span a multi-mon setup."""
    try:
        import mss
        with mss.mss() as sct:
            m = sct.monitors[0]  # monitor 0 == the whole virtual screen
            return m["left"], m["top"], m["width"], m["height"]
    except Exception:
        r = tk.Tk(); r.withdraw()
        w, h = r.winfo_screenwidth(), r.winfo_screenheight()
        r.destroy()
        return 0, 0, w, h


def select_region(prompt="Drag a box over the DIALOGUE TEXT, then release. Esc to cancel."):
    """Return (x, y, w, h) in absolute screen pixels, or None if cancelled."""
    vx, vy, vw, vh = _virtual_bounds()
    root = tk.Tk()
    root.overrideredirect(True)                 # no title bar
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")       # cover the whole virtual desktop
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.30)             # see the game through the dim overlay
    root.configure(bg="black")
    canvas = tk.Canvas(root, bg="black", highlightthickness=0, cursor="cross")
    canvas.pack(fill="both", expand=True)
    canvas.create_text(vw // 2, 40, text=prompt, fill="#ff00ff",
                       font=("Segoe UI", 20, "bold"))

    state = {"x0": None, "y0": None, "rect": None, "result": None}

    def on_down(e):
        state["x0"], state["y0"] = e.x, e.y
        state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y,
                                                outline="#ff00ff", width=3)

    def on_move(e):
        if state["rect"] is not None:
            canvas.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

    def on_up(e):
        x0, y0 = state["x0"], state["y0"]
        if x0 is None:
            return
        x, y = min(x0, e.x), min(y0, e.y)
        w, h = abs(e.x - x0), abs(e.y - y0)
        if w >= 8 and h >= 8:                   # ignore stray clicks
            state["result"] = (x + vx, y + vy, w, h)   # back to absolute coords
        root.destroy()

    canvas.bind("<ButtonPress-1>", on_down)
    canvas.bind("<B1-Motion>", on_move)
    canvas.bind("<ButtonRelease-1>", on_up)
    root.bind("<Escape>", lambda e: root.destroy())
    root.mainloop()
    return state["result"]


if __name__ == "__main__":
    r = select_region()
    print("selected region:", r)
