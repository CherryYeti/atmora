# Atmora

A mod manager for Skyrim on Linux. If you've ever used Mod Organizer 2, this should be fairly easy to use.

## Install

1. Install these from your distribution's software tools: Python 3.11 or newer, PySide6, Kirigami, the KDE desktop style (`qqc2-desktop-style`), bsdtar, and gettext. On Arch the package names are `pyside6 kirigami qqc2-desktop-style libarchive gettext`. Other distributions use similar names. Kirigami and the desktop style must be the Qt 6 / KDE Frameworks 6 versions.
2. Open a terminal in the Atmora folder and run:

```bash
make
sudo make install
```

## First launch

1. Close Steam.
2. Open Atmora from your application menu and follow the setup screens. When asked, pick a Proton version (Proton 10.0-4 + is recommended).
3. When setup finishes, start Steam again.

## Using Atmora

- Press Play on Skyrim in Steam, or open Atmora from your application menu. Atmora opens in both cases.
- Use the dropdown in the toolbar to choose what to start: SKSE, the Skyrim launcher, or the game itself.
- Click Run. Atmora applies your enabled mods, starts the game through Steam, and removes the mods again when you quit.
- Click Unlock if Atmora stays locked and you want to stop waiting.

## Nexus Mods downloads

The "Mod Manager Download" buttons on Nexus Mods open in Atmora. If another mod manager grabs those links instead, run this once to make Atmora the default:

```bash
xdg-mime default com.cherryyeti.atmora.desktop x-scheme-handler/nxm
```
