from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Dict, Optional

from .cli import RunConfig, run_transcription

_DONE = "___DONE___"
_ERROR = "___ERROR___"


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("合唱多声部提取 · 本地版")
        self.root.geometry("860x700")
        self.root.minsize(760, 620)

        self._queue: queue.Queue[str] = queue.Queue()
        self._running = False
        self._last_out_dir: Optional[Path] = None

        self.audio_var = tk.StringVar()
        self.out_var = tk.StringVar()
        self.voices_var = tk.StringVar(value="4")
        self.preset_var = tk.StringVar(value="auto")
        self.onset_var = tk.StringVar(value="0.50")
        self.frame_var = tk.StringVar(value="0.30")
        self.min_note_var = tk.StringVar(value="100")
        self.bpm_var = tk.StringVar(value="120")
        self.grid_var = tk.StringVar(value="4")
        self.quantize_var = tk.BooleanVar(value=False)
        self.melodia_var = tk.BooleanVar(value=False)
        self.plot_var = tk.BooleanVar(value=True)
        self.xml_var = tk.BooleanVar(value=True)
        self.csv_var = tk.BooleanVar(value=True)

        self._build_ui()
        self._poll_queue()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=14)
        main.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(
            main,
            text="本地 AI 合唱多声部提取",
            font=("PingFang SC", 18, "bold"),
        )
        title.pack(anchor=tk.W, pady=(0, 2))
        subtitle = ttk.Label(
            main,
            text="输入已分离的人声 / 合唱音频；输出分声部 MIDI、MusicXML、CSV。",
            foreground="#666666",
        )
        subtitle.pack(anchor=tk.W, pady=(0, 12))

        file_frame = ttk.LabelFrame(main, text="输入与输出", padding=10)
        file_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(file_frame, text="音频文件：").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(file_frame, textvariable=self.audio_var, width=68).grid(row=0, column=1, sticky=tk.EW, padx=6)
        ttk.Button(file_frame, text="选择…", command=self._choose_audio).grid(row=0, column=2)
        ttk.Label(file_frame, text="输出目录（留空则自动生成）：").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Entry(file_frame, textvariable=self.out_var, width=68).grid(row=1, column=1, sticky=tk.EW, padx=(6, 0), pady=(8, 0))
        ttk.Button(file_frame, text="选择…", command=self._choose_out).grid(row=1, column=2, pady=(8, 0))
        file_frame.columnconfigure(1, weight=1)

        param_frame = ttk.LabelFrame(main, text="声部与识别参数", padding=10)
        param_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(param_frame, text="声部数：").grid(row=0, column=0, sticky=tk.W)
        ttk.Combobox(
            param_frame,
            textvariable=self.voices_var,
            values=["2", "3", "4"],
            state="readonly",
            width=8,
        ).grid(row=0, column=1, sticky=tk.W, padx=(4, 18))
        ttk.Label(param_frame, text="预设：").grid(row=0, column=2, sticky=tk.W)
        ttk.Combobox(
            param_frame,
            textvariable=self.preset_var,
            values=["auto", "satb", "ttbb", "ssa", "sab", "sa", "tb"],
            state="readonly",
            width=12,
        ).grid(row=0, column=3, sticky=tk.W, padx=(4, 18))
        ttk.Label(param_frame, text="BPM：").grid(row=0, column=4, sticky=tk.W)
        ttk.Entry(param_frame, textvariable=self.bpm_var, width=8).grid(row=0, column=5, sticky=tk.W, padx=4)

        ttk.Label(param_frame, text="Onset 阈值：").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Entry(param_frame, textvariable=self.onset_var, width=8).grid(row=1, column=1, sticky=tk.W, padx=(4, 18), pady=(8, 0))
        ttk.Label(param_frame, text="Frame 阈值：").grid(row=1, column=2, sticky=tk.W, pady=(8, 0))
        ttk.Entry(param_frame, textvariable=self.frame_var, width=8).grid(row=1, column=3, sticky=tk.W, padx=(4, 18), pady=(8, 0))
        ttk.Label(param_frame, text="最短音符(ms)：").grid(row=1, column=4, sticky=tk.W, pady=(8, 0))
        ttk.Entry(param_frame, textvariable=self.min_note_var, width=8).grid(row=1, column=5, sticky=tk.W, padx=4, pady=(8, 0))

        ttk.Checkbutton(param_frame, text="量化到节拍", variable=self.quantize_var).grid(row=2, column=0, sticky=tk.W, pady=(10, 0))
        ttk.Label(param_frame, text="每拍细分：").grid(row=2, column=1, sticky=tk.E, padx=(0, 4), pady=(10, 0))
        ttk.Entry(param_frame, textvariable=self.grid_var, width=6).grid(row=2, column=2, sticky=tk.W, pady=(10, 0))
        ttk.Checkbutton(param_frame, text="同音合并(单旋律)", variable=self.melodia_var).grid(row=2, column=3, columnspan=2, sticky=tk.W, pady=(10, 0))

        ttk.Checkbutton(param_frame, text="导出 MusicXML", variable=self.xml_var).grid(row=3, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Checkbutton(param_frame, text="导出 CSV", variable=self.csv_var).grid(row=3, column=1, columnspan=2, sticky=tk.W, pady=(8, 0))
        ttk.Checkbutton(param_frame, text="导出声部图 PNG", variable=self.plot_var).grid(row=3, column=3, columnspan=3, sticky=tk.W, pady=(8, 0))

        action_frame = ttk.Frame(main)
        action_frame.pack(fill=tk.X, pady=(0, 10))
        self.run_button = ttk.Button(action_frame, text="开始提取", command=self._on_run)
        self.run_button.pack(side=tk.LEFT)
        self.open_button = ttk.Button(
            action_frame,
            text="打开输出目录",
            command=self._open_output,
            state=tk.DISABLED,
        )
        self.open_button.pack(side=tk.LEFT, padx=8)
        ttk.Label(action_frame, text="首次运行会加载本地 AI 模型，请耐心等待。", foreground="#666666").pack(side=tk.LEFT, padx=12)

        log_frame = ttk.LabelFrame(main, text="运行日志", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True)
        self.log_text = ScrolledText(log_frame, height=16, wrap=tk.WORD, font=("Menlo", 11))
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log_text.configure(state=tk.DISABLED)

    def _log(self, message: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _poll_queue(self) -> None:
        try:
            while True:
                message = self._queue.get_nowait()
                if message.startswith(_DONE):
                    self._last_out_dir = Path(message[len(_DONE):])
                    self.open_button.configure(state=tk.NORMAL)
                    self._running = False
                    self.run_button.configure(state=tk.NORMAL, text="开始提取")
                    self._log("完成。")
                elif message.startswith(_ERROR):
                    self._running = False
                    self.run_button.configure(state=tk.NORMAL, text="开始提取")
                    detail = message[len(_ERROR):]
                    self._log(f"错误：{detail}")
                    messagebox.showerror("运行失败", detail)
                else:
                    self._log(message)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_queue)

    def _choose_audio(self) -> None:
        path = filedialog.askopenfilename(
            title="选择已分离的人声/合唱音频",
            filetypes=[
                ("音频文件", "*.wav *.mp3 *.m4a *.flac *.ogg *.aac"),
                ("WAV", "*.wav"),
                ("所有文件", "*.*"),
            ],
        )
        if path:
            self.audio_var.set(path)

    def _choose_out(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.out_var.set(path)

    def _open_output(self) -> None:
        if self._last_out_dir and self._last_out_dir.exists():
            subprocess.run(["open", str(self._last_out_dir)], check=False)

    def _build_config(self) -> RunConfig:
        audio = self.audio_var.get().strip()
        if not audio:
            raise ValueError("请先选择输入音频")
        return RunConfig(
            audio=audio,
            voices=int(self.voices_var.get()),
            preset=self.preset_var.get().strip(),
            out_dir=self.out_var.get().strip() or None,
            onset_threshold=float(self.onset_var.get()),
            frame_threshold=float(self.frame_var.get()),
            min_note_ms=int(self.min_note_var.get()),
            bpm=float(self.bpm_var.get()),
            quantize=bool(self.quantize_var.get()),
            grid=int(self.grid_var.get()),
            melodia_trick=bool(self.melodia_var.get()),
            plot=bool(self.plot_var.get()),
            musicxml=bool(self.xml_var.get()),
            csv=bool(self.csv_var.get()),
        )

    def _on_run(self) -> None:
        if self._running:
            return
        try:
            config = self._build_config()
        except Exception as exc:
            messagebox.showwarning("参数错误", str(exc))
            return

        self._running = True
        self._last_out_dir = None
        self.open_button.configure(state=tk.DISABLED)
        self.run_button.configure(state=tk.DISABLED, text="运行中…")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

        def worker() -> None:
            try:
                result = run_transcription(config, log=self._queue.put)
                self._queue.put(_DONE + str(result["out_dir"]))
            except Exception as exc:
                self._queue.put(_ERROR + str(exc))

        threading.Thread(target=worker, daemon=True).start()


def launch_gui() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()
