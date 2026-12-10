"""The command line speaks Chinese or English: t("中文", "English") picks one.

DRAGOMAN_LANG=zh|en decides; without it the locale does (LC_ALL, LC_MESSAGES, LANG): a Chinese
locale gets Chinese, every other one English. Messages are written side by side at the call
site: with two languages a catalogue file would only move them out of sight.
"""
import os


def lang():
    chosen = os.environ.get("DRAGOMAN_LANG", "").lower()
    if chosen[:2] in ("zh", "en"):
        return chosen[:2]
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value:
            return "zh" if value.lower().startswith("zh") else "en"
    return "en"


def t(zh, en):
    return zh if lang() == "zh" else en
