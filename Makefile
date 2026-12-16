PYTHON ?= python3
VERSION := 0.1.0
TRANSLATIONS := $(wildcard locale/*.po)

.PHONY: test install deb rpm translations

test:
	$(PYTHON) -m unittest discover -s tests -v

install:
	install -Dm755 packaging/docklane "$(DESTDIR)/usr/bin/docklane"
	install -Dm644 packaging/io.docklane.Manager.desktop "$(DESTDIR)/usr/share/applications/io.docklane.Manager.desktop"
	for file in docklane/*.py; do install -Dm644 "$$file" "$(DESTDIR)/usr/lib/docklane/$$file" || exit; done
	install -Dm644 docklane/style.css "$(DESTDIR)/usr/lib/docklane/docklane/style.css"
	@set -e; for file in $(TRANSLATIONS); do \
		language=$$(basename "$$file" .po); \
		directory="$(DESTDIR)/usr/share/locale/$$language/LC_MESSAGES"; \
		mkdir -p "$$directory"; \
		msgfmt --check -o "$$directory/docklane.mo" "$$file"; \
	done

translations:
	mkdir -p locale
	xgettext --from-code=UTF-8 --language=Python --keyword=_ --package-name=Docklane -o locale/docklane.pot docklane/*.py

deb:
	mkdir -p build/deb/DEBIAN dist
	$(MAKE) install DESTDIR="$(CURDIR)/build/deb"
	install -m644 packaging/debian/control build/deb/DEBIAN/control
	printf '2.0\n' > build/debian-binary
	tar --owner=0 --group=0 --numeric-owner -C build/deb/DEBIAN -czf build/control.tar.gz .
	tar --owner=0 --group=0 --numeric-owner --exclude=./DEBIAN -C build/deb -czf build/data.tar.gz .
	rm -f "dist/docklane_$(VERSION)_all.deb.tmp"
	ar rcD "dist/docklane_$(VERSION)_all.deb.tmp" build/debian-binary build/control.tar.gz build/data.tar.gz
	mv "dist/docklane_$(VERSION)_all.deb.tmp" "dist/docklane_$(VERSION)_all.deb"

rpm:
	mkdir -p build/rpm/SOURCES dist
	git archive --format=tar.gz --prefix=docklane-$(VERSION)/ -o build/rpm/SOURCES/docklane-$(VERSION).tar.gz HEAD
	rpmbuild -bb --define "_topdir $(CURDIR)/build/rpm" --define "_rpmdir $(CURDIR)/dist" packaging/docklane.spec
