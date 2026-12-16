Name: docklane
Version: 0.1.0
Release: 1%{?dist}
Summary: USB device manager for iPhone and iPad
License: LicenseRef-NotSpecified
Source0: %{name}-%{version}.tar.gz
BuildArch: noarch
BuildRequires: make
BuildRequires: gettext
BuildRequires: python3
BuildRequires: python3-pillow
Requires: python3-gobject, python3-pillow, gtk3, usbmuxd, libimobiledevice-utils, ifuse, fuse3, ideviceinstaller

%description
Docklane provides local backups, media export, and read-only diagnostics
for USB-connected iPhones and iPads.

%prep
%autosetup

%build

%check
make test

%install
make install DESTDIR=%{buildroot}
if [ -d %{buildroot}%{_datadir}/locale ]; then
    %find_lang docklane
else
    touch docklane.lang
fi

%files -f docklane.lang
%{_bindir}/docklane
/usr/lib/docklane
%{_datadir}/applications/io.docklane.Manager.desktop
