import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

import requests
import tkinter as tk
from tkinter import messagebox, ttk


CONFIG_PATH = Path(__file__).with_name("app_settings.json")


class UIStrings:
    TITLE = "OpenAI 文本翻译助手"
    CONFIG_SECTION = "服务配置"
    BASE_URL = "接口地址"
    MODEL = "模型"
    API_KEY = "API Key"
    PROXY = "代理（可选）"
    ENGLISH_CONTENT = "英文内容"
    TRANSLATE_HINT = "输入内容后点击下方“翻译”按钮执行"
    TRANSLATE_BUTTON = "翻译"
    TRANSLATE_LOADING = "翻译中…"
    RESULT_TRANSLATED = "翻译结果"
    RESULT_HEADINGS = "提取的一级目录"
    RESULT_COMBINED = "合并中英文文本"
    COPY = "复制"
    COPY_TRANSLATED = "复制翻译结果"
    COPY_HEADINGS = "复制一级目录"
    COPY_COMBINED = "复制中英文合并"


class Messages:
    CONFIG_CORRUPT_TITLE = "配置文件损坏"
    CONFIG_CORRUPT_BODY = "配置文件无法读取，已恢复为默认设置。"
    MISSING_KEY = "请先配置 OpenAI API Key。"
    INVALID_BASE_URL = "请设置有效的 OpenAI 接口地址。"
    INVALID_MODEL = "请设置有效的模型名称。"
    INPUT_ERROR_TITLE = "输入错误"
    INPUT_ERROR_BODY = "请输入要翻译的英文内容。"
    TRANSLATE_FAILED_TITLE = "翻译失败"
    NO_CONTENT_TITLE = "复制"
    NO_CONTENT_BODY = "暂无可复制的内容。"
    COPY_SUCCESS_TITLE = "复制成功"
    COPY_SUCCESS_BODY = "内容已复制到剪贴板。"


@dataclass
class AppConfig:
    api_key: str = ""
    base_urls: List[str] = field(default_factory=lambda: ["https://openrouter.ai/api/v1"])
    selected_base_url: str = "https://openrouter.ai/api/v1"
    models: List[str] = field(default_factory=lambda: ["openai/gpt-4o-mini"])
    selected_model: str = "openai/gpt-4o-mini"
    proxy: str = "127.0.0.1:10808"

    def to_dict(self) -> Dict[str, object]:
        return {
            "api_key": self.api_key,
            "base_urls": self.base_urls,
            "selected_base_url": self.selected_base_url,
            "models": self.models,
            "selected_model": self.selected_model,
            "proxy": self.proxy,
        }


class ConfigManager:
    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self.config = AppConfig()
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            self._ensure_defaults()
            self.save()
            return

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            messagebox.showwarning(Messages.CONFIG_CORRUPT_TITLE, Messages.CONFIG_CORRUPT_BODY)
            self._ensure_defaults()
            self.save()
            return

        self.config.api_key = str(raw.get("api_key", self.config.api_key))
        self.config.base_urls = self._sanitize_list(raw.get("base_urls"), self.config.base_urls)
        self.config.selected_base_url = str(
            raw.get("selected_base_url", self.config.selected_base_url)
        ).strip() or self.config.base_urls[0]
        self.config.models = self._sanitize_list(raw.get("models"), self.config.models)
        self.config.selected_model = str(raw.get("selected_model", self.config.selected_model)).strip()
        self.config.proxy = str(raw.get("proxy", self.config.proxy)).strip()

        self._ensure_defaults()
        self.save()

    def _ensure_defaults(self) -> None:
        if not self.config.base_urls:
            self.config.base_urls = ["https://openrouter.ai/api/v1"]
        if self.config.selected_base_url not in self.config.base_urls:
            self.config.base_urls.insert(0, self.config.selected_base_url)
        if not self.config.selected_base_url:
            self.config.selected_base_url = self.config.base_urls[0]

        if not self.config.models:
            self.config.models = ["openai/gpt-4o-mini"]
        if self.config.selected_model not in self.config.models:
            self.config.models.insert(0, self.config.selected_model)
        if not self.config.selected_model:
            self.config.selected_model = self.config.models[0]

        if not self.config.proxy:
            self.config.proxy = "127.0.0.1:10808"

    def _sanitize_list(self, value, fallback: List[str]) -> List[str]:
        if isinstance(value, list):
            cleaned = [str(item).strip() for item in value if str(item).strip()]
            return cleaned or fallback
        return fallback

    def save(self) -> None:
        self.path.write_text(json.dumps(self.config.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    def set_api_key(self, api_key: str) -> None:
        self.config.api_key = api_key
        self.save()

    def set_selected_base_url(self, base_url: str) -> None:
        base_url = base_url.strip()
        if not base_url:
            return
        if base_url not in self.config.base_urls:
            self.config.base_urls.append(base_url)
        self.config.selected_base_url = base_url
        self.save()

    def set_selected_model(self, model: str) -> None:
        model = model.strip()
        if not model:
            return
        if model not in self.config.models:
            self.config.models.append(model)
        self.config.selected_model = model
        self.save()

    def set_proxy(self, proxy: str) -> None:
        self.config.proxy = proxy.strip()
        self.save()

    def get_config(self) -> AppConfig:
        return self.config


class TranslationError(Exception):
    pass


class OpenAITranslator:
    def __init__(self, config_manager: ConfigManager) -> None:
        self.config_manager = config_manager

    def translate(self, text: str, progress_callback: Callable[[int], None]) -> str:
        config = self.config_manager.get_config()
        api_key = config.api_key.strip()
        if not api_key:
            raise TranslationError(Messages.MISSING_KEY)

        base_url = config.selected_base_url.rstrip("/")
        if not base_url:
            raise TranslationError(Messages.INVALID_BASE_URL)

        model = config.selected_model.strip()
        if not model:
            raise TranslationError(Messages.INVALID_MODEL)

        endpoint = f"{base_url}/chat/completions"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a professional translator. Translate English into Simplified Chinese. "
                        "Respond with translation only."
                    ),
                },
                {
                    "role": "user",
                    "content": text,
                },
            ],
            "temperature": 0.2,
        }

        proxies = self._build_proxies(config.proxy)

        progress_callback(20)
        try:
            response = requests.post(
                endpoint,
                headers=headers,
                json=payload,
                timeout=60,
                proxies=proxies,
            )
            progress_callback(70)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as exc:
            raise TranslationError(f"请求失败: {exc}")
        except ValueError as exc:
            raise TranslationError(f"解析响应失败: {exc}")

        try:
            content = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise TranslationError(f"响应结构异常: {exc}")

        progress_callback(100)
        return content

    def _build_proxies(self, proxy_value: str) -> Optional[Dict[str, str]]:
        proxy_value = (proxy_value or "").strip()
        if not proxy_value:
            return None

        if proxy_value.startswith(("http://", "https://", "socks5://", "socks5h://")):
            proxy_url = proxy_value
        else:
            proxy_url = f"http://{proxy_value}"

        return {"http": proxy_url, "https": proxy_url}


class TranslatorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(UIStrings.TITLE)
        self.root.geometry("820x820")

        self.config_manager = ConfigManager()
        self.translator = OpenAITranslator(self.config_manager)

        self.progress_var = tk.IntVar(value=0)
        self.translating = False
        self.progress_reset_after: Optional[str] = None

        self._apply_style()
        self._build_ui()

    def _apply_style(self) -> None:
        style = ttk.Style()
        for theme in ("vista", "xpnative", "winnative", "clam"):
            try:
                style.theme_use(theme)
                break
            except tk.TclError:
                continue

        base_bg = style.lookup("TFrame", "background") or "#ffffff"
        if not base_bg.strip():
            base_bg = "#ffffff"
        self.base_bg = base_bg

        style.configure("TFrame", background=self.base_bg)
        style.configure("TLabelframe", background=self.base_bg)
        style.configure("TLabelframe.Label", background=self.base_bg, font=("Segoe UI", 11, "bold"))
        style.configure("TLabel", background=self.base_bg, font=("Segoe UI", 11))
        style.configure("Header.TLabel", background=self.base_bg, font=("Segoe UI", 16, "bold"))
        style.configure("TButton", font=("Segoe UI", 11), padding=6)
        style.configure("Accent.TButton", font=("Segoe UI", 12, "bold"), padding=(16, 10), foreground="#1f2937", background="#e0e7ff")
        style.map(
            "Accent.TButton",
            background=[
                ("disabled", "#d4d4d8"),
                ("pressed", "#c7d2fe"),
                ("active", "#dbeafe"),
                ("!disabled", "#e0e7ff"),
            ],
            foreground=[
                ("disabled", "#6b7280"),
                ("!disabled", "#1f2937"),
            ],
        )

        self.root.configure(bg=self.base_bg)

    def _build_ui(self) -> None:
        wrapper = ttk.Frame(self.root, padding=24)
        wrapper.pack(fill=tk.BOTH, expand=True)

        header = ttk.Label(wrapper, text=UIStrings.TITLE, style="Header.TLabel")
        header.grid(row=0, column=0, sticky="w", pady=(0, 10))

        self._build_config_section(wrapper)
        self._build_input_section(wrapper)
        self._build_progress_and_action(wrapper)
        self._build_result_section(wrapper)

        for i in range(2):
            wrapper.grid_rowconfigure(i, weight=0)
        wrapper.grid_rowconfigure(3, weight=1)
        wrapper.grid_columnconfigure(0, weight=1)

    def _build_config_section(self, parent: ttk.Frame) -> None:
        config_frame = ttk.LabelFrame(parent, text=UIStrings.CONFIG_SECTION, padding=18)
        config_frame.grid(row=1, column=0, sticky="nsew", pady=(10, 20))

        config = self.config_manager.get_config()

        ttk.Label(config_frame, text=UIStrings.BASE_URL).grid(row=0, column=0, sticky="w")
        self.base_url_var = tk.StringVar(value=config.selected_base_url)
        self.base_url_combo = ttk.Combobox(
            config_frame,
            textvariable=self.base_url_var,
            values=config.base_urls,
            state="normal",
        )
        self.base_url_combo.grid(row=0, column=1, sticky="ew", padx=(12, 0))
        self.base_url_combo.bind("<<ComboboxSelected>>", lambda _: self._on_base_url_change())
        self.base_url_combo.bind("<FocusOut>", lambda _: self._on_base_url_change())
        self.base_url_combo.bind("<Return>", lambda _: self._on_base_url_change())

        ttk.Label(config_frame, text=UIStrings.MODEL).grid(row=1, column=0, sticky="w", pady=(12, 0))
        self.model_var = tk.StringVar(value=config.selected_model)
        self.model_combo = ttk.Combobox(
            config_frame,
            textvariable=self.model_var,
            values=config.models,
            state="normal",
        )
        self.model_combo.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=(12, 0))
        self.model_combo.bind("<<ComboboxSelected>>", lambda _: self._on_model_change())
        self.model_combo.bind("<FocusOut>", lambda _: self._on_model_change())
        self.model_combo.bind("<Return>", lambda _: self._on_model_change())

        ttk.Label(config_frame, text=UIStrings.API_KEY).grid(row=2, column=0, sticky="w", pady=(12, 0))
        self.api_key_var = tk.StringVar(value=config.api_key)
        self.api_key_var.trace_add("write", lambda *_: self._on_api_key_change())
        self.api_key_entry = ttk.Entry(config_frame, textvariable=self.api_key_var, show="*")
        self.api_key_entry.grid(row=2, column=1, sticky="ew", padx=(12, 0), pady=(12, 0))

        ttk.Label(config_frame, text=UIStrings.PROXY).grid(row=3, column=0, sticky="w", pady=(12, 0))
        self.proxy_var = tk.StringVar(value=config.proxy)
        self.proxy_var.trace_add("write", lambda *_: self._on_proxy_change())
        self.proxy_entry = ttk.Entry(config_frame, textvariable=self.proxy_var)
        self.proxy_entry.grid(row=3, column=1, sticky="ew", padx=(12, 0), pady=(12, 0))

        config_frame.grid_columnconfigure(1, weight=1)

    def _build_input_section(self, parent: ttk.Frame) -> None:
        input_frame = ttk.LabelFrame(parent, text=UIStrings.ENGLISH_CONTENT, padding=18)
        input_frame.grid(row=2, column=0, sticky="nsew")

        self.english_text = tk.Text(input_frame, height=12, wrap=tk.WORD, font=("Segoe UI", 11), bg="#ffffff")
        self.english_text.pack(fill=tk.BOTH, expand=True)

        controls = ttk.Frame(input_frame)
        controls.pack(fill=tk.X, pady=(12, 0))

        hint_label = ttk.Label(controls, text=UIStrings.TRANSLATE_HINT, font=("Segoe UI", 10))
        hint_label.pack(side=tk.LEFT)

        self.translate_button = ttk.Button(
            controls,
            text=UIStrings.TRANSLATE_BUTTON,
            command=self._on_translate_clicked,
            style="Accent.TButton",
            width=12,
        )
        self.translate_button.pack(side=tk.RIGHT)

    def _build_progress_and_action(self, parent: ttk.Frame) -> None:
        action_frame = ttk.Frame(parent)
        action_frame.grid(row=3, column=0, sticky="ew", pady=24)

        self.progress_bar = ttk.Progressbar(action_frame, maximum=100, variable=self.progress_var)
        self.progress_bar.pack(fill=tk.X)

    def _build_result_section(self, parent: ttk.Frame) -> None:
        result_frame = ttk.Frame(parent)
        result_frame.grid(row=4, column=0, sticky="nsew")
        parent.grid_rowconfigure(4, weight=1)

        self._create_text_panel(result_frame, UIStrings.RESULT_TRANSLATED, 0, "translated", UIStrings.COPY_TRANSLATED)
        self._create_text_panel(result_frame, UIStrings.RESULT_HEADINGS, 1, "headings", UIStrings.COPY_HEADINGS)
        self._create_text_panel(result_frame, UIStrings.RESULT_COMBINED, 2, "combined", UIStrings.COPY_COMBINED)

    def _create_text_panel(self, parent: ttk.Frame, title: str, row: int, key: str, button_text: str) -> None:
        panel = ttk.Frame(parent, padding=18)
        panel.grid(row=row, column=0, sticky="nsew", pady=(0, 16))
        parent.grid_rowconfigure(row, weight=1)

        header = ttk.Frame(panel)
        header.pack(fill=tk.X, pady=(0, 12))

        title_label = ttk.Label(header, text=title, font=("Segoe UI", 12, "bold"))
        title_label.pack(side=tk.LEFT)

        text_widget = tk.Text(panel, height=8, wrap=tk.WORD, font=("Segoe UI", 11), bg="#ffffff")

        copy_button = ttk.Button(header, text=button_text, command=lambda widget=text_widget: self._copy_text(widget))
        copy_button.pack(side=tk.RIGHT)

        text_widget.pack(fill=tk.BOTH, expand=True)

        setattr(self, f"{key}_text", text_widget)

    def _on_translate_clicked(self) -> None:
        if self.translating:
            return

        text = self.english_text.get("1.0", tk.END).strip()
        if not text:
            messagebox.showwarning(Messages.INPUT_ERROR_TITLE, Messages.INPUT_ERROR_BODY)
            return

        self._cancel_progress_reset()
        self.progress_var.set(0)
        self._set_translating(True)
        self.progress_var.set(5)

        threading.Thread(target=self._translate_in_background, args=(text,), daemon=True).start()

    def _translate_in_background(self, text: str) -> None:
        try:
            translated = self.translator.translate(text, self._update_progress_threadsafe)
        except TranslationError as exc:
            self.root.after(0, lambda: messagebox.showerror(Messages.TRANSLATE_FAILED_TITLE, str(exc)))
            self.root.after(0, lambda: self._set_translating(False))
            self.root.after(0, lambda: (self._cancel_progress_reset(), self._reset_progress()))
            return

        headings = self._extract_headings(text, translated)
        combined = self._combine_text(text, translated)

        self.root.after(0, lambda: self._update_results(translated, headings, combined))
        self.root.after(0, lambda: self._set_translating(False))
        self.root.after(0, lambda: self.progress_var.set(100))
        self.root.after(0, lambda: self._schedule_progress_reset())

    def _set_translating(self, value: bool) -> None:
        self.translating = value
        if value:
            self.translate_button.config(text=UIStrings.TRANSLATE_LOADING)
            self.translate_button.state(["disabled"])
        else:
            self.translate_button.config(text=UIStrings.TRANSLATE_BUTTON)
            self.translate_button.state(["!disabled"])

    def _update_progress_threadsafe(self, value: int) -> None:
        value = max(0, min(100, int(value)))

        def setter() -> None:
            self._cancel_progress_reset()
            self.progress_var.set(value)

        self.root.after(0, setter)

    def _cancel_progress_reset(self) -> None:
        if self.progress_reset_after is not None:
            self.root.after_cancel(self.progress_reset_after)
            self.progress_reset_after = None

    def _schedule_progress_reset(self, delay: int = 600) -> None:
        self._cancel_progress_reset()
        self.progress_reset_after = self.root.after(delay, self._reset_progress)

    def _reset_progress(self) -> None:
        self.progress_reset_after = None
        self.progress_var.set(0)

    def _update_results(self, translated: str, headings: str, combined: str) -> None:
        for widget, content in (
            (self.translated_text, translated),
            (self.headings_text, headings),
            (self.combined_text, combined),
        ):
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, content)

    def _copy_text(self, widget: tk.Text) -> None:
        text = widget.get("1.0", tk.END).strip()
        if not text:
            messagebox.showinfo(Messages.NO_CONTENT_TITLE, Messages.NO_CONTENT_BODY)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()
        messagebox.showinfo(Messages.COPY_SUCCESS_TITLE, Messages.COPY_SUCCESS_BODY)

    def _extract_headings(self, english: str, translated: str) -> str:
        english_lines = english.splitlines()
        chinese_lines = translated.splitlines()
        headings: List[str] = []

        for eng, chi in zip(english_lines, chinese_lines):
            stripped = eng.strip()
            if stripped and stripped[0].isdigit() and not stripped.endswith(".mp4"):
                headings.append(chi.strip())

        return "\n".join(headings)

    def _combine_text(self, english: str, chinese: str) -> str:
        english_lines = english.splitlines()
        chinese_lines = chinese.splitlines()
        combined: List[str] = []

        for eng, chi in zip(english_lines, chinese_lines):
            combined.append(f"{eng.strip()}$$${chi.strip()}")

        return "\n".join(combined)

    def _on_base_url_change(self) -> None:
        value = self.base_url_var.get().strip()
        if not value:
            return
        self.config_manager.set_selected_base_url(value)
        config = self.config_manager.get_config()
        self.base_url_combo.config(values=config.base_urls)

    def _on_model_change(self) -> None:
        value = self.model_var.get().strip()
        if not value:
            return
        self.config_manager.set_selected_model(value)
        config = self.config_manager.get_config()
        self.model_combo.config(values=config.models)

    def _on_api_key_change(self) -> None:
        self.config_manager.set_api_key(self.api_key_var.get())

    def _on_proxy_change(self) -> None:
        self.config_manager.set_proxy(self.proxy_var.get())


def main() -> None:
    root = tk.Tk()
    TranslatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
