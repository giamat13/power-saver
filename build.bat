@echo off
cd /d %~dp0
.venv\Scripts\pyinstaller --noconfirm --windowed --name PowerNap --add-data "web;web" --add-data "powernap\catalog.json;powernap" main.py
