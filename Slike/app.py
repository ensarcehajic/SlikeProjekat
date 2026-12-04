import os
import cv2
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox


# Provjera da li su 4 tačke kliknute u krug (konveksan poligon bez ukrštanja)
def provjeri_redoslijed(tacke):
    if len(tacke) != 4:
        return False
    t = np.array(tacke, dtype=np.float32)
    znakovi = []

    for i in range(4):
        v1 = t[(i + 1) % 4] - t[i]
        v2 = t[(i + 2) % 4] - t[(i + 1) % 4]
        kros = np.cross(v1, v2)
        if kros == 0:
            return False
        znakovi.append(kros > 0)

    return all(znakovi) or not any(znakovi)


# Pretvaranje OpenCV (BGR) slike u Tkinter PhotoImage bez dodatnih biblioteka
def cv_u_tk_sliku(img_bgr):
    uspjeh, buffer = cv2.imencode(".png", img_bgr)
    if not uspjeh:
        return None
    return tk.PhotoImage(data=buffer.tobytes())


# --- RADNI PROZOR SA BOČNIM MENIJEM ---
class RadnaPovrsina:
    def __init__(self, parent, putanja_arene, putanje_loga):
        self.parent = parent
        self.putanja_arene = putanja_arene
        self.putanje_loga = putanje_loga

        self.originalna_arena = cv2.imread(putanja_arene)
        if self.originalna_arena is None:
            messagebox.showerror("Greška", "Nije moguće učitati sliku arene.")
            return

        # Učitavanje validnih logotipa unaprijed za brzi prikaz i obradu
        self.logotipi = []
        for putanja in putanje_loga:
            img = cv2.imread(putanja)
            if img is not None:
                self.logotipi.append({
                    "naziv": os.path.basename(putanja),
                    "putanja": putanja,
                    "slika": img,
                    "postavljen": False
                })

        if not self.logotipi:
            messagebox.showerror("Greška", "Nijedna slika logotipa nije ispravna.")
            return

        self.trenutna_arena = self.originalna_arena.copy()
        self.historija_arena = []  # Za poništavanje zadnjeg koraka (Undo)

        self.orig_H, self.orig_W = self.trenutna_arena.shape[:2]

        # Prilagodba veličine prikaza ekranu (obrada se i dalje radi u punoj rezoluciji)
        max_w, max_h = 950, 680
        faktor = min(1.0, max_w / self.orig_W, max_h / self.orig_H)
        self.disp_W = max(300, int(round(self.orig_W * faktor)))
        self.disp_H = max(200, int(round(self.orig_H * faktor)))

        # Stanje zuma i pomjeranja (Pan)
        self.zoom_scale = 1.0
        self.zoom_x1 = 0.0
        self.zoom_y1 = 0.0
        self.panning = False
        self.pan_start_x = 0
        self.pan_start_y = 0
        self.orig_pan_x1 = 0.0
        self.orig_pan_y1 = 0.0

        # Stanje slikanja / označavanja tačaka
        self.odabrani_indeks = 0
        self.aktivno_slikanje = False
        self.tacke = []
        self.mis_slika_poz = None
        self.shift_drzan = False

        # Reference na Tk slike (da ih garbage collector ne obriše)
        self.tk_slika_arene = None
        self.tk_slika_preview = None

        self.kreiraj_interfejs()
        self.osvjezi_listu_logotipa()
        self.odaberi_iz_liste_po_indeksu(0)
        self.osvjezi_prikaz_arene()

    def kreiraj_interfejs(self):
        self.prozor = tk.Toplevel(self.parent)
        self.prozor.title("Radna površina - Preslikavanje na teren")
        self.prozor.grab_set()

        glavni_okvir = tk.Frame(self.prozor, bg="#1e1e1e")
        glavni_okvir.pack(fill=tk.BOTH, expand=True)

        # --- LIJEVI DIO: PLATNO (CANVAS) SA SLIKOM ARENE ---
        lijevi_okvir = tk.Frame(glavni_okvir, bg="#111111")
        lijevi_okvir.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)

        self.lbl_uputa = tk.Label(
            lijevi_okvir,
            text="Odaberi sliku u meniju desno i klikni 'POKRENI SLIKANJE' | Scroll = Zoom | Desni klik = Pomjeri",
            bg="#252526", fg="#f0f0f0", font=("Arial", 9, "bold"), pady=6
        )
        self.lbl_uputa.pack(fill=tk.X)

        self.canvas = tk.Canvas(
            lijevi_okvir, width=self.disp_W, height=self.disp_H,
            bg="black", highlightthickness=1, highlightbackground="#444444"
        )
        self.canvas.pack(pady=(6, 0))
        self.canvas_img_id = self.canvas.create_image(0, 0, anchor=tk.NW)

        # --- DESNI DIO: BOČNI MENI (SIDEBAR) ---
        desni_meni = tk.Frame(glavni_okvir, width=290, bg="#252526", padx=12, pady=12)
        desni_meni.pack(side=tk.RIGHT, fill=tk.Y)
        desni_meni.pack_propagate(False)

        tk.Label(
            desni_meni, text="IZBOR SLIKE (LOGOTIPA)",
            bg="#252526", fg="white", font=("Arial", 10, "bold")
        ).pack(anchor=tk.W)

        # Lista učitanih logotipa
        okvir_lista = tk.Frame(desni_meni, bg="#252526")
        okvir_lista.pack(fill=tk.X, pady=(6, 10))

        scrollbar = tk.Scrollbar(okvir_lista, orient=tk.VERTICAL)
        self.lista_box = tk.Listbox(
            okvir_lista, height=7, yscrollcommand=scrollbar.set,
            bg="#333333", fg="white", selectbackground="#007acc",
            font=("Arial", 9), exportselection=False
        )
        scrollbar.config(command=self.lista_box.yview)
        self.lista_box.pack(side=tk.LEFT, fill=tk.X, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.lista_box.bind("<<ListboxSelect>>", self.na_odabir_loga)

        # Pregled (Preview) odabranog logotipa
        tk.Label(
            desni_meni, text="PREGLED ODABRANE SLIKE:",
            bg="#252526", fg="#cccccc", font=("Arial", 8, "bold")
        ).pack(anchor=tk.W, pady=(4, 2))

        self.okvir_preview = tk.Frame(desni_meni, width=260, height=125, bg="#181818", relief=tk.SUNKEN, bd=1)
        self.okvir_preview.pack(pady=(0, 12))
        self.okvir_preview.pack_propagate(False)

        self.lbl_preview = tk.Label(self.okvir_preview, bg="#181818")
        self.lbl_preview.pack(expand=True)

        # Dugmad: POKRENI SLIKANJE i ODUSTANI
        self.btn_pokreni_slikanje = tk.Button(
            desni_meni, text="POKRENI SLIKANJE",
            font=("Arial", 10, "bold"), bg="#28a745", fg="white",
            pady=7, command=self.pokreni_slikanje
        )
        self.btn_pokreni_slikanje.pack(fill=tk.X, pady=(0, 6))

        self.btn_odustani = tk.Button(
            desni_meni, text="ODUSTANI",
            font=("Arial", 10, "bold"), bg="#dc3545", fg="white",
            pady=6, state=tk.DISABLED, command=self.odustani_slikanje
        )
        self.btn_odustani.pack(fill=tk.X, pady=(0, 12))

        # Statusna poruka
        self.lbl_status = tk.Label(
            desni_meni,
            text="Status: Spreman.\nOdaberi sliku i klikni Pokreni slikanje.",
            bg="#2d2d30", fg="#ffd700", font=("Arial", 8),
            justify=tk.LEFT, wraplength=255, padx=8, pady=8
        )
        self.lbl_status.pack(fill=tk.X, pady=(0, 12))

        # Razdjelnik
        tk.Frame(desni_meni, height=1, bg="#444444").pack(fill=tk.X, pady=6)

        # Dodatne kontrole: Poništi zadnji & Sačuvaj
        self.btn_undo = tk.Button(
            desni_meni, text="PONIŠTI ZADNJU SLIKU",
            font=("Arial", 9, "bold"), bg="#555555", fg="white",
            pady=5, state=tk.DISABLED, command=self.ponisti_zadnji
        )
        self.btn_undo.pack(fill=tk.X, pady=(6, 6))

        self.btn_sacuvaj = tk.Button(
            desni_meni, text="SAČUVAJ REZULTAT",
            font=("Arial", 10, "bold"), bg="#007acc", fg="white",
            pady=7, command=self.sacuvaj_rezultat
        )
        self.btn_sacuvaj.pack(fill=tk.X, pady=(4, 6))

        tk.Button(
            desni_meni, text="Zatvori radnu površinu",
            font=("Arial", 9), bg="#3a3a3a", fg="#dddddd",
            pady=4, command=self.prozor.destroy
        ).pack(fill=tk.X, side=tk.BOTTOM)

        # Vezivanje događaja miša i tastature na platno
        self.canvas.bind("<Motion>", self.na_pomak_misa)
        self.canvas.bind("<Button-1>", self.na_lijevi_klik)
        self.canvas.bind("<ButtonPress-3>", self.na_desni_klik_dolje)
        self.canvas.bind("<B3-Motion>", self.na_desni_klik_povuci)
        self.canvas.bind("<ButtonRelease-3>", self.na_desni_klik_gore)
        self.canvas.bind("<MouseWheel>", self.na_scroll)
        self.canvas.bind("<Button-4>", self.na_scroll)
        self.canvas.bind("<Button-5>", self.na_scroll)

        self.prozor.bind("<KeyPress-Shift_L>", lambda e: self.postavi_shift(True))
        self.prozor.bind("<KeyPress-Shift_R>", lambda e: self.postavi_shift(True))
        self.prozor.bind("<KeyRelease-Shift_L>", lambda e: self.postavi_shift(False))
        self.prozor.bind("<KeyRelease-Shift_R>", lambda e: self.postavi_shift(False))
        self.prozor.bind("<Escape>", lambda e: self.odustani_slikanje())

    # --- UPRAVLJANJE LISTOM I PREGLEDOM LOGOTIPA ---
    def osvjezi_listu_logotipa(self):
        self.lista_box.delete(0, tk.END)
        for i, item in enumerate(self.logotipi):
            oznaka = "✓ " if item["postavljen"] else "   "
            self.lista_box.insert(tk.END, f"{oznaka}{i+1}. {item['naziv']}")

    def odaberi_iz_liste_po_indeksu(self, idx):
        if 0 <= idx < len(self.logotipi):
            self.lista_box.selection_clear(0, tk.END)
            self.lista_box.selection_set(idx)
            self.lista_box.activate(idx)
            self.odabrani_indeks = idx
            self.prikazi_preview_loga(idx)

    def na_odabir_loga(self, event):
        if self.aktivno_slikanje:
            return
        selekcija = self.lista_box.curselection()
        if selekcija:
            self.odabrani_indeks = selekcija[0]
            self.prikazi_preview_loga(self.odabrani_indeks)

    def prikazi_preview_loga(self, idx):
        logo_bgr = self.logotipi[idx]["slika"]
        lh, lw = logo_bgr.shape[:2]
        skala = min(245 / lw, 115 / lh)
        nw = max(1, int(round(lw * skala)))
        nh = max(1, int(round(lh * skala)))
        umanjeno = cv2.resize(logo_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
        self.tk_slika_preview = cv_u_tk_sliku(umanjeno)
        self.lbl_preview.config(image=self.tk_slika_preview)

    # --- POKRETANJE I ODUSTAJANJE OD SLIKANJA ---
    def pokreni_slikanje(self):
        selekcija = self.lista_box.curselection()
        if not selekcija:
            messagebox.showwarning("Upozorenje", "Prvo odaberite sliku iz liste!")
            return

        self.odabrani_indeks = selekcija[0]
        self.aktivno_slikanje = True
        self.tacke = []

        # Zaključaj listu dok traje označavanje i aktiviraj dugme ODUSTANI
        self.lista_box.config(state=tk.DISABLED)
        self.btn_pokreni_slikanje.config(state=tk.DISABLED)
        self.btn_odustani.config(state=tk.NORMAL)
        self.canvas.config(cursor="crosshair")

        naziv = self.logotipi[self.odabrani_indeks]["naziv"]
        self.lbl_status.config(
            text=f"AKTIVNO: '{naziv}'\nKlikni 4 tačke u krug na terenu.\n(SHIFT = ravna linija, ODUSTANI = prekid)",
            fg="#7CFC00"
        )
        self.lbl_uputa.config(
            text=f"Postavljaš: {naziv} | Klikni 4 tačke u krug (SHIFT = ravna linija, Scroll = Zoom, Desni klik = Pomjeri)"
        )
        self.osvjezi_vektore()

    def odustani_slikanje(self):
        if not self.aktivno_slikanje:
            return
        self.aktivno_slikanje = False
        self.tacke = []
        self.mis_slika_poz = None

        self.lista_box.config(state=tk.NORMAL)
        self.btn_pokreni_slikanje.config(state=tk.NORMAL)
        self.btn_odustani.config(state=tk.DISABLED)
        self.canvas.config(cursor="")

        self.lbl_status.config(
            text="Odustali ste od postavljanja.\nOdaberite sliku i kliknite Pokreni slikanje.",
            fg="#ffd700"
        )
        self.lbl_uputa.config(
            text="Odaberi sliku u meniju desno i klikni 'POKRENI SLIKANJE' | Scroll = Zoom | Desni klik = Pomjeri"
        )
        self.osvjezi_vektore()

    # --- KOORDINATE, ZOOM I PAN ---
    def ekran_u_sliku(self, ex, ey):
        vw = self.orig_W / self.zoom_scale
        vh = self.orig_H / self.zoom_scale
        ix = self.zoom_x1 + (ex / self.disp_W) * vw
        iy = self.zoom_y1 + (ey / self.disp_H) * vh
        return ix, iy

    def slika_u_ekran(self, ix, iy):
        vw = self.orig_W / self.zoom_scale
        vh = self.orig_H / self.zoom_scale
        ex = (ix - self.zoom_x1) / vw * self.disp_W
        ey = (iy - self.zoom_y1) / vh * self.disp_H
        return ex, ey

    def na_scroll(self, event):
        ix, iy = self.ekran_u_sliku(event.x, event.y)

        if (hasattr(event, "delta") and event.delta > 0) or getattr(event, "num", None) == 4:
            novi_scale = min(15.0, self.zoom_scale * 1.25)
        else:
            novi_scale = max(1.0, self.zoom_scale / 1.25)

        self.zoom_scale = novi_scale
        vw = self.orig_W / novi_scale
        vh = self.orig_H / novi_scale

        novi_x1 = ix - (event.x / self.disp_W) * vw
        novi_y1 = iy - (event.y / self.disp_H) * vh

        self.zoom_x1 = max(0.0, min(self.orig_W - vw, novi_x1))
        self.zoom_y1 = max(0.0, min(self.orig_H - vh, novi_y1))

        self.osvjezi_prikaz_arene()

    def na_desni_klik_dolje(self, event):
        self.panning = True
        self.pan_start_x = event.x
        self.pan_start_y = event.y
        self.orig_pan_x1 = self.zoom_x1
        self.orig_pan_y1 = self.zoom_y1

    def na_desni_klik_povuci(self, event):
        if not self.panning:
            return
        vw = self.orig_W / self.zoom_scale
        vh = self.orig_H / self.zoom_scale
        dx = (event.x - self.pan_start_x) / self.disp_W * vw
        dy = (event.y - self.pan_start_y) / self.disp_H * vh
        self.zoom_x1 = max(0.0, min(self.orig_W - vw, self.orig_pan_x1 - dx))
        self.zoom_y1 = max(0.0, min(self.orig_H - vh, self.orig_pan_y1 - dy))
        self.osvjezi_prikaz_arene()

    def na_desni_klik_gore(self, event):
        self.panning = False

    def postavi_shift(self, pritisnut):
        self.shift_drzan = pritisnut
        if self.aktivno_slikanje and self.mis_slika_poz is not None:
            ex, ey = self.slika_u_ekran(*self.mis_slika_poz)
            self.izracunaj_poziciju_misa(ex, ey, pritisnut)
            self.osvjezi_vektore()

    def izracunaj_poziciju_misa(self, ex, ey, shift_aktivan):
        ix, iy = self.ekran_u_sliku(ex, ey)
        if len(self.tacke) > 0 and shift_aktivan:
            prev_x, prev_y = self.tacke[-1]
            if abs(ix - prev_x) < abs(iy - prev_y):
                ix = prev_x
            else:
                iy = prev_y

        ix = int(round(max(0, min(self.orig_W - 1, ix))))
        iy = int(round(max(0, min(self.orig_H - 1, iy))))
        self.mis_slika_poz = (ix, iy)

    def na_pomak_misa(self, event):
        if not self.aktivno_slikanje:
            return
        shift_aktivan = bool(event.state & 0x0001) or self.shift_drzan
        self.izracunaj_poziciju_misa(event.x, event.y, shift_aktivan)
        self.osvjezi_vektore()

    def na_lijevi_klik(self, event):
        if not self.aktivno_slikanje or len(self.tacke) >= 4:
            return

        shift_aktivan = bool(event.state & 0x0001) or self.shift_drzan
        self.izracunaj_poziciju_misa(event.x, event.y, shift_aktivan)
        self.tacke.append([self.mis_slika_poz[0], self.mis_slika_poz[1]])
        self.osvjezi_vektore()

        if len(self.tacke) == 4:
            if provjeri_redoslijed(self.tacke):
                # Nacrtaj zeleni poligon prije samog lijepljenja
                self.osvjezi_vektore(zeleni_okvir=True)
                self.prozor.after(450, self.primijeni_logo_na_arenu)
            else:
                messagebox.showwarning(
                    "Neispravan redoslijed",
                    "Linije se ukrštaju! Kliknite 4 tačke striktno u krug (GL -> GD -> DD -> DL)."
                )
                self.tacke = []
                self.osvjezi_vektore()

    # --- CRTANJE I PRESLIKAVANJE ---
    def osvjezi_prikaz_arene(self):
        vw = self.orig_W / self.zoom_scale
        vh = self.orig_H / self.zoom_scale
        x1 = int(round(self.zoom_x1))
        y1 = int(round(self.zoom_y1))
        x2 = max(x1 + 1, min(self.orig_W, int(round(self.zoom_x1 + vw))))
        y2 = max(y1 + 1, min(self.orig_H, int(round(self.zoom_y1 + vh))))

        isjecak = self.trenutna_arena[y1:y2, x1:x2]
        interp = cv2.INTER_NEAREST if self.zoom_scale > 3.0 else cv2.INTER_LINEAR
        prikaz_bgr = cv2.resize(isjecak, (self.disp_W, self.disp_H), interpolation=interp)

        self.tk_slika_arene = cv_u_tk_sliku(prikaz_bgr)
        self.canvas.itemconfig(self.canvas_img_id, image=self.tk_slika_arene)
        self.osvjezi_vektore()

    def osvjezi_vektore(self, zeleni_okvir=False):
        self.canvas.delete("overlay")
        if not self.aktivno_slikanje:
            return

        ekran_tacke = [self.slika_u_ekran(tx, ty) for tx, ty in self.tacke]

        if zeleni_okvir and len(ekran_tacke) == 4:
            flat = [coord for pt in ekran_tacke for coord in pt]
            self.canvas.create_polygon(flat, outline="#00ff00", fill="", width=2, tags="overlay")
            return

        for i, (ex, ey) in enumerate(ekran_tacke):
            if i > 0:
                px, py = ekran_tacke[i - 1]
                self.canvas.create_line(px, py, ex, ey, fill="#ffff00", width=2, tags="overlay")
            self.canvas.create_oval(ex - 4, ey - 4, ex + 4, ey + 4, fill="#ff2222", outline="white", tags="overlay")

        if self.mis_slika_poz is not None:
            mx, my = self.slika_u_ekran(*self.mis_slika_poz)
            if 0 < len(ekran_tacke) < 4:
                lx, ly = ekran_tacke[-1]
                self.canvas.create_line(lx, ly, mx, my, fill="#ffff00", width=1, dash=(4, 2), tags="overlay")
            # Precizni nišan na kursoru
            self.canvas.create_line(mx - 9, my, mx + 9, my, fill="#00ffff", width=1, tags="overlay")
            self.canvas.create_line(mx, my - 9, mx, my + 9, fill="#00ffff", width=1, tags="overlay")

    def primijeni_logo_na_arenu(self):
        if len(self.tacke) != 4:
            return

        # Spremi prethodno stanje za Undo
        self.historija_arena.append((self.trenutna_arena.copy(), self.odabrani_indeks))
        self.btn_undo.config(state=tk.NORMAL)

        slika_logo_cv = self.logotipi[self.odabrani_indeks]["slika"]
        tacke_arena = np.float32(self.tacke)

        visina_logo, sirina_logo = slika_logo_cv.shape[:2]
        tacke_logo = np.float32([
            [0, 0], [sirina_logo, 0], [sirina_logo, visina_logo], [0, visina_logo]
        ])

        matrica = cv2.getPerspectiveTransform(tacke_logo, tacke_arena)
        transformisan_logo = cv2.warpPerspective(slika_logo_cv, matrica, (self.orig_W, self.orig_H))

        maska = np.zeros(self.trenutna_arena.shape, dtype=np.uint8)
        cv2.fillConvexPoly(maska, np.int32(tacke_arena), (255, 255, 255))
        maska_invertovana = cv2.bitwise_not(maska)

        arena_bez_dijela = cv2.bitwise_and(self.trenutna_arena, maska_invertovana)
        self.trenutna_arena = cv2.bitwise_or(arena_bez_dijela, transformisan_logo)

        # Označi logo kao postavljen i vrati kontrole u normalan režim
        self.logotipi[self.odabrani_indeks]["postavljen"] = True
        self.osvjezi_listu_logotipa()
        self.odaberi_iz_liste_po_indeksu(self.odabrani_indeks)

        self.aktivno_slikanje = False
        self.tacke = []
        self.mis_slika_poz = None

        self.lista_box.config(state=tk.NORMAL)
        self.btn_pokreni_slikanje.config(state=tk.NORMAL)
        self.btn_odustani.config(state=tk.DISABLED)
        self.canvas.config(cursor="")

        self.lbl_status.config(
            text="Slika uspješno postavljena!\nOdaberi sljedeću sliku iz liste ili sačuvaj rezultat.",
            fg="#00ff88"
        )
        self.lbl_uputa.config(
            text="Odaberi sliku u meniju desno i klikni 'POKRENI SLIKANJE' | Scroll = Zoom | Desni klik = Pomjeri"
        )
        self.osvjezi_prikaz_arene()

    def ponisti_zadnji(self):
        if not self.historija_arena or self.aktivno_slikanje:
            return
        prethodna_slika, zadnji_idx = self.historija_arena.pop()
        self.trenutna_arena = prethodna_slika

        # Provjeri da li je taj logo još negdje postavljen u historiji
        jos_postoji = any(idx == zadnji_idx for _, idx in self.historija_arena)
        self.logotipi[zadnji_idx]["postavljen"] = jos_postoji

        self.osvjezi_listu_logotipa()
        self.odaberi_iz_liste_po_indeksu(self.odabrani_indeks)
        self.osvjezi_prikaz_arene()

        if not self.historija_arena:
            self.btn_undo.config(state=tk.DISABLED)

        self.lbl_status.config(text="Poništena zadnja postavljena slika.", fg="#ffd700")

    def sacuvaj_rezultat(self):
        putanja_spasavanja = filedialog.asksaveasfilename(
            defaultextension=".jpg",
            initialfile="rezultat_vise_slika.jpg",
            filetypes=[("JPEG slika", "*.jpg"), ("PNG slika", "*.png")]
        )
        if putanja_spasavanja:
            cv2.imwrite(putanja_spasavanja, self.trenutna_arena)
            messagebox.showinfo("Sačuvano", f"Slika je uspješno sačuvana kao:\n{putanja_spasavanja}")


# --- POČETNI GUI MENI ---
class Aplikacija:
    def __init__(self, root):
        self.root = root
        self.root.title("Multi-Logo Preslikavanje na Teren")
        self.root.geometry("450x280")
        self.root.eval('tk::PlaceWindow . center')

        self.putanja_arene = ""
        self.putanje_loga = []

        tk.Label(root, text="1. Učitajte sliku terena/arene:", font=("Arial", 10, "bold")).pack(pady=(10, 0))
        self.btn_arena = tk.Button(root, text="Odaberi sliku terena", command=self.odaberi_arenu)
        self.btn_arena.pack(pady=5)
        self.lbl_arena = tk.Label(root, text="Nije odabrano", fg="gray")
        self.lbl_arena.pack()

        tk.Label(root, text="2. Učitajte slike logotipa (odaberite više slika odjednom):", font=("Arial", 10, "bold")).pack(pady=(10, 0))
        self.btn_logo = tk.Button(root, text="Odaberi slike logotipa", command=self.odaberi_logo)
        self.btn_logo.pack(pady=5)
        self.lbl_logo = tk.Label(root, text="Nije odabrano", fg="gray")
        self.lbl_logo.pack()

        okvir_dugmad = tk.Frame(root)
        okvir_dugmad.pack(pady=20)

        self.btn_start = tk.Button(
            okvir_dugmad, text="POKRENI PRESLIKAVANJE",
            font=("Arial", 10, "bold"), bg="green", fg="white", command=self.pokreni
        )
        self.btn_start.pack(side=tk.LEFT, padx=5)

        self.btn_reset = tk.Button(
            okvir_dugmad, text="RESETUJ SVE",
            font=("Arial", 10, "bold"), bg="red", fg="white", command=self.resetuj_sve
        )
        self.btn_reset.pack(side=tk.LEFT, padx=5)

    def odaberi_arenu(self):
        putanja = filedialog.askopenfilename(filetypes=[("Slike", "*.jpg *.jpeg *.png")])
        if putanja:
            self.putanja_arene = putanja
            self.lbl_arena.config(text=os.path.basename(putanja), fg="green")

    def odaberi_logo(self):
        putanje = filedialog.askopenfilenames(filetypes=[("Slike", "*.jpg *.jpeg *.png")])
        if putanje:
            self.putanje_loga = list(putanje)
            self.lbl_logo.config(text=f"Odabrano logotipa: {len(self.putanje_loga)}", fg="green")

    def resetuj_sve(self):
        self.putanja_arene = ""
        self.putanje_loga = []
        self.lbl_arena.config(text="Nije odabrano", fg="gray")
        self.lbl_logo.config(text="Nije odabrano", fg="gray")

    def pokreni(self):
        if not self.putanja_arene or not self.putanje_loga:
            messagebox.showwarning("Upozorenje", "Molimo vas da prvo učitate teren i barem jedan logotip!")
            return
        RadnaPovrsina(self.root, self.putanja_arene, self.putanje_loga)


if __name__ == "__main__":
    root = tk.Tk()
    app = Aplikacija(root)
    root.mainloop()