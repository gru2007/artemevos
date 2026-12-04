# artemevOS installer: start the installer on the first console
if [[ $(tty) == "/dev/tty1" ]] && ! grep -q 'artemevos.noinstall' /proc/cmdline; then
	/root/install.sh
fi
