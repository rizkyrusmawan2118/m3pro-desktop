#!/usr/bin/env python3
"""
FGG / Madlion M3 Pro - driver desktop sederhana (LOD, Report Rate, DPI)

Protokol diambil dari kode web driver resmi (v2-fggtest.i-game.tech/extra/m3/web).
Belum diuji langsung dengan mouse asli oleh pembuatnya -> pakai dengan hati-hati,
dan pantau kotak Log di bagian bawah.

Instalasi (Windows):
    pip install hidapi
Jalankan:
    python m3pro_desktop.py

Tutup dulu tab web driver di browser sebelum membuka aplikasi ini.
"""
import tkinter as tk
from tkinter import ttk, messagebox

try:
    import hid  # paket "hidapi"
except ImportError:
    hid = None

VIDS = (0x249A, 0x248A)          # Vendor ID FGG
USAGE_PAGE, USAGE = 0xFF01, 0x10  # interface konfigurasi (vendor defined)
RATE_MAP = {1: 1000, 2: 500, 4: 250, 8: 125}  # nilai perintah -> Hz
IC_DPI = 0x19                     # IC sensor M3 Pro (DPI 100-30000, step 100)


# ---------------------------------------------------------------- protokol
def build(cmd, sub=None, data=()):
    """Paket 33 byte: [0]=report id (0), [1]=cmd, [2]=0, [3]=1, [4]=sub, [5..]=data,
    [32]=checksum (jumlah byte 5..31 & 0xFF)."""
    e = [0] * 33
    e[1] = cmd
    if sub is not None:
        e[2], e[3], e[4] = 0, 1, sub
    for i, v in enumerate(data):
        e[5 + i] = v & 0xFF
    e[32] = sum(e[5:32]) & 0xFF
    return e


def dpi_encode(v):   # IC 0x19
    return (v - 16000) // 1000 + 160 if v > 16000 else v // 100


def dpi_decode(c):   # IC 0x19
    return 100 * c if c < 160 else (c - 160) * 1000 + 16000


class M3Error(Exception):
    pass


class M3Device:
    def __init__(self, log=print):
        self.h = None
        self.log = log
        self.ic = IC_DPI

    # -- koneksi
    @staticmethod
    def find():
        if hid is None:
            raise M3Error("Library hidapi belum terpasang. Jalankan: pip install hidapi")
        return [d for d in hid.enumerate()
                if d["vendor_id"] in VIDS
                and d.get("usage_page") == USAGE_PAGE and d.get("usage") == USAGE]

    def open(self):
        devs = self.find()
        if not devs:
            raise M3Error("Mouse tidak ditemukan. Pastikan terhubung (kabel/dongle) "
                          "dan tab web driver sudah ditutup.")
        d = devs[0]
        self.h = hid.device()
        self.h.open_path(d["path"])
        self.log(f"Terhubung: VID 0x{d['vendor_id']:04X} PID 0x{d['product_id']:04X}")

    def close(self):
        if self.h:
            self.h.close()
            self.h = None

    # -- kirim/baca
    def txn(self, pkt, tries=3):
        if not self.h:
            raise M3Error("Belum terhubung")
        for n in range(tries):
            while self.h.read(64, 0):      # buang sisa data lama
                pass
            self.log("TX " + " ".join(f"{b:02x}" for b in pkt[1:]))
            if self.h.write(bytes(pkt)) < 0:
                raise M3Error("Gagal menulis ke mouse")
            r = self.h.read(64, 1000)
            if r:
                self.log("RX " + " ".join(f"{b:02x}" for b in r))
                return list(r)
            self.log(f"Tidak ada balasan (percobaan {n + 1}/{tries})")
        raise M3Error("Mouse tidak membalas")

    # -- perintah
    def info(self):
        t = self.txn(build(16))
        did = "".join(chr(b) for b in t[4:8] if b)
        fw_raw = f"{t[9]:X}{t[8]:02X}"
        self.ic = t[10]
        return {"id": did, "fw": f"v{fw_raw[0]}.{fw_raw[-2:]}", "ic": t[10],
                "charging": t[12], "battery": t[13]}

    def get_lod(self):
        t = self.txn(build(22))
        return {"lod": t[4], "angle": t[5], "ripple": t[6], "motion": t[7]}

    def set_lod(self, lod):
        cur = self.get_lod()   # bagian lain dalam paket yang sama dipertahankan
        self.txn(build(6, 5, [lod, cur["angle"], cur["ripple"], cur["motion"]]))
        return self.get_lod()

    def get_rate(self):
        t = self.txn(build(18))
        return t[4]

    def set_rate(self, v):
        self.txn(build(2, 1, [v]))
        return self.get_rate()

    def get_dpi(self):
        t = self.txn(build(19))
        idx, cnt = (t[4] >> 4) & 15, t[4] & 15
        vals = [dpi_decode(t[5 + 4 * i] | (t[6 + 4 * i] << 8)) for i in range(6)]
        return {"index": idx, "count": cnt, "values": vals}

    def set_dpi(self, count, index, values):
        if self.ic != IC_DPI:
            raise M3Error(f"IC sensor 0x{self.ic:02X} belum didukung untuk DPI")
        data = [count | (index << 4)]
        for v in values:
            c = dpi_encode(v)
            data += [c & 0xFF, c >> 8, c & 0xFF, c >> 8]
        self.txn(build(3, 26, data))
        return self.get_dpi()


# ---------------------------------------------------------------- tampilan
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("M3 Pro Desktop")
        self.geometry("560x640")
        self.dev = M3Device(self.log)
        self.dpi_vars = [tk.StringVar() for _ in range(6)]
        self.lod_var = tk.StringVar(value="1")
        self.rate_var = tk.StringVar(value="1000")
        self.cnt_var = tk.StringVar(value="6")
        self.idx_var = tk.StringVar(value="1")
        self._ui()

    def _ui(self):
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        self.status = ttk.Label(top, text="Belum terhubung")
        self.status.pack(side="left")
        ttk.Button(top, text="Hubungkan / Segarkan", command=self.connect).pack(side="right")

        f = ttk.LabelFrame(self, text="LOD (jarak angkat)", padding=8)
        f.pack(fill="x", padx=8, pady=4)
        ttk.Radiobutton(f, text="1 mm", value="1", variable=self.lod_var).pack(side="left", padx=4)
        ttk.Radiobutton(f, text="2 mm", value="0", variable=self.lod_var).pack(side="left", padx=4)
        ttk.Button(f, text="Terapkan LOD", command=self.apply_lod).pack(side="left", padx=12)
        self.lod_raw = ttk.Label(f, text="nilai mentah: -")
        self.lod_raw.pack(side="left")

        f = ttk.LabelFrame(self, text="Report Rate", padding=8)
        f.pack(fill="x", padx=8, pady=4)
        ttk.Combobox(f, textvariable=self.rate_var, values=["125", "250", "500", "1000"],
                     width=8, state="readonly").pack(side="left")
        ttk.Label(f, text="Hz").pack(side="left", padx=4)
        ttk.Button(f, text="Terapkan", command=self.apply_rate).pack(side="left", padx=12)

        f = ttk.LabelFrame(self, text="DPI (100 - 30000, kelipatan 100)", padding=8)
        f.pack(fill="x", padx=8, pady=4)
        r = ttk.Frame(f)
        r.pack(fill="x")
        ttk.Label(r, text="Jumlah level:").pack(side="left")
        ttk.Spinbox(r, from_=1, to=6, width=3, textvariable=self.cnt_var).pack(side="left", padx=4)
        ttk.Label(r, text="Level aktif:").pack(side="left", padx=(12, 0))
        ttk.Spinbox(r, from_=1, to=6, width=3, textvariable=self.idx_var).pack(side="left", padx=4)
        g = ttk.Frame(f)
        g.pack(fill="x", pady=6)
        for i in range(6):
            ttk.Label(g, text=f"Level {i + 1}").grid(row=0, column=i, padx=4)
            ttk.Entry(g, textvariable=self.dpi_vars[i], width=7).grid(row=1, column=i, padx=4)
        ttk.Button(f, text="Terapkan DPI", command=self.apply_dpi).pack(anchor="w")

        f = ttk.LabelFrame(self, text="Log", padding=4)
        f.pack(fill="both", expand=True, padx=8, pady=4)
        self.logbox = tk.Text(f, height=10, state="disabled", font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True)

    def log(self, msg):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", msg + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def guard(self, fn):
        try:
            return fn()
        except Exception as ex:   # noqa
            self.log(f"ERROR: {ex}")
            messagebox.showerror("Error", str(ex))

    # -- aksi
    def connect(self):
        def go():
            self.dev.close()
            self.dev.open()
            i = self.dev.info()
            self.status.config(text=f"{i['id']}  fw {i['fw']}  baterai {i['battery']}%")
            self.show_lod(self.dev.get_lod())
            self.rate_var.set(str(RATE_MAP.get(self.dev.get_rate(), 1000)))
            self.show_dpi(self.dev.get_dpi())
        self.guard(go)

    def show_lod(self, d):
        self.lod_raw.config(text=f"nilai mentah: {d['lod']}")
        self.lod_var.set("1" if d["lod"] == 1 else "0")   # pola sama seperti web driver

    def show_dpi(self, d):
        self.cnt_var.set(str(d["count"]))
        self.idx_var.set(str(d["index"] + 1))
        for v, x in zip(self.dpi_vars, d["values"]):
            v.set(str(x))

    def apply_lod(self):
        self.guard(lambda: self.show_lod(self.dev.set_lod(int(self.lod_var.get()))))

    def apply_rate(self):
        inv = {v: k for k, v in RATE_MAP.items()}
        self.guard(lambda: self.rate_var.set(
            str(RATE_MAP.get(self.dev.set_rate(inv[int(self.rate_var.get())]), "?"))))

    def apply_dpi(self):
        def go():
            cnt, idx = int(self.cnt_var.get()), int(self.idx_var.get()) - 1
            vals = [int(v.get()) for v in self.dpi_vars]
            if not 1 <= cnt <= 6 or not 0 <= idx < cnt:
                raise M3Error("Jumlah level 1-6 dan level aktif harus <= jumlah level")
            for v in vals[:cnt]:
                if not 100 <= v <= 30000 or v % 100:
                    raise M3Error(f"DPI {v} tidak valid (100-30000, kelipatan 100)")
            self.show_dpi(self.dev.set_dpi(cnt, idx, vals))
        self.guard(go)


if __name__ == "__main__":
    App().mainloop()
