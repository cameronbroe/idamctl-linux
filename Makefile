# idamctl-linux: install / uninstall (run as root), and developer targets.
#
#   sudo make install              everything except the optional parts below
#   sudo make install-wireplumber  optional: name the node, disable suspend
#   sudo make install-blacklist-mfi  optional: only if unplug crashes persist
#   sudo make uninstall
#   make test

PREFIX      ?= /opt/idamctl
BINDIR      ?= /usr/local/bin
UDEVDIR     ?= /etc/udev/rules.d
UNITDIR     ?= /etc/systemd/system
POLKITDIR   ?= /etc/polkit-1/rules.d
KHOOKDIR    ?= /etc/kernel
MODPROBEDIR ?= /etc/modprobe.d
PYTHON      ?= python3
GROUP       ?= idam
NO_DKMS     ?=

SUBST = sed -e 's|@PREFIX@|$(PREFIX)|g'

.PHONY: install install-python install-dkms install-system uninstall \
        install-wireplumber uninstall-wireplumber install-blacklist-mfi \
        check-root test

install: check-root install-python install-dkms install-system
	@echo
	@echo "idamctl installed."
	@echo " - Add yourself to the '$(GROUP)' group (then log in again) to use"
	@echo "   'idamctl disable' without sudo:  sudo usermod -aG $(GROUP) \$$USER"
	@echo " - Reboot, or reload snd-usb-audio, to load the patched module."
	@echo " - Then: idamctl enable"

check-root:
	@[ "$$(id -u)" -eq 0 ] || { echo "run as root (sudo make $(MAKECMDGOALS))" >&2; exit 1; }

install-python: check-root
	install -d $(PREFIX)
	rm -rf $(PREFIX)/venv
	$(PYTHON) -m venv $(PREFIX)/venv
	$(PREFIX)/venv/bin/pip install --quiet --upgrade pip
	$(PREFIX)/venv/bin/pip install --quiet .
	ln -sf $(PREFIX)/venv/bin/idamctl $(BINDIR)/idamctl

install-dkms: check-root
	install -d $(PREFIX)/dkms/patches
	install -m 0755 dkms/prepare-source.sh dkms/install.sh $(PREFIX)/dkms/
	install -m 0644 dkms/Makefile dkms/dkms.conf.in $(PREFIX)/dkms/
	install -m 0644 dkms/patches/*.patch $(PREFIX)/dkms/patches/
	@if [ -z "$(NO_DKMS)" ]; then WORK=$(PREFIX)/dkms/build $(PREFIX)/dkms/install.sh; \
	 else echo "NO_DKMS set: skipping the module build"; fi

install-system: check-root
	install -m 0644 udev/70-idamctl.rules $(UDEVDIR)/70-idamctl.rules
	for u in idam-select@.service idam-release@.service; do \
		$(SUBST) systemd/$$u > $(UNITDIR)/$$u && chmod 0644 $(UNITDIR)/$$u; done
	getent group $(GROUP) >/dev/null || groupadd --system $(GROUP)
	install -d -m 0750 $(POLKITDIR)
	install -m 0644 polkit/50-idamctl.rules $(POLKITDIR)/50-idamctl.rules
	install -d $(KHOOKDIR)/postinst.d $(KHOOKDIR)/postrm.d
	$(SUBST) kernel-hooks/postinst.sh > $(KHOOKDIR)/postinst.d/zz-idamctl-dkms
	install -m 0755 kernel-hooks/postrm.sh $(KHOOKDIR)/postrm.d/zz-idamctl-dkms
	chmod 0755 $(KHOOKDIR)/postinst.d/zz-idamctl-dkms
	systemctl daemon-reload
	udevadm control --reload

install-wireplumber: check-root
	@if wireplumber --version 2>/dev/null | grep -q 'libwireplumber 0\.4'; then \
		install -d /etc/wireplumber/main.lua.d && \
		install -m 0644 wireplumber/51-idamctl.lua /etc/wireplumber/main.lua.d/ && \
		echo "installed WirePlumber 0.4 rule"; \
	else \
		install -d /etc/wireplumber/wireplumber.conf.d && \
		install -m 0644 wireplumber/51-idamctl.conf /etc/wireplumber/wireplumber.conf.d/ && \
		echo "installed WirePlumber 0.5 rule"; \
	fi
	@echo "restart WirePlumber to apply: systemctl --user restart wireplumber"

uninstall-wireplumber: check-root
	rm -f /etc/wireplumber/main.lua.d/51-idamctl.lua \
	      /etc/wireplumber/wireplumber.conf.d/51-idamctl.conf

install-blacklist-mfi: check-root
	install -m 0644 modprobe/idamctl-blacklist-mfi.conf $(MODPROBEDIR)/
	@echo "takes effect after a reboot (or: modprobe -r apple_mfi_fastcharge)"

uninstall: check-root uninstall-wireplumber
	-dkms status idamctl-snd-usb-audio 2>/dev/null | \
		sed -n 's#^idamctl-snd-usb-audio/\([^,]*\),.*#\1#p' | sort -u | \
		while read -r v; do dkms remove "idamctl-snd-usb-audio/$$v" --all; \
			rm -rf "/usr/src/idamctl-snd-usb-audio-$$v"; done
	rm -f $(UDEVDIR)/70-idamctl.rules \
	      $(UNITDIR)/idam-select@.service $(UNITDIR)/idam-release@.service \
	      $(POLKITDIR)/50-idamctl.rules \
	      $(KHOOKDIR)/postinst.d/zz-idamctl-dkms $(KHOOKDIR)/postrm.d/zz-idamctl-dkms \
	      $(MODPROBEDIR)/idamctl-blacklist-mfi.conf $(BINDIR)/idamctl
	rm -rf $(PREFIX)
	systemctl daemon-reload
	udevadm control --reload
	@echo "idamctl removed. The '$(GROUP)' group was kept (groupdel $(GROUP) to remove it)."
	@echo "Reboot, or reload snd-usb-audio, to go back to the stock module."

test:
	@[ -x .venv/bin/python ] || { $(PYTHON) -m venv .venv && .venv/bin/pip install --quiet -e '.[test]'; }
	.venv/bin/python -m pytest -q
