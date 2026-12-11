# Builds and installs Atmora on any Linux distribution. Needs only Python 3.11+
# and gettext (msgfmt) to build; PySide6, Kirigami, qqc2-desktop-style and
# libarchive (bsdtar) come from the distribution at run time.
#
#   make                                  # compile translations
#   make check                            # run the tests (needs pytest)
#   sudo make install                     # into /usr/local
#   make install PREFIX=/usr DESTDIR=...  # for distribution packages
#
# The package is installed into $(PREFIX)/share/atmora, outside Python's own
# site-packages, whose location differs between distributions; the atmora
# command adds it to PYTHONPATH.

PREFIX ?= /usr/local
DESTDIR ?=
PYTHON ?= python3

APP_DIR = $(PREFIX)/share/atmora

all:
	./scripts/compile-translations.sh

install: all
	rm -rf "$(DESTDIR)$(APP_DIR)"
	mkdir -p "$(DESTDIR)$(APP_DIR)"
	cp -r src/atmora "$(DESTDIR)$(APP_DIR)/"
	find "$(DESTDIR)$(APP_DIR)" -name __pycache__ -prune -exec rm -rf {} +
	$(PYTHON) -m compileall -q -d "$(APP_DIR)" "$(DESTDIR)$(APP_DIR)"
	mkdir -p "$(DESTDIR)$(PREFIX)/bin"
	printf '#!/bin/sh\nexec env PYTHONPATH="%s$${PYTHONPATH:+:$$PYTHONPATH}" %s -m atmora "$$@"\n' \
		"$(APP_DIR)" "$(PYTHON)" > "$(DESTDIR)$(PREFIX)/bin/atmora"
	chmod 755 "$(DESTDIR)$(PREFIX)/bin/atmora"
	./scripts/install-desktop-files.sh "$(DESTDIR)$(PREFIX)"

uninstall:
	rm -rf "$(DESTDIR)$(APP_DIR)" "$(DESTDIR)$(PREFIX)/bin/atmora"
	rm -f "$(DESTDIR)$(PREFIX)/share/applications/com.cherryyeti.atmora.desktop" \
		"$(DESTDIR)$(PREFIX)/share/metainfo/com.cherryyeti.atmora.metainfo.xml" \
		"$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/com.cherryyeti.atmora.svg"

.PHONY: all check install uninstall
